"""Metrics collection service."""
import asyncio
import json
import logging
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import psutil
from api.services.systemd_units import get_ai_runtime_units

logger = logging.getLogger(__name__)


class MetricsCollector:
    """Collects host and service metrics."""

    # TTL for values that are expensive to collect but change rarely
    _SLOW_CACHE_TTL = 30.0

    def __init__(self):
        self.history: Dict[str, List[Any]] = {}
        self.max_history = 1000
        self._gpu_name_cache: Dict[str, str] = {}
        # Prime the cpu_percent measurement so first call is non-zero
        psutil.cpu_percent(interval=None)
        # TTL caches for slow-changing data (avoid subprocess storm every second)
        self._security_signals_cache: Dict[str, Any] | None = None
        self._security_signals_ts: float = 0.0
        self._agent_safety_cache: Dict[str, Any] | None = None
        self._agent_safety_ts: float = 0.0
        self._net_interface_cache: str | None = None
        self._net_interface_ts: float = 0.0
        self._net_neighbors_cache: List[Dict[str, str]] | None = None
        self._net_neighbors_ts: float = 0.0
        self._lspci_bin: str | None = self._resolve_lspci_bin()
        self._hostname_alias = os.getenv("DASHBOARD_HOSTNAME_ALIAS", "local-node")
        self._expose_hostname = os.getenv("DASHBOARD_EXPOSE_HOSTNAME", "false").lower() == "true"

    async def get_current_metrics(self) -> Dict[str, Any]:
        return {
            "timestamp": datetime.now().isoformat(),
            **await self.get_system_metrics(),
            "containers": await self.get_container_stats(),
        }

    async def get_system_metrics(self) -> Dict[str, Any]:
        # cpu_percent(interval=None) is non-blocking — uses ticks since last call.
        # The instance is primed in __init__ so the first real call returns a
        # meaningful value instead of 0.0.
        cpu_percent = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        net_io = psutil.net_io_counters()

        import time as _time
        now = _time.monotonic()

        async def _cached_or_refresh(cache_val, cache_ts, fn):
            """Return cached value if still fresh, else run fn() in thread and cache result."""
            if now - cache_ts <= self._SLOW_CACHE_TTL and cache_val is not None:
                return cache_val
            return await asyncio.to_thread(fn)

        # Run blocking helpers off the event loop.  Slow-changing data
        # (network topology, firewall state) uses a 30-second TTL cache to
        # avoid spawning subprocesses on every 1-second broadcast cycle.
        primary_iface, active_conns, neighbors, cpu_temp, gpu_info, security, agent_safety = await asyncio.gather(
            _cached_or_refresh(self._net_interface_cache, self._net_interface_ts, self._get_primary_network_interface),
            asyncio.to_thread(self._count_active_connections),
            _cached_or_refresh(self._net_neighbors_cache, self._net_neighbors_ts, self._get_network_neighbors),
            self._get_cpu_temperature(),
            self._get_gpu_info(),
            _cached_or_refresh(self._security_signals_cache, self._security_signals_ts, self._get_security_signals),
            _cached_or_refresh(self._agent_safety_cache, self._agent_safety_ts, self._get_agent_safety_signals),
        )

        # Update slow-data caches
        self._net_interface_cache = primary_iface
        self._net_interface_ts = now
        self._net_neighbors_cache = neighbors
        self._net_neighbors_ts = now
        self._security_signals_cache = security
        self._security_signals_ts = now
        self._agent_safety_cache = agent_safety
        self._agent_safety_ts = now

        return {
            "cpu": {
                "usage_percent": cpu_percent,
                "count": psutil.cpu_count(),
                "temperature": cpu_temp,
                "model": self._get_cpu_model(),
                "arch": platform.machine(),
            },
            "memory": {
                "total": memory.total,
                "used": memory.used,
                "free": memory.available,
                "percent": memory.percent,
            },
            "disk": {
                "total": disk.total,
                "used": disk.used,
                "free": disk.free,
                "percent": disk.percent,
            },
            "network": {
                "bytes_sent": net_io.bytes_sent,
                "bytes_recv": net_io.bytes_recv,
                "interface": primary_iface,
                "active_connections": active_conns,
                "neighbors": neighbors,
            },
            "gpu": gpu_info,
            "security": security,
            "agent_safety": agent_safety,
            "uptime": self._get_uptime(),
            "load_average": self._get_load_average(),
            "hostname": self._get_hostname(),
        }

    async def get_metric_history(self, metric: str, limit: int) -> List[Any]:
        if metric not in self.history:
            return []
        return self.history[metric][-limit:]

    async def calculate_health_score(self) -> int:
        """Calculate overall system health score (0-100) calibrated for an AI appliance.
        
        On an on-metal AI host (e.g. AMD Ryzen APU with local LLM residing in RAM),
        high memory utilization is the expected baseline. Health is determined by:
        1. Memory Headroom (available working RAM vs swap danger threshold)
        2. CPU Throttle Margin (capacity headroom for background inference & ops)
        3. Disk Headroom (NVMe capacity for vectors, logs, and AIDB)
        4. Thermal Safety Margin (APU temperature under throttle limit)
        """
        metrics = await self.get_system_metrics()
        
        # 1. Memory Health (40% weight):
        # Local 35B model naturally occupies ~18-20 GB.
        # As long as available RAM >= 4.0 GB, memory health is 100%.
        avail_gb = metrics["memory"]["free"] / (1024 ** 3)
        if avail_gb >= 4.0:
            memory_score = 100.0
        elif avail_gb >= 2.0:
            memory_score = 75.0 + 25.0 * ((avail_gb - 2.0) / 2.0)
        elif avail_gb >= 1.0:
            memory_score = 50.0 + 25.0 * ((avail_gb - 1.0) / 1.0)
        else:
            memory_score = max(0.0, avail_gb * 50.0)

        # 2. CPU Capacity Headroom (25% weight):
        # 0-50% CPU is active nominal duty cycle on a 16-thread host.
        cpu_usage = metrics["cpu"]["usage_percent"]
        if cpu_usage <= 50.0:
            cpu_score = 100.0
        elif cpu_usage <= 80.0:
            cpu_score = 100.0 - (cpu_usage - 50.0) * 0.8
        else:
            cpu_score = max(0.0, 76.0 - (cpu_usage - 80.0) * 3.8)

        # 3. Disk Storage Headroom (20% weight):
        # NVMe drive has hundreds of GB free. Under 75% used is completely healthy.
        disk_pct = metrics["disk"]["percent"]
        if disk_pct <= 75.0:
            disk_score = 100.0
        elif disk_pct <= 90.0:
            disk_score = 100.0 - (disk_pct - 75.0) * 2.0
        else:
            disk_score = max(0.0, 70.0 - (disk_pct - 90.0) * 7.0)

        # 4. Thermal Safety Margin (15% weight):
        # APU cool baseline is under 65°C; alert threshold is 75°C; throttle is 85°C.
        temp_str = metrics["cpu"].get("temperature", "50.0°C")
        try:
            temp_val = float(str(temp_str).replace("°C", "").strip())
        except (ValueError, TypeError):
            temp_val = 50.0
            
        if temp_val <= 65.0:
            thermal_score = 100.0
        elif temp_val <= 75.0:
            thermal_score = 100.0 - (temp_val - 65.0) * 2.5
        else:
            thermal_score = max(0.0, 75.0 - (temp_val - 75.0) * 7.5)

        total_score = (memory_score * 0.40) + (cpu_score * 0.25) + (disk_score * 0.20) + (thermal_score * 0.15)
        return int(round(min(100.0, max(0.0, total_score))))

    async def _get_cpu_temperature(self) -> str:
        try:
            if hasattr(psutil, "sensors_temperatures"):
                temps = psutil.sensors_temperatures()
                if temps:
                    for entries in temps.values():
                        if entries:
                            return f"{entries[0].current}°C"
            return "N/A"
        except Exception:
            return "N/A"

    async def _get_gpu_info(self) -> Dict[str, Any]:
        # Prefer sysfs counters for amdgpu/radeonsi systems; fall back to radeontop.
        gpu_info = self._get_gpu_info_from_sysfs()
        if gpu_info:
            return gpu_info

        gpu_info = self._get_gpu_info_from_radeontop()
        if gpu_info:
            return gpu_info

        return {
            "name": "N/A",
            "usage": "N/A",
            "memory": "N/A",
            "busy_percent": None,
            "vram_used_mb": None,
            "vram_total_mb": None,
        }

    def _get_hostname(self) -> str:
        if self._expose_hostname:
            return platform.node() or self._hostname_alias
        return self._hostname_alias

    def _get_gpu_info_from_sysfs(self) -> Dict[str, Any] | None:
        for busy_path in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent"):
            device_dir = busy_path.parent
            busy_raw = self._read_int_file(busy_path)
            if busy_raw is None:
                continue

            used_bytes = self._read_int_file(device_dir / "mem_info_vram_used")
            total_bytes = self._read_int_file(device_dir / "mem_info_vram_total")
            used_mb = int(used_bytes / (1024 * 1024)) if isinstance(used_bytes, int) else None
            total_mb = int(total_bytes / (1024 * 1024)) if isinstance(total_bytes, int) else None
            card_name = busy_path.parts[-3]
            gpu_name = self._resolve_gpu_name(card_name, device_dir)

            return {
                "name": gpu_name,
                "usage": f"{busy_raw}%",
                "memory": (
                    f"{used_mb} / {total_mb} MB"
                    if used_mb is not None and total_mb is not None
                    else "N/A"
                ),
                "busy_percent": busy_raw,
                "vram_used_mb": used_mb,
                "vram_total_mb": total_mb,
            }
        return None

    def _resolve_gpu_name(self, card_name: str, device_dir: Path) -> str:
        cached = self._gpu_name_cache.get(card_name)
        if cached:
            return cached

        # Some drivers expose a readable product name directly via sysfs.
        for path in (device_dir / "product_name", device_dir / "name"):
            try:
                value = path.read_text(encoding="utf-8").strip()
                if value:
                    self._gpu_name_cache[card_name] = value
                    return value
            except Exception:
                continue

        pci_slot = ""
        try:
            for line in (device_dir / "uevent").read_text(encoding="utf-8").splitlines():
                if line.startswith("PCI_SLOT_NAME="):
                    pci_slot = line.split("=", 1)[1].strip()
                    break
        except Exception:
            pci_slot = ""

        if pci_slot:
            try:
                if not self._lspci_bin:
                    raise FileNotFoundError("lspci unavailable")
                result = subprocess.run(
                    [self._lspci_bin, "-s", pci_slot],
                    capture_output=True,
                    text=True,
                    timeout=1,
                    check=False,
                )
                if result.returncode == 0:
                    line = (result.stdout or "").strip()
                    if ": " in line:
                        value = line.split(": ", 1)[1].strip()
                    else:
                        value = line
                    if value:
                        self._gpu_name_cache[card_name] = value
                        return value
            except Exception:
                pass

        self._gpu_name_cache[card_name] = card_name
        return card_name

    @staticmethod
    def _resolve_lspci_bin() -> str | None:
        for candidate in (
            shutil.which("lspci"),
            str(Path.home() / ".nix-profile/bin/lspci"),
            "/run/current-system/sw/bin/lspci",
            "/usr/bin/lspci",
        ):
            if candidate and Path(candidate).is_file():
                return candidate
        return None

    def _get_gpu_info_from_radeontop(self) -> Dict[str, Any] | None:
        try:
            result = subprocess.run(
                ["radeontop", "-d", "-", "-l", "1"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode == 0:
                output = (result.stdout or "") + "\n" + (result.stderr or "")
                match = re.search(r"gpu\s+([0-9]+(?:\.[0-9]+)?)%", output, re.IGNORECASE)
                busy = float(match.group(1)) if match else None
                return {
                    "name": "AMD GPU",
                    "usage": f"{busy:.1f}%" if busy is not None else "N/A",
                    "memory": "N/A",
                    "busy_percent": round(busy, 1) if busy is not None else None,
                    "vram_used_mb": None,
                    "vram_total_mb": None,
                }
        except Exception:
            pass
        return None

    @staticmethod
    def _read_int_file(path: Path) -> int | None:
        try:
            return int(path.read_text(encoding="utf-8").strip())
        except Exception:
            return None

    def _get_uptime(self) -> int:
        try:
            with open("/proc/uptime", "r", encoding="utf-8") as handle:
                return int(float(handle.readline().split()[0]))
        except Exception:
            return 0

    def _get_load_average(self) -> dict:
        try:
            load = psutil.getloadavg()
            return {"one": round(load[0], 2), "five": round(load[1], 2), "fifteen": round(load[2], 2)}
        except Exception:
            return {"one": None, "five": None, "fifteen": None}

    def _get_security_signals(self) -> Dict[str, Any]:
        firewall_active = self._systemctl_is_active("nftables.service")
        firewall_enabled = self._systemctl_is_enabled("nftables.service")
        apparmor_active = self._systemctl_is_active("apparmor.service")

        return {
            "firewall": {
                "provider": "nftables",
                "active": firewall_active,
                "enabled": firewall_enabled,
                "rules_count": self._count_nft_rules(),
            },
            "mandatory_access_control": {
                "apparmor_active": apparmor_active,
            },
        }

    def _get_agent_safety_signals(self) -> Dict[str, Any]:
        """Collect agent session bloat, orphan process health, and tool readiness."""
        session_safety = self._read_session_safety()

        orphans = 0
        try:
            curr_pid = os.getpid()
            for proc in psutil.process_iter(["pid", "ppid", "cmdline"]):
                try:
                    if proc.info["pid"] == curr_pid:
                        continue
                    cmd = " ".join(proc.info["cmdline"] or [])
                    ppid = proc.info["ppid"]
                    if any(target in cmd for target in ["codex app-server", "aq-fleet-monitor", "aq-cockpit-monitor", "aq-agent-window"]):
                        if ppid == 1:
                            orphans += 1
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except Exception:
            pass

        if orphans or session_safety["safe"] is False:
            overall = "warning"
        else:
            overall = "nominal" if session_safety["safe"] else "unavailable"
        return {
            "session_safety": session_safety,
            "process_watchdog": {
                "clean": orphans == 0,
                "orphaned_count": orphans,
                "status": "clean" if orphans == 0 else "orphans_detected",
            },
            "status": overall,
        }

    @staticmethod
    def _read_session_safety() -> dict[str, Any]:
        """Codex session sizes from the on-call daemon's snapshot; ~/.codex is outside this sandbox."""
        sessions: dict[str, Any] = {}
        try:
            snapshot = json.loads(Path(os.environ["AQ_ONCALL_STATUS_FILE"]).read_text(encoding="utf-8"))
            published = datetime.fromisoformat(snapshot["heartbeat"]["last_heartbeat"])
            age_s = (datetime.now(published.tzinfo) - published).total_seconds()
            if 0 <= age_s <= float(os.getenv("AQ_ONCALL_HEARTBEAT_STALE_S", "120")):
                sessions = snapshot["codex_sessions"]
                reason = sessions.get("reason")
            else:
                reason = "snapshot_stale"
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            sessions, reason = {}, "snapshot_unavailable"
        if sessions.get("available") is not True:
            return {"safe": None, "bloated_sessions": None, "max_session_mb": None,
                    "threshold_mb": 2.5, "status": "unavailable", "reason": reason}
        bloated = sessions["bloated_sessions"]
        return {"safe": bloated == 0, "bloated_sessions": bloated,
                "max_session_mb": sessions["max_session_mb"], "threshold_mb": sessions["threshold_mb"],
                "status": "nominal" if bloated == 0 else "bloat_warning"}

    @staticmethod
    def _count_active_connections() -> int:
        active_states = {
            "ESTABLISHED",
            "SYN_SENT",
            "SYN_RECV",
            "FIN_WAIT1",
            "FIN_WAIT2",
            "TIME_WAIT",
            "CLOSE_WAIT",
            "CLOSING",
            "LAST_ACK",
        }
        try:
            connections = psutil.net_connections(kind="inet")
            return sum(1 for conn in connections if str(conn.status).upper() in active_states)
        except Exception:
            return 0

    @staticmethod
    def _get_network_neighbors() -> List[Dict[str, str]]:
        try:
            result = subprocess.run(
                ["ip", "neigh"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode != 0:
                return []
            neighbors: List[Dict[str, str]] = []
            for line in (result.stdout or "").splitlines():
                parts = line.split()
                if not parts:
                    continue
                entry: Dict[str, str] = {"ip": parts[0]}
                if "dev" in parts:
                    idx = parts.index("dev")
                    if idx + 1 < len(parts):
                        entry["dev"] = parts[idx + 1]
                if "lladdr" in parts:
                    idx = parts.index("lladdr")
                    if idx + 1 < len(parts):
                        entry["mac"] = parts[idx + 1]
                if parts[-1] not in {"dev", "lladdr"}:
                    entry["state"] = parts[-1]
                neighbors.append(entry)
            return neighbors[:20]
        except Exception:
            return []

    @staticmethod
    def _count_nft_rules() -> int | None:
        try:
            result = subprocess.run(
                ["nft", "-j", "list", "ruleset"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode != 0 or not result.stdout.strip():
                return None
            payload = json.loads(result.stdout)
            items = payload.get("nftables", [])
            return sum(1 for item in items if "rule" in item)
        except Exception:
            return None

    @staticmethod
    def _systemctl_is_active(unit: str) -> bool:
        try:
            result = subprocess.run(
                ["systemctl", "is-active", unit],
                capture_output=True,
                text=True,
                timeout=1,
                check=False,
            )
            return result.returncode == 0
        except Exception:
            return False

    @staticmethod
    def _systemctl_is_enabled(unit: str) -> bool:
        try:
            result = subprocess.run(
                ["systemctl", "is-enabled", unit],
                capture_output=True,
                text=True,
                timeout=1,
                check=False,
            )
            return result.returncode == 0
        except Exception:
            return False

    @staticmethod
    def _get_primary_network_interface() -> str:
        # Prefer kernel routing table default route.
        try:
            result = subprocess.run(
                ["ip", "route", "show", "default"],
                capture_output=True,
                text=True,
                timeout=1,
                check=False,
            )
            if result.returncode == 0:
                for line in (result.stdout or "").splitlines():
                    parts = line.split()
                    if "dev" in parts:
                        idx = parts.index("dev")
                        if idx + 1 < len(parts):
                            iface = parts[idx + 1].strip()
                            if iface:
                                return iface
        except Exception:
            pass

        # Fallback to first active non-loopback interface.
        try:
            stats = psutil.net_if_stats()
            for name, info in stats.items():
                if name != "lo" and info.isup:
                    return name
        except Exception:
            pass

        return "unknown"

    @staticmethod
    def _get_cpu_model() -> str:
        # Linux primary source.
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8") as handle:
                for line in handle:
                    if line.lower().startswith("model name"):
                        _, value = line.split(":", 1)
                        model = value.strip()
                        if model:
                            return model
        except Exception:
            pass

        # Fallback to lscpu if available.
        try:
            lscpu_bin = shutil.which("lscpu") or "/run/current-system/sw/bin/lscpu"
            if lscpu_bin and Path(lscpu_bin).is_file():
                result = subprocess.run(
                    [lscpu_bin],
                    capture_output=True,
                    text=True,
                    timeout=1,
                    check=False,
                )
                if result.returncode == 0:
                    for line in (result.stdout or "").splitlines():
                        if line.lower().startswith("model name:"):
                            model = line.split(":", 1)[1].strip()
                            if model:
                                return model
        except Exception:
            pass

        return platform.processor() or "Unknown"

    async def get_container_stats(self) -> Dict[str, Any]:
        monitored_units = get_ai_runtime_units()
        stats: Dict[str, Dict[str, str]] = {}
        running: List[str] = []

        for unit in monitored_units:
            systemd_unit = f"{unit}.service"
            state_proc = subprocess.run(
                ["systemctl", "is-active", systemd_unit],
                capture_output=True,
                text=True,
                check=False,
            )
            state = "running" if state_proc.returncode == 0 else "stopped"
            if state == "running":
                running.append(unit)

            mem_proc = subprocess.run(
                ["systemctl", "show", systemd_unit, "--property=MemoryCurrent", "--value"],
                capture_output=True,
                text=True,
                check=False,
            )
            stats[unit] = {
                "status": state,
                "memory_bytes": (mem_proc.stdout or "0").strip() or "0",
            }

        return {
            "count": len(monitored_units),
            "running": running,
            "stats": stats,
        }
