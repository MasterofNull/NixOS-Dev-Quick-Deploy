---
name: performance-profiler
description: "Measurement-driven performance workflow for this AI stack (baseline, bottleneck type, profile, fix, re-measure) with aq-report latency/cache keys and the local-model limits. Use when investigating slow API responses, CPU/memory/I-O hot spots, slow Postgres queries or cache efficiency."
---

# Skill: performance-profiler

## Description
Provides systematic performance analysis patterns for identifying bottlenecks and optimizing code. Focuses on measurement-driven optimization with clear before/after metrics.

## When to Use
- Investigating slow API responses
- Profiling CPU or memory usage
- Optimizing database queries
- Reducing latency in critical paths
- Capacity planning and scaling decisions

## Tool availability
Present on this host: `strace`, `jq`, `psql`, `redis-cli`, `curl`, `systemd-analyze`.
NOT on PATH (no restart or manifest gate needed, reach them live): `py-spy`, `kernprof` (line_profiler), `pidstat` (sysstat), `iotop`, `ab` (apacheHttpd), `perf` (linuxPackages perf). Run them as `aq-tool <pkg> [args...]`, e.g. `aq-tool py-spy top --pid <pid>`. `aq-tool` resolves packages from this repo's pinned flake.lock nixpkgs and runs the package's main program (`nix run`); that fits `py-spy`, `iotop`. For tools whose binary is not the package main program (`pidstat` in sysstat, `ab` in apacheHttpd, `perf`), use `nix shell <pkg>` from the same pin or prefer `strace -c` / `systemctl show`. Not verified by execution here.

## Hard limits
- Never load-test :8080 (llama.cpp, parallel=1) or :8081; profile the coordinator/AIDB instead.
- Tuning must respect GPU layers <= 12 (Renoir APU, 4 GB shared) and 27 GB total RAM (22.5 GB model / 1.0 GB KV / 3.0 GB OS reserve).

## Performance Analysis Protocol

### Phase 1: Baseline Measurement
Always measure before optimizing.

```bash
# API latency baseline
for i in {1..10}; do
  curl -w "%{time_total}\n" -o /dev/null -s http://127.0.0.1:8003/health
done | awk '{sum+=$1} END {print "Avg:", sum/NR, "s"}'

# Service resource baseline
systemctl show <service>.service --property=MemoryCurrent,CPUUsageNSec
```

### Phase 2: Identify Bottleneck Type

| Type | Symptoms | Tools |
|------|----------|-------|
| CPU-bound | High CPU%, slow computation | `top`, `py-spy`, `perf` |
| Memory-bound | High memory, GC pauses | `memory_profiler`, `tracemalloc` |
| I/O-bound | Wait time, blocking calls | `strace`, `iotop`, `async` |
| Network-bound | Latency, connection delays | `curl -w`, `tcpdump` |

### Phase 3: Profiling

#### Python Profiling
```bash
# CPU profiling
python3 -m cProfile -s cumtime <script.py> | head -30

# Line profiling (install line_profiler)
aq-tool kernprof -l -v <script.py>

# Memory profiling
python3 -m memory_profiler <script.py>

# Live profiling
aq-tool py-spy top --pid $(pgrep -f <process>)
aq-tool py-spy record -o profile.svg --pid $(pgrep -f <process>)
```

#### System Profiling
```bash
# Process stats
pidstat -p $(pgrep <process>) 1 10   # needs sysstat, see Tool availability

# I/O stats
aq-tool iotop -p $(pgrep <process>)

# System calls
strace -c -p $(pgrep <process>)
```

### Phase 4: Common Optimizations

#### Database Queries
```bash
# PostgreSQL slow query log
psql -U ai_user -d aidb -c "SELECT query, calls, mean_time FROM pg_stat_statements ORDER BY mean_time DESC LIMIT 10;"

# Explain analyze
psql -U ai_user -d aidb -c "EXPLAIN ANALYZE <your-query>;"
```

#### Caching
```bash
# Check Redis cache stats
redis-cli info stats | rg "keyspace_hits|keyspace_misses"

# Calculate hit rate
redis-cli info stats | awk -F: '/keyspace/ {print $1, $2}'
```

#### Connection Pooling
```bash
# Check connection count
ss -s
psql -U ai_user -d aidb -c "SELECT count(*) FROM pg_stat_activity;"
```

### Phase 5: Verify Improvement

```bash
# Re-run baseline measurement
for i in {1..10}; do
  curl -w "%{time_total}\n" -o /dev/null -s http://127.0.0.1:8003/health
done | awk '{sum+=$1} END {print "Avg:", sum/NR, "s"}'

# Compare with baseline
echo "Baseline: X.XXs -> New: Y.YYs = Z% improvement"
```

## Quick Commands

### Service Performance
```bash
# Memory usage by service
systemctl show ai-*.service --property=MemoryCurrent | sort -t= -k2 -h

# CPU usage snapshot
top -b -n 1 | rg "ai-|llama|python"

# Service timing
systemd-analyze blame | head -10
```

### AI Stack Specific
```bash
# Route search latency
scripts/ai/aq-report --format=json | jq '.route_search_latency_decomposition.overall_p95_ms'

# Embedding cache hit rate (keys: hits, misses, hit_pct, source)
scripts/ai/aq-report --format=json | jq '.cache'
# Discover other measured sections: scripts/ai/aq-report --format=json | jq 'keys'

# LLM inference latency
curl -sS http://127.0.0.1:8080/health | jq '.stats'
```

### Load Testing
```bash
# Simple concurrent requests (coordinator only, never :8080)
seq 10 | xargs -P 10 -I {} curl -s -o /dev/null -w "%{time_total}\n" http://127.0.0.1:8003/health

# ab (apacheHttpd) is not on PATH and `aq-tool` runs a package's main program (httpd), so use the xargs form above.
```

## Optimization Checklist

- [ ] Measure baseline before any changes
- [ ] Identify bottleneck type (CPU/memory/I/O/network)
- [ ] Profile to find specific hot spots
- [ ] Apply targeted fix (not premature optimization)
- [ ] Verify improvement with same measurement
- [ ] Document results and rollback plan

## Token Efficiency Rules
1. Always measure first - don't optimize without data.
2. Fix one bottleneck at a time to isolate impact.
3. Use profilers over manual inspection.
4. Target the highest-impact bottleneck first (80/20 rule).
5. Keep optimization changes minimal and reversible.
