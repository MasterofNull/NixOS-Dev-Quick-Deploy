"""Pure-stdlib capability-driven model registry, GGUF header inspector, and llama.cpp flag advisor.

Shared by `scripts/ai/aq-model-bench`, `scripts/ai/aq-model-adopt`, and
`GET /api/models/local-perf` in `dashboard/backend/api/routes/models.py`.

Zero third-party dependencies so it executes identically under bare `pkgs.python3`,
`cliPython`, `dashboardPython`, and minimal CI runners.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import struct
import tempfile
from pathlib import Path
from typing import Any, BinaryIO

GGUF_MAGIC = b"GGUF"
GGUF_SUPPORTED_VERSIONS = (2, 3)

# GGUF metadata value type codes (llama.cpp gguf_type enum)
GGUF_TYPE_UINT8 = 0
GGUF_TYPE_INT8 = 1
GGUF_TYPE_UINT16 = 2
GGUF_TYPE_INT16 = 3
GGUF_TYPE_UINT32 = 4
GGUF_TYPE_INT32 = 5
GGUF_TYPE_FLOAT32 = 6
GGUF_TYPE_BOOL = 7
GGUF_TYPE_STRING = 8
GGUF_TYPE_ARRAY = 9
GGUF_TYPE_UINT64 = 10
GGUF_TYPE_INT64 = 11
GGUF_TYPE_FLOAT64 = 12

_SCALAR_STRUCTS: dict[int, tuple[str, int]] = {
    GGUF_TYPE_UINT8: ("<B", 1),
    GGUF_TYPE_INT8: ("<b", 1),
    GGUF_TYPE_UINT16: ("<H", 2),
    GGUF_TYPE_INT16: ("<h", 2),
    GGUF_TYPE_UINT32: ("<I", 4),
    GGUF_TYPE_INT32: ("<i", 4),
    GGUF_TYPE_FLOAT32: ("<f", 4),
    GGUF_TYPE_BOOL: ("<?", 1),
    GGUF_TYPE_UINT64: ("<Q", 8),
    GGUF_TYPE_INT64: ("<q", 8),
    GGUF_TYPE_FLOAT64: ("<d", 8),
}

_MAX_KV_COUNT = 100_000
_MAX_TENSOR_COUNT = 1_000_000
_MAX_STRING_BYTES = 16 * 1024 * 1024
_MAX_ARRAY_DEPTH = 8
_MAX_CAPTURED_ARRAY_ITEMS = 64
_MAX_CAPTURED_TENSORS = 32
_MAX_ARTIFACT_BYTES = 1_048_576

_EMBEDDING_ARCHS = frozenset({
    "bert",
    "nomic-bert",
    "jina-bert-v2",
    "bge",
    "roberta",
    "xlm-roberta",
})
_SSM_ARCH_HINTS = ("mamba", "jamba", "bamba", "rwkv", "hybrid", "deltanet", "delta_net")
_SSM_KEY_HINTS = (".ssm.", "delta_net", "deltanet", ".recurrent.")
_SSM_TENSOR_HINTS = ("ssm_", ".ssm.", "deltanet", "delta_net", "mamba")
_MTP_TENSOR_HINTS = ("nextn.", ".nextn", "mtp.", ".mtp.")
_MOE_TENSOR_HINTS = ("ffn_gate_exps", "ffn_up_exps", "ffn_down_exps", ".experts.")

DEFAULT_BENCHMARK_DIR = "/var/lib/ai-stack/benchmarks"


def _safe_fallback_benchmark_dir() -> str:
    """Resolve a fallback benchmark directory without failing at import time in hardened systemd units."""
    try:
        return str(Path(tempfile.gettempdir()) / "ai-stack-benchmarks")
    except OSError:
        tmpdir = os.environ.get("TMPDIR", "").strip() or os.environ.get("XDG_RUNTIME_DIR", "").strip()
        if tmpdir:
            return str(Path(tmpdir) / "ai-stack-benchmarks")
        return DEFAULT_BENCHMARK_DIR


FALLBACK_BENCHMARK_DIR = _safe_fallback_benchmark_dir()


def resolve_repo_root(repo_root: Path | str | None = None) -> Path:
    """Resolve repository root deterministically without spawning subprocesses."""
    if repo_root is not None:
        return Path(repo_root).resolve()
    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root:
        p = Path(env_root)
        if p.is_dir():
            return p.resolve()
    prsi = os.environ.get("PRSI_POLICY_FILE", "").strip()
    if prsi:
        p = Path(prsi).resolve().parents[1]
        if p.is_dir():
            return p
    here = Path(__file__).resolve()
    if len(here.parents) > 3:
        code_root = here.parents[3]
        if (code_root / "config" / "model-registry.json").is_file() or (code_root / ".agents" / "plans").is_dir():
            return code_root
    # Packaged under /nix/store/<hash>-ouros-branding-assets/bin/lib/model_registry.py
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "config" / "model-registry.json").is_file() or (candidate / ".agents" / "plans").is_dir():
            return candidate
    default_repo = Path.home() / "Documents" / "NixOS-Dev-Quick-Deploy"
    if (default_repo / "config" / "model-registry.json").is_file() or (default_repo / ".agents" / "plans").is_dir():
        return default_repo
    return here.parents[3] if len(here.parents) > 3 else here.parent


def resolve_registry_path(
    registry_path: Path | str | None = None,
    repo_root: Path | str | None = None,
) -> Path:
    """Resolve `config/model-registry.json` with `/nix/store` + `REPO_ROOT` fallback."""
    if registry_path is not None:
        return Path(registry_path).resolve()

    env_path = os.environ.get("AQ_MODEL_REGISTRY_PATH", "").strip()
    if env_path:
        p = Path(env_path)
        if p.is_file():
            return p.resolve()

    candidates: list[Path] = []
    if repo_root is not None:
        base = Path(repo_root).resolve()
        candidates.append(base / "config" / "model-registry.json")
        candidates.append(base / "config" / "model-registry.yaml")

    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root:
        base = Path(env_root).resolve()
        candidates.append(base / "config" / "model-registry.json")

    cwd = Path.cwd().resolve()
    candidates.extend(anc / "config" / "model-registry.json" for anc in (cwd, *cwd.parents))

    here = Path(__file__).resolve()
    # Repo checkout: scripts/ai/lib/model_registry.py -> parents[3]/config/model-registry.json
    if len(here.parents) > 3:
        candidates.append(here.parents[3] / "config" / "model-registry.json")

    candidates.append(Path.home() / "Documents" / "NixOS-Dev-Quick-Deploy" / "config" / "model-registry.json")

    # Read-only Nix store bundle fallback: $out/bin/lib/model_registry.py -> parents[2]/share/ouros/model-registry.json
    if len(here.parents) > 2:
        candidates.append(here.parents[2] / "share" / "ouros" / "model-registry.json")

    for cand in candidates:
        if cand.is_file():
            return cand
    return resolve_repo_root(repo_root) / "config" / "model-registry.json"


def _parse_registry_text(text: str, path: Path) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        if path.suffix.lower() in (".yaml", ".yml"):
            try:
                import yaml  # type: ignore[import-untyped]
            except ImportError as exc:
                raise ValueError(
                    f"Registry file {path} is non-JSON YAML and PyYAML is unavailable"
                ) from exc
            return yaml.safe_load(text)
        raise


def load_capability_registry(
    registry_path: Path | str | None = None,
    repo_root: Path | str | None = None,
) -> dict[str, Any]:
    """Load and validate the capability-driven model registry SSOT."""
    path = resolve_registry_path(registry_path=registry_path, repo_root=repo_root)
    if not path.is_file():
        raise FileNotFoundError(f"Model registry not found: {path}")
    if path.stat().st_size > _MAX_ARTIFACT_BYTES:
        raise ValueError(f"Model registry exceeds size limit ({_MAX_ARTIFACT_BYTES} bytes): {path}")
    raw = _parse_registry_text(path.read_text(encoding="utf-8"), path)
    if not isinstance(raw, dict):
        raise ValueError(f"Model registry root must be an object: {path}")
    slots = raw.get("slots")
    if not isinstance(slots, dict):
        raise ValueError(f"Model registry missing 'slots' mapping: {path}")
    result = dict(raw)
    result["_source_path"] = str(path)
    return result


def get_slot(
    slot_name: str,
    registry: dict[str, Any] | None = None,
    *,
    registry_path: Path | str | None = None,
    repo_root: Path | str | None = None,
) -> dict[str, Any] | None:
    """Return a single slot configuration dictionary or None if absent."""
    reg = registry if registry is not None else load_capability_registry(
        registry_path=registry_path,
        repo_root=repo_root,
    )
    slots = reg.get("slots")
    if not isinstance(slots, dict):
        return None
    entry = slots.get(slot_name)
    return dict(entry) if isinstance(entry, dict) else None


def _read_exact(fh: BinaryIO, size: int) -> bytes:
    buf = fh.read(size)
    if len(buf) != size:
        raise ValueError(f"Unexpected EOF in GGUF stream (wanted {size} bytes, got {len(buf)})")
    return buf


def _read_gguf_string(fh: BinaryIO, *, skip: bool = False) -> str | None:
    (length,) = struct.unpack("<Q", _read_exact(fh, 8))
    if length > _MAX_STRING_BYTES:
        raise ValueError(f"GGUF string length {length} exceeds bound {_MAX_STRING_BYTES}")
    if skip:
        fh.seek(length, os.SEEK_CUR)
        return None
    raw = _read_exact(fh, length)
    return raw.decode("utf-8", errors="replace")


def _read_gguf_value(fh: BinaryIO, value_type: int, depth: int = 0) -> Any:
    if depth > _MAX_ARRAY_DEPTH:
        raise ValueError(f"GGUF array nesting exceeds maximum depth {_MAX_ARRAY_DEPTH}")
    if value_type in _SCALAR_STRUCTS:
        fmt, size = _SCALAR_STRUCTS[value_type]
        return struct.unpack(fmt, _read_exact(fh, size))[0]
    if value_type == GGUF_TYPE_STRING:
        return _read_gguf_string(fh)
    if value_type == GGUF_TYPE_ARRAY:
        elem_type, count = struct.unpack("<IQ", _read_exact(fh, 12))
        if elem_type in _SCALAR_STRUCTS:
            fmt, size = _SCALAR_STRUCTS[elem_type]
            if count <= _MAX_CAPTURED_ARRAY_ITEMS:
                return [struct.unpack(fmt, _read_exact(fh, size))[0] for _ in range(count)]
            fh.seek(size * count, os.SEEK_CUR)
            return {"_array_type": elem_type, "_count": count}
        if elem_type == GGUF_TYPE_STRING:
            if count <= _MAX_CAPTURED_ARRAY_ITEMS:
                return [_read_gguf_string(fh) for _ in range(count)]
            for _ in range(count):
                _read_gguf_string(fh, skip=True)
            return {"_array_type": elem_type, "_count": count}
        # Nested arrays
        if count <= _MAX_CAPTURED_ARRAY_ITEMS:
            return [_read_gguf_value(fh, elem_type, depth + 1) for _ in range(count)]
        for _ in range(count):
            _read_gguf_value(fh, elem_type, depth + 1)
        return {"_array_type": elem_type, "_count": count}
    raise ValueError(f"Unsupported GGUF metadata value type: {value_type}")


def _lookup_arch_kv(metadata: dict[str, Any], arch: str, suffix: str) -> Any:
    if arch:
        direct_key = f"{arch}.{suffix}"
        if direct_key in metadata:
            return metadata[direct_key]
    dot_suffix = f".{suffix}"
    for key, value in metadata.items():
        if key.endswith(dot_suffix):
            return value
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def inspect_gguf_header(path: Path | str) -> dict[str, Any]:
    """Inspect a GGUF v2/v3 binary header and tensor table using pure stdlib Python.

    Extracts architecture metadata, block/context/expert counts, hybrid SSM/DeltaNet
    signals, and scans tensor names for `nextn.` / MTP speculative head weights without
    loading tensor weight payloads.
    """
    gguf_path = Path(path)
    if not gguf_path.is_file():
        raise FileNotFoundError(f"GGUF file not found: {gguf_path}")
    file_size_bytes = gguf_path.stat().st_size

    with gguf_path.open("rb") as fh:
        magic = _read_exact(fh, 4)
        if magic != GGUF_MAGIC:
            raise ValueError(f"Invalid GGUF magic {magic!r} (expected {GGUF_MAGIC!r})")
        version, tensor_count, kv_count = struct.unpack("<IQQ", _read_exact(fh, 20))
        if version not in GGUF_SUPPORTED_VERSIONS:
            raise ValueError(f"Unsupported GGUF version {version} (supported: {GGUF_SUPPORTED_VERSIONS})")
        if kv_count > _MAX_KV_COUNT:
            raise ValueError(f"GGUF kv_count {kv_count} exceeds safety limit {_MAX_KV_COUNT}")
        if tensor_count > _MAX_TENSOR_COUNT:
            raise ValueError(f"GGUF tensor_count {tensor_count} exceeds safety limit {_MAX_TENSOR_COUNT}")

        metadata: dict[str, Any] = {}
        for _ in range(kv_count):
            key = _read_gguf_string(fh) or ""
            (val_type,) = struct.unpack("<I", _read_exact(fh, 4))
            val = _read_gguf_value(fh, val_type)
            # Keep compact scalar/short-string metadata; omit giant chat templates/tokenizer blobs.
            if isinstance(val, str) and len(val) > 512:
                metadata[key] = f"{val[:120]}... ({len(val)} chars)"
            else:
                metadata[key] = val

        mtp_tensors: list[str] = []
        mtp_tensor_count = 0
        ssm_tensor_count = 0
        moe_tensor_count = 0
        total_elements = 0

        for _ in range(tensor_count):
            tname = _read_gguf_string(fh) or ""
            (n_dims,) = struct.unpack("<I", _read_exact(fh, 4))
            if n_dims > 16:
                raise ValueError(f"GGUF tensor {tname!r} has invalid n_dims={n_dims}")
            if n_dims > 0:
                dims = struct.unpack(f"<{n_dims}Q", _read_exact(fh, n_dims * 8))
                total_elements += math.prod(dims)
            # ggml_type (uint32) + data offset (uint64)
            _read_exact(fh, 12)

            lower = tname.lower()
            if any(hint in lower for hint in _MTP_TENSOR_HINTS):
                mtp_tensor_count += 1
                if len(mtp_tensors) < _MAX_CAPTURED_TENSORS:
                    mtp_tensors.append(tname)
            if any(hint in lower for hint in _SSM_TENSOR_HINTS):
                ssm_tensor_count += 1
            if any(hint in lower for hint in _MOE_TENSOR_HINTS):
                moe_tensor_count += 1

    arch = str(metadata.get("general.architecture") or "").strip()
    arch_lower = arch.lower()
    name = str(metadata.get("general.name") or metadata.get("general.basename") or gguf_path.stem).strip()

    block_count = _as_int(_lookup_arch_kv(metadata, arch, "block_count"))
    context_length = _as_int(_lookup_arch_kv(metadata, arch, "context_length"))
    embedding_length = _as_int(_lookup_arch_kv(metadata, arch, "embedding_length"))
    head_count = _as_int(_lookup_arch_kv(metadata, arch, "attention.head_count"))
    head_count_kv = _as_int(_lookup_arch_kv(metadata, arch, "attention.head_count_kv"))
    expert_count = _as_int(_lookup_arch_kv(metadata, arch, "expert_count"))
    expert_used_count = _as_int(_lookup_arch_kv(metadata, arch, "expert_used_count"))
    full_attention_interval = _as_int(_lookup_arch_kv(metadata, arch, "full_attention_interval"))
    nextn_predict_layers = _as_int(_lookup_arch_kv(metadata, arch, "nextn_predict_layers"))

    ssm_keys = sorted(
        key for key in metadata
        if any(hint in key.lower() for hint in _SSM_KEY_HINTS)
    )
    is_moe = bool((expert_count is not None and expert_count > 1) or moe_tensor_count > 0)
    is_hybrid_ssm = bool(
        ssm_keys
        or ssm_tensor_count > 0
        or any(hint in arch_lower for hint in _SSM_ARCH_HINTS)
    )
    has_mtp_head = bool(
        mtp_tensor_count > 0
        or (nextn_predict_layers is not None and nextn_predict_layers > 0)
    )
    is_embedding = bool(
        arch_lower in _EMBEDDING_ARCHS
        or ("embed" in gguf_path.name.lower() and not is_moe and not is_hybrid_ssm)
    )

    if is_embedding:
        arch_family = f"encoder_{arch_lower or 'unknown'}"
    elif is_moe and is_hybrid_ssm:
        arch_family = "moe_hybrid_ssm"
    elif is_moe:
        arch_family = "moe_transformer"
    elif is_hybrid_ssm:
        arch_family = "dense_hybrid_ssm"
    else:
        arch_family = "dense_transformer"

    estimated_params_b = round(total_elements / 1_000_000_000.0, 2) if total_elements > 0 else None

    return {
        "path": str(gguf_path),
        "file_name": gguf_path.name,
        "file_size_bytes": file_size_bytes,
        "file_size_gib": round(file_size_bytes / (1024**3), 2),
        "gguf_version": version,
        "tensor_count": tensor_count,
        "kv_count": kv_count,
        "architecture": arch,
        "arch_family": arch_family,
        "name": name,
        "quantized_by": metadata.get("general.quantized_by"),
        "file_type": _as_int(metadata.get("general.file_type")),
        "block_count": block_count,
        "context_length": context_length,
        "embedding_length": embedding_length,
        "head_count": head_count,
        "head_count_kv": head_count_kv,
        "expert_count": expert_count,
        "expert_used_count": expert_used_count,
        "full_attention_interval": full_attention_interval,
        "nextn_predict_layers": nextn_predict_layers,
        "is_moe": is_moe,
        "is_hybrid_ssm": is_hybrid_ssm,
        "has_mtp_head": has_mtp_head,
        "is_embedding": is_embedding,
        "ssm_keys": ssm_keys,
        "ssm_tensor_count": ssm_tensor_count,
        "moe_tensor_count": moe_tensor_count,
        "mtp_tensor_count": mtp_tensor_count,
        "mtp_tensors": mtp_tensors,
        "estimated_params_b": estimated_params_b,
    }


def derive_llama_flags(
    gguf_info: dict[str, Any],
    vram_gb: float = 4.0,
    ram_gb: float = 27.0,
) -> list[str]:
    """Derive optimal llama-server CLI flags from GGUF architecture metadata and host memory."""
    is_moe = bool(gguf_info.get("is_moe"))
    is_hybrid_ssm = bool(gguf_info.get("is_hybrid_ssm"))
    has_mtp_head = bool(gguf_info.get("has_mtp_head"))
    is_embedding = bool(gguf_info.get("is_embedding"))
    file_size_bytes = int(gguf_info.get("file_size_bytes") or 0)
    file_size_gib = file_size_bytes / float(1024**3)

    if is_embedding:
        ngl = "99" if vram_gb >= max(1.0, file_size_gib * 1.2) else "12"
        return [
            "--embedding",
            "--pooling",
            "cls",
            "--n-gpu-layers",
            ngl,
            "--parallel",
            "4",
            "--kv-unified",
            "--ubatch-size",
            "2048",
        ]

    flags: list[str] = []

    # GPU offload & MoE placement: offload dense attention/SSM/shared layers to VRAM,
    # keeping sparse routed MoE expert matrices in host RAM on <= 8 GiB VRAM hosts.
    if is_moe:
        flags.extend(["--n-gpu-layers", "99"])
        if vram_gb <= 8.0 or (file_size_gib > 0.0 and file_size_gib > vram_gb * 0.85):
            flags.append("--cpu-moe")
    else:
        if file_size_gib > 0.0 and file_size_gib <= vram_gb * 0.75:
            flags.extend(["--n-gpu-layers", "99"])
        elif vram_gb >= 4.0:
            flags.extend(["--n-gpu-layers", "12"])
        else:
            flags.extend(["--n-gpu-layers", "0"])

    # Speculative decoding: prefer native MTP head weights (`nextn.*`) when present;
    # fall back to zero-VRAM ngram-mod only for pure-transformer models.
    if has_mtp_head:
        flags.extend([
            "--spec-type",
            "draft-mtp",
            "--spec-draft-n-max",
            "2",
            "--spec-draft-n-min",
            "1",
        ])
    elif not is_hybrid_ssm and (file_size_gib == 0.0 or file_size_gib >= 4.0):
        flags.extend(["--spec-type", "ngram-mod"])

    # Flash attention + quantized KV cache cuts KV footprint ~50% on memory-constrained hosts.
    if ram_gb <= 64.0 or vram_gb <= 16.0:
        flags.extend([
            "--flash-attn",
            "on",
            "--cache-type-k",
            "q8_0",
            "--cache-type-v",
            "q8_0",
        ])

    # Hybrid SSM/DeltaNet recurrent state checkpoints are incompatible with `--cache-reuse`;
    # emit `--cache-reuse` only for pure-transformer architectures.
    if not is_hybrid_ssm:
        flags.extend(["--cache-reuse", "256"])

    return flags


def explain_llama_flags(
    gguf_info: dict[str, Any],
    vram_gb: float = 4.0,
    ram_gb: float = 27.0,
) -> dict[str, Any]:
    """Return derived llama-server flags alongside forbidden flags and human-readable reasons."""
    flags = derive_llama_flags(gguf_info, vram_gb=vram_gb, ram_gb=ram_gb)
    forbidden: list[str] = []
    reasons: list[str] = []

    if gguf_info.get("is_embedding"):
        reasons.append("Encoder/embedding architecture detected: enabling --embedding --pooling cls.")
    else:
        if gguf_info.get("is_moe"):
            if "--cpu-moe" in flags:
                reasons.append(
                    f"MoE architecture ({gguf_info.get('expert_count')} experts, "
                    f"{gguf_info.get('expert_used_count')} active) on {vram_gb:.1f} GiB VRAM: "
                    "offloading non-expert layers (--n-gpu-layers 99) while keeping routed experts on CPU (--cpu-moe)."
                )
            else:
                reasons.append("MoE architecture fits in VRAM: full GPU offload (--n-gpu-layers 99).")
        if gguf_info.get("has_mtp_head"):
            reasons.append(
                f"Native MTP prediction head detected ({gguf_info.get('mtp_tensor_count', 0)} nextn/mtp tensors): "
                "enabling --spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-n-min 1."
            )
        if gguf_info.get("is_hybrid_ssm"):
            forbidden.append("--cache-reuse")
            reasons.append(
                "Hybrid SSM/DeltaNet architecture detected: omitting --cache-reuse to avoid recurrent-state invalidation."
            )
        else:
            reasons.append("Pure transformer attention: enabling --cache-reuse 256 for prefix reuse.")
        if "--flash-attn" in flags:
            reasons.append("Enabling --flash-attn on with Q8_0 KV cache quantization for VRAM/RAM efficiency.")

    return {
        "flags": flags,
        "forbidden_flags": forbidden,
        "reasons": reasons,
        "vram_gb": vram_gb,
        "ram_gb": ram_gb,
    }


def compute_sha256(path: Path | str, chunk_size: int = 8 * 1024 * 1024) -> str:
    """Stream SHA-256 hex digest of a file without loading it into RAM."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def get_benchmark_dir(override: Path | str | None = None) -> Path:
    """Resolve benchmark receipt output directory from argument or AI_BENCHMARK_DIR."""
    if override is not None:
        return Path(override)
    env_dir = os.environ.get("AI_BENCHMARK_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path(DEFAULT_BENCHMARK_DIR)


def _read_json_bounded(path: Path) -> Any:
    try:
        if not path.is_file() or path.stat().st_size > _MAX_ARTIFACT_BYTES:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None


def load_latest_benchmark(bench_dir: Path | str | None = None) -> dict[str, Any] | None:
    """Return the newest `bench-*.json` receipt from primary or fallback benchmark dirs."""
    search_dirs: list[Path] = []
    if bench_dir is not None:
        search_dirs.append(Path(bench_dir))
    else:
        primary = get_benchmark_dir()
        search_dirs.append(primary)
        fallback = Path(FALLBACK_BENCHMARK_DIR)
        if fallback != primary:
            search_dirs.append(fallback)

    candidates: list[tuple[float, str, Path]] = []
    for directory in search_dirs:
        try:
            if not directory.is_dir():
                continue
            for entry in directory.iterdir():
                if entry.is_file() and entry.name.startswith("bench-") and entry.suffix == ".json":
                    st = entry.stat()
                    candidates.append((st.st_mtime, entry.name, entry))
        except OSError:
            continue

    if not candidates:
        return None

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    for _, _, receipt_path in candidates[:8]:
        data = _read_json_bounded(receipt_path)
        if isinstance(data, dict):
            out = dict(data)
            out.setdefault("receipt_path", str(receipt_path))
            return out
    return None


def summarize_registry_for_dashboard(
    repo_root: Path | str | None = None,
    bench_dir: Path | str | None = None,
    registry_path: Path | str | None = None,
) -> dict[str, Any]:
    """Read-only summary of capability slots and latest benchmark for `/api/models/local-perf`."""
    registry_slots: dict[str, Any] = {}
    registry_source: str | None = None
    try:
        reg = load_capability_registry(registry_path=registry_path, repo_root=repo_root)
        registry_source = str(reg.get("_source_path") or "") or None
        raw_slots = reg.get("slots")
        if isinstance(raw_slots, dict):
            for slot_name, slot_cfg in raw_slots.items():
                if not isinstance(slot_cfg, dict):
                    continue
                registry_slots[str(slot_name)] = {
                    "kind": slot_cfg.get("kind"),
                    "model_id": slot_cfg.get("model_id"),
                    "display_name": slot_cfg.get("display_name"),
                    "gguf_file": slot_cfg.get("gguf_file"),
                    "arch_family": slot_cfg.get("arch_family"),
                    "total_params_b": slot_cfg.get("total_params_b"),
                    "active_params_b": slot_cfg.get("active_params_b"),
                    "has_mtp_head": slot_cfg.get("has_mtp_head"),
                    "is_hybrid_ssm": slot_cfg.get("is_hybrid_ssm"),
                    "provider_adapter": slot_cfg.get("provider_adapter"),
                    "min_context_k": slot_cfg.get("min_context_k"),
                    "service_unit": slot_cfg.get("service_unit"),
                    "recommended_flags": slot_cfg.get("recommended_flags"),
                    "upgrade_candidate": slot_cfg.get("upgrade_candidate"),
                    "upgrade_candidates": slot_cfg.get("upgrade_candidates"),
                    "dimensions": slot_cfg.get("dimensions"),
                    "supports_fim": slot_cfg.get("supports_fim"),
                    "supports_rerank": slot_cfg.get("supports_rerank"),
                }
    except Exception:
        registry_slots = {}

    latest_benchmark = load_latest_benchmark(bench_dir=bench_dir)
    return {
        "registry_source": registry_source,
        "registry_slots": registry_slots,
        "latest_benchmark": latest_benchmark,
    }
