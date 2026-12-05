# AgentForge v0.4.0 - major upgrade changelog

## Implemented changes

| Previous behavior | New behavior | Evidence and limitation |
|---|---|---|
| Unbounded candidate writable layer | Read-only root, bounded 16 MiB tmpfs work volume, read-only holder and inspected resource settings | Code implemented; real daemon acceptance skipped |
| Unconditional local-agent refusal | Live fail-closed capability gate and connected provider/engine path | Missing-daemon and unsafe-override refusal tested; no model recovery executed |
| Provider HTTP read in runner | Bounded subprocess worker with cancellation and response validation | Real subprocess cancellation tested using simulated stuck worker; server cancellation unknown |
| Simplified Gym adapter | Canonical software incident session with structured actions, terminal verification and trajectories | Code implemented; actual Gym checker skipped |
| Single-fault RL | Partial-observation multi-fault simulator, frozen evaluation policy, unseen triple-fault holdout | 36,000 actual training episodes |
| Nine incident families | Ten, adding concurrent credit processing race recovery | Three native seeds, positive/negative and mutation cases |
| Repeated identical probes | Two seeded request variants for application incidents | Variant generation and native verifier regression tested |
| Diagnostic trajectory export only | Reviewed successful demonstration, negative trajectory and comparable preference pair | 3 transitions, 2 SFT rows, 1 preference pair in test workflow |
| Static Harbor export | Single-trial parser, binary reward validation, provenance and duplicate-safe import | Synthetic result files only; four exportable DB tasks; no real Harbor run |
| Separate admission paths | Shared per-user POSIX lock, resource checks, cancellation while waiting | Native regression; daemon/model concurrency unverified |
| Experiment status only | Episode event-stream API and capability/provider selection UI | API regression; browser navigation blocked |
| Static release blockers | Executable acceptance checks with required/optional status | Verdict unit test, component runs; complete release harness not executed here |

## Files added

- `agentforge/admission.py`, `capabilities.py`, `provider_worker.py`: resource admission, live security gate, bounded local inference worker.
- `agentforge/canonical_gym.py`, `advanced_rl.py`: canonical environment adapter and separate multi-fault trainer.
- `agentforge/demonstrations.py`: reviewed synthetic scripted-recovery trajectory.
- `agentforge/task_assets/race-condition-recovery/`: task specification and intentionally faulty concurrent application.
- `scripts/autonomous_acceptance.py`, `scripts/target_performance.py`: genuine three-task model acceptance and WSL host RAM measurement scripts.
- `tests/test_iteration4.py`: contracts, positive training, probe variants, frozen policy, Harbor import, cancellation, live integration tests.
- `reports/v4-*`: actual outputs from tests, native baselines, RL, performance and dependency/browser attempts.
- `V04_CHANGELOG.md`, `PERFORMANCE_REPORT.md`: release evidence and change record.

## Files modified

- `agentforge/__init__.py`, `pyproject.toml`: version 0.4.0.
- `agentforge/runtime.py`, `docker_verify.py`, `verify.py`: bounded workspace, candidate snapshot and checker separation, varied probes.
- `agentforge/engine.py`, `scheduler.py`, `local_agent.py`: integrate provider-driven episodes, budgets, admission, cancellation, provenance and tools.
- `agentforge/application_incidents.py`: concurrent workload and additional probe variants.
- `agentforge/training_data.py`: validated positive and negative exports, pairing, duplicate exclusion and checksums.
- `agentforge/harbor_adapter.py`: import and validation of an exact single trial with source digest provenance.
- `agentforge/cli.py`, `api.py`, `dashboard.html`: provider/profile parameters, integration health and events.
- `scripts/validate_local.py`: executable native/integration/release gates.
- `tests/test_iteration2.py`: adapt assertions to the new bounded tool command and deterministic missing-daemon gate test; no recovery assertions weakened.
- `README.md`, `PROGRESS.md`, `FINAL_VALIDATION.md`, `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`, `docs/`: updated status and instructions.

## Intentional scope decisions

No mandatory cloud services, no privileged install, no large-model download, no React build migration, no fabricated lockfile, no forced Harbor compatibility for application probes, and no placeholder registration of the five missing incident families. Positive training is deliberately restricted to reviewed synthetic demonstrations; arbitrary model trajectories are not yet eligible. The adaptive agent name currently aliases the same local loop, not a distinct evaluated algorithm. This is a significant source-code upgrade, not an accepted autonomous release.
