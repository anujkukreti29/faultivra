# AgentForge v0.4 - measured performance

## Method

Both v0.3 and v0.4 native regression suites were executed in the same available Linux container with Python 3.13.5. The matched cohort is nine common tasks x three seeds (0, 17, 42), separately for Oracle and No-op. v0.4 additionally includes race recovery. Measurements were extracted from actual episode records, not simulated dashboard metrics. Durations exclude admission-lock waiting; system load was not controlled and v0.4 uses changed verifier probes. No statistically established speedup is claimed.

| Metric | v0.3 n=27 | v0.4 matched n=27 | v0.4 all n=30 |
|---|---:|---:|---:|
| Oracle episode median (s) | 2.7779 | 2.7683 | 2.7790 |
| No-op episode median (s) | 1.8636 | 1.7501 | 1.8136 |
| Oracle verification median (s) | 1.8473 | 1.8508 | 1.8871 |
| No-op verification median (s) | 1.8533 | 1.7428 | 1.8016 |
| Oracle episode min / max (s) | 0.9387 / 5.3145 | 0.8379 / 6.2060 | 0.8379 / 6.2060 |
| No-op episode min / max (s) | 0.0097 / 4.0574 | 0.0103 / 3.7752 | 0.0103 / 3.7752 |

Raw measurements: `reports/v4-performance.json`, `reports/v4-native-baselines.json`.

Full suite: v0.3 91 passed, 10 skipped, 199.22 s; v0.4 112 passed, 13 skipped, 223.18 s. The test counts and workloads differ, so suite times are not a speed benchmark.

## Unmeasured metrics

- Actual Docker environment startup, volume quota enforcement, cold/warm image cache latency, total Docker disk footprint and verifier/container memory: not measured (daemon unavailable).
- Actual local LLM inference latency, tokens/second, server memory and cancellation latency: not measured (no server/model available).
- Host RAM on the Intel Core Ultra 5 225H / 16 GB Windows laptop: not measured. The 14 GB target is not claimed.
- Browser rendering and event-stream latency: not measured (administrator network policy blocked navigation).
- Package archive size is not installed storage consumption. No disk or peak RAM claim is based on configured limits alone.

Run on the target WSL2 host after local Docker/model configuration:

```bash
python scripts/target_performance.py --provider ollama --model YOUR_INSTALLED_MODEL --output target-performance.json
```

The script samples total Windows host RAM through CIM, checks the <14 GiB threshold and requires a completed genuine recovery attempt. This is a first measured acceptance check, not a full cold-start/inference/storage profiler. Additional instrumentation and repeated controlled trials remain necessary.
