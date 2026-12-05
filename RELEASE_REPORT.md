# AgentForge 1.0.0rc2 - final integration handoff

## Current decision
**Stable v1.0 acceptance remains BLOCKED.** The source version remains 1.0.0rc2; this is a targeted update to the existing candidate, not RC3 or a stable release. The 15 incident families and lightweight stack are frozen. The Linux sandbox is not the target Windows/WSL2 machine. `doctor` reports no Docker daemon, Harbor, Gymnasium, Ollama or llama.cpp; real Chromium navigation again failed with `ERR_BLOCKED_BY_ADMINISTRATOR`. No safety gate was bypassed. No paid API or large-model download was used.

## Current changes compared with the delivered RC2 archive
- `agentforge/scheduler.py`: kernel-released per-store scheduler worker lock across claiming, execution, recovery and finalization. A replacement worker marks linked abandoned jobs/episodes interrupted and preserves partial events; it attempts ownership-checked Docker cleanup only for an abandoned linked Docker episode and records pending cleanup on failure. Does not establish direct CLI/unlinked startup recovery or daemon cleanup acceptance.
- `agentforge/admission.py`, `agentforge/engine.py`, `agentforge/local_agent.py`, `agentforge/canonical_gym.py`: effective available memory considers Linux cgroup-v2 headroom and system memory. Docker workloads reserve four configured 512 MiB container limits plus 1 GiB headroom; autonomous workloads add known installed-model storage size plus context reserve or a profile-based fallback. Estimates may be conservative and do not measure model RSS or Windows-host consumption. Already-cancelled requests record a terminal cancellation without waiting on another episode's lock; no sandbox can initialize in that forced-cancel path. Recorder write failures no longer prevent the existing error finalization attempt.
- `agentforge/api.py`, `agentforge/dashboard.html`: terminal stream drain handles finalization races and emits explicit end events; the dashboard reconnects transient streams, resets action views between episodes and safely renders text.
- `scripts/validate_local.py`: schema v6 release verdict requires the complete named set of mandatory checks, rejects duplicates and optionalization, and records missing evidence. Autonomous browser and clean full optional-dependency installation must actually pass. A report is not authorization.
- `scripts/browser_smoke.py`, `scripts/coordinated_acceptance.py`: real browser workflow includes actual model selection, recorded autonomous decisions, independent evaluation, active episode cancellation and dataset export, when requested. In-process server shares only trusted live gate evidence. Reports persist even on failure; the actual browser attempt here was blocked before any browser assertions ran. The new autonomous workflow is implemented but not exercised.
- `scripts/wheel_smoke.py`: optional clean offline installation from a supplied wheelhouse and exact-version SHA-256 lock; checks `pip check`, direct extra constraints and imports. Rejects online/unpinned/include directives. Target dependency lock/wheelhouse still must be prepared and checked on the target host. The existing core-only smoke remains separate evidence.
- `tests/test_stable_release_reliability.py`: eight new tests covering actual worker process death, refusal to recover a live worker, pre-cancellation under contention, modeled resource admission, complete required release evidence, offline lock validation, event-stream resume/termination and blocked autonomous browser evidence.
- `README.md`, `docs/integrations.md`, `docs/threat-model.md`: target preparation commands and explicit limits. Version and incident counts unchanged.

## Current evidence
Raw logs and recorded results: `reports/final-handoff/`. Earlier RC2 evidence remains under `reports/release-hardening/` and is historical, not new test evidence.

- Focused command: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q tests/test_stable_release_reliability.py tests/test_iteration3.py::test_episode_cancel_before_start tests/test_iteration3.py::test_live_api_workflow tests/test_iteration2.py::test_scheduler_and_analytics tests/test_release_hardening.py::test_coordinated_failure_retains_evidence`: **12 passed in 5.82 s**. An actual child process exited without unwinding its worker lock, and the replacement processed the next native job. Model/resource limit test uses mocked available RAM; the browser-blocked unit test uses a mocked refusal, separately from actual daemon-unavailable execution.
- `python scripts/coordinated_acceptance.py --output <fresh-dir> --provider ollama --model unavailable --measure-host --browser`: exit 1; six blocked checks, no actual model calls. The placeholder model was not a real installed model. `python scripts/browser_smoke.py --output <fresh-report>`: exit 1, actual Chromium launched but navigation blocked before any browser checks. Failure report retained. No browser acceptance pass.
- Fresh native baseline matrix: 15 tasks, 3 seeds (0/17/42), 45/45 Oracle strict successes, 0/45 No-op successes, all 90 completed. Recorded raw rows from the current full regression's native baseline tests. `reports/final-handoff/native-baselines.json`. Docker baseline count: zero.
- Fresh RL command: `python -m agentforge train-rl --advanced --episodes 12000 --seed 23 --eval-runs 300 --output <path>`; independently evaluated via `python -m agentforge evaluate-policy <path> --eval-runs 300`: 295/300 seen, 275/300 unseen triple-fault recoveries. Actual CPU simulator, not real software-environment or LLM training.
- Existing RC2 reviewed training corpus independently revalidated: 27 offline RL transitions, 18 SFT records, 9 preferences, 9 failure-analysis records. Counts and SHA-256 checksums match. These are prior recorded scripted episodes; no new model-generated examples or new full corpus run claimed. `dataset-integrity.json`.
- Offline package wheel build: `python -m pip wheel --no-index --no-build-isolation --no-deps . -w <dir>` passed, wheel 92,044 bytes, 61 members, all 15 task manifests, dashboard, RL policy and updated modules present. SHA-256 in `wheel-assets.json`. Current clean installation smoke status is recorded below; the old RC2 wheel smoke is historical.
- Syntax: Python compileall and Node JavaScript syntax check passed.

### Current native timing comparison
Matched task/seed/agent workloads, 45 samples per agent. Current vs preceding RC2 median seconds (uncontrolled load, not a statistically robust speedup or target-host measurement):

| Metric | Prior RC2 | Current | Observed change |
|---|---:|---:|---:|
| Oracle episode | 2.9409 | 2.8432 | -3.32% |
| Oracle verification | 1.9750 | 1.8668 | -5.48% |
| No-op episode | 1.9667 | 1.8739 | -4.72% |
| No-op verification | 1.9506 | 1.8587 | -4.71% |

Available Linux environment: Python 3.13.5, 5 vCPUs, about 5.81 GiB reported system RAM with 4 GiB cgroup cap; effective available RAM at doctor snapshot 3.30 GiB. Target Windows peak RAM, cold/warm Docker startup, actual local inference throughput and TTFT not measured. Current local provider is nonstreaming; accurate TTFT remains unimplemented. No claim of meeting the 14 GB Windows-host target.

## Target acceptance commands
Stop older AgentForge workers before using this source against the same database. Open the extracted folder in WSL2, install dependencies with `sh scripts/setup.sh`, activate `.venv`, start Docker and verify `docker info`, explicitly pull `python:3.12-slim`, and check `ollama list` or start an installed llama.cpp server. Install compatible Harbor and Chromium (`python -m playwright install chromium`). Use the README's target-wheelhouse recipe to create the hash-pinned lock from actual downloaded target wheels; no model is automatically downloaded. Run sequentially:

```bash
sh scripts/setup.sh
source .venv/bin/activate
python -m agentforge doctor
docker info
docker pull python:3.12-slim
ollama list
python -m playwright install chromium
python scripts/validate_local.py --mode release --provider ollama --model YOUR_INSTALLED_MODEL --output release-validation.json --evidence-dir validation-evidence --wheelhouse wheelhouse --dependency-lock target-dependencies.lock
```

Replace `YOUR_INSTALLED_MODEL` with an actual installed model. For llama.cpp specify `--provider llama.cpp` and its actual installed model identifier. `sh scripts/start.sh` launches the local dashboard. Do not run multiple admission-intensive validation commands simultaneously. `release_ready: true` requires the full named acceptance set to pass; any missing/blocked/failed check must prevent stable publication. Review raw evidence, not just a boolean.

## Remaining explicit blockers
- External: actual WSL2/Docker daemon with verified tmpfs, model provider/model, Harbor, Gymnasium and functioning browser access; target-specific wheelhouse/lock and Windows host measurement. No daemon/model/browser success is claimed here.
- Engineering: real-runtime bugs cannot be fixed from unavailable evidence; broader Harbor application compatibility and genuine independent multi-container network scenarios remain incomplete. Complete direct CLI/unlinked crash recovery, storage retention, fully atomic lifecycle finalization, exact model residency accounting, and streaming inference/TTFT remain gaps. The conservative admission policy may double-count a resident model and refuse a valid workload; validate on the target. Real Docker and server-side cancellation/cleanup are unverified. License approval remains with the owner (Apache-2.0 recommendation retained).
- Do not label this stable, bypass the gate, or start another native-only feature cycle. The next necessary step is target integration and correction of observed failures.

## Current full regression and clean wheel smoke
The complete regression command `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q` finished in 505.61 seconds: **155 passed, 1 failed, 18 skipped**. The only failure was `tests/test_iteration2.py::test_autonomous_gate`: an early missing-model error replaced the expected fail-closed Docker-unavailable error. The original gate-first error ordering was restored, without removing or weakening the gate. No tests were changed to accommodate the failure.

A fresh targeted command on the corrected source covered the eight new reliability tests, the original cancellation/API/scheduler workflows, retained failure evidence, the original failing test, the no-environment-override gate test and native refusal of untrusted agents: **15 passed, 0 failed in 6.72 seconds**. Logs: `regression.log` and `post-correction.log`. Four earlier focused correction checks also passed; an invalid preliminary test selector ran no tests and was replaced by the correct selector. A second complete regression suite was not executed after this one-line correction. Do not report the corrected source as having a fresh 156/156 full-suite pass. The complete suite and focused retest are distinct evidence.

After correction, `python scripts/wheel_smoke.py --output <fresh-directory>` returned 0. The 92,043-byte wheel was rebuilt offline and installed into a fresh isolated virtual environment. All 15 registered task definitions and dashboard/policy assets were confirmed, and an installed-package native configuration-drift Oracle recovery completed with reward 1.0. SHA-256: `50ce0f7a712ead60026658f5dd0bc037efb35115ce1f9bddbcedfee30936dbf9`. `corrected-wheel-smoke.json`, `corrected-wheel.log` and `corrected-wheel-episode.log` retain the actual results. The pre-correction wheel asset inspection is historical within this iteration. Full optional dependencies were not clean-installed because a target wheelhouse/lock is unavailable. Stable release acceptance is blocked.

---

# Historical RC2 release report (before the current integration handoff)
The following preserved report describes the preceding delivered RC2 snapshot. Its test counts, datasets, packaging and timing evidence are historical where superseded above.

# AgentForge 1.0.0rc2 - stable release acceptance report

## Decision
**Stable v1.0 acceptance BLOCKED.** This is a release-hardening candidate, not a stable release. No new incident families, new frontend stack or paid dependency were introduced. The RC2 identifier distinguishes this source from RC1, not a claim of completion. Docker, Harbor, Gymnasium and both supported local model servers are absent from this Linux environment; the target Windows/WSL2 host is not accessible. Earlier real browser navigation was blocked by an administrator policy. No isolation gate was bypassed and no real autonomous recovery is claimed.

## Changes since RC1
- `scripts/validate_local.py`: persistent per-session evidence directories, atomic report checkpoints, and consolidated Docker/Gymnasium/local-model checks. Failed or blocked mandatory checks prevent acceptance. Security authorization is never read from disk.
- `scripts/coordinated_acceptance.py`: single worker for live Docker gate, the seed-42 baseline pairs already executed by that gate, an additional seed-17 baseline pair for each registered task, canonical Gymnasium checker and episode, three real local-model attempts and Windows host RAM sampling during those attempts. The worker retains results, trajectories and samples; it is blocked here. No claimed timing improvement from the consolidation.
- `agentforge/capabilities.py`: optional evidence directory for real baseline and mutation runs within the live gate, still process-local and fingerprinted. No file is treated as a capability token.
- `agentforge/engine.py`: SQLite connections explicitly close after commit or rollback, instead of relying on garbage collection. Existing Store callers use context managers.
- `agentforge/training_data.py`, `api.py`, `cli.py`, `dashboard.html`: failure-analysis export of actual reviewed failed transitions. Successful transitions are excluded from that export. No arbitrary unreviewed model data or private Oracle actions are emitted.
- `scripts/collect_training.py`: reviewed positive and negative trajectories across three designated synthetic training task families and three seeds per family, with provenance, manifests and expected-count checks.
- `scripts/wheel_smoke.py`: offline wheel build, clean-venv installation, installed task/dashboard/policy asset checks and a native recovery smoke test. Initial competing smoke timed out waiting for the cross-process admission lock; sequential retest is recorded below.
- `tests/test_release_hardening.py`: explicit connection closure/rollback, blocked coordinated acceptance evidence, and failure-analysis trajectory tests.
- Package version metadata, README, integration/dataset documentation, observed dependency versions and license metadata updated. The API/dashboard version labels were aligned after the regression run began; no behavior change in those labels. Python and JavaScript syntax checks passed after alignment.

## Native baseline validation
Fresh native regression data: 15 incident families, three seeds (0, 17, 42) each. Every Oracle passed and every No-op failed strictly, with all 90 episodes completed. See `reports/release-hardening/native-baselines.json` for raw per-episode results. No Docker episode was executed.

| Incident family | Oracle strict successes | No-op strict successes | Docker |
|---|---:|---:|---|
| API contract | 3/3 | 0/3 | Blocked |
| Partial migration | 3/3 | 0/3 | Blocked |
| Background job | 3/3 | 0/3 | Blocked |
| Configuration drift | 3/3 | 0/3 | Blocked |
| Corrupted data | 3/3 | 0/3 | Blocked |
| Event replay | 3/3 | 0/3 | Blocked |
| Authorization regression | 3/3 | 0/3 | Blocked |
| Cache consistency | 3/3 | 0/3 | Blocked |
| Transaction atomicity | 3/3 | 0/3 | Blocked |
| Race condition | 3/3 | 0/3 | Blocked |
| Dependency conflict | 3/3 | 0/3 | Blocked |
| Memory leak | 3/3 | 0/3 | Blocked |
| Deployment rollback | 3/3 | 0/3 | Blocked |
| Multi-service communication | 3/3 | 0/3 | Blocked |
| Cascading recovery | 3/3 | 0/3 | Blocked |

## Actual regression and RL results
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q`: **148 passed, 18 skipped, 0 failed**, 517.22 seconds, exit 0. The 18 skipped tests concern Docker/Gymnasium. Three new focused tests are included in that full run. `python -m compileall -q agentforge scripts tests` and `node --check /tmp/af-rc2-dashboard.js` passed. The API/dashboard version labels were subsequently aligned during the run; a focused version check is recorded separately if run.

Fresh advanced simulator training: 12,000 episodes, seed 23, 300 evaluation scenarios per split. Learned policy: 297/300 seen and 274/300 unseen triple-fault recoveries. Frozen policy independent evaluation: 295/300 seen (98.33%) and 275/300 unseen (91.67%). See `reports/release-hardening/advanced-rl.json` and `saved-policy-evaluation.json`. This is tabular CPU Q-learning on a simulator, not LLM RL or evidence of actual autonomous software recovery.

## Docker, Harbor, Gymnasium and browser
`python scripts/coordinated_acceptance.py --output ... --provider ollama --model unavailable --measure-host` exited 1 and wrote five blocked checks because no Docker daemon exists. No actual agent attempt or provider inference was made. The model placeholder in that blocked-path test was not an installed model. No actual Docker isolation, memory enforcement, multi-container networking, cancellation or cleanup evidence was collected. Native is not a sandbox. Multi-service and cascade remain synthetic native/process-level workloads, not verified independent multi-container tasks. Docker is not VM-grade isolation.

Four database-only Harbor exports and strict parser/import remain implemented; real Harbor trials, schema compatibility and parity were not tested and application/multi-service export expansion remains unfinished. Actual Gymnasium checker is unavailable. Browser smoke was attempted in RC1 and blocked by environment policy; no new browser E2E claim. The current browser script still covers a trusted scripted workflow rather than a complete autonomous UI acceptance. Real model UI workflow requires further testing and likely integration fixes on the target machine.

## Performance and resources
Matched native task/seed/agent combinations, 45 episodes per agent in each run. Median seconds:

| Metric | RC1 | RC2 | Change |
|---|---:|---:|---:|
| Oracle episode | 2.7820 | 2.9409 | +5.71% |
| Oracle verification | 1.8573 | 1.9750 | +6.34% |
| No-op episode | 1.8824 | 1.9667 | +4.48% |
| No-op verification | 1.8748 | 1.9506 | +4.04% |

The run was on the available Linux environment, with uncontrolled load and initial concurrent packaging contention. No demonstrated native speedup. The new consolidated validation design avoids repeating the full acceptance gate across related subprocesses, but actual daemon timings and model performance cannot be measured here. Windows host peak RAM, cold/warm Docker startup, tokens/s, and actual inference latency: **not measured**. No claim that the 14 GB target is met. Admission remains single-episode and uses a basic available-memory floor; model-size/workload-aware admission, storage retention and fully automatic crash recovery are still incomplete.

## Installation and local acceptance
From the extracted source directory on the target WSL2 machine:

```bash
sh scripts/setup.sh
source .venv/bin/activate
python -m agentforge doctor
```

Start Docker, explicitly pull the base and use an already-installed local model; install compatible Harbor and Chromium as prerequisites. No automatic model download or privileged installation is performed.

```bash
docker info
docker pull python:3.12-slim
ollama list
python -m playwright install chromium
python scripts/validate_local.py --mode release --provider ollama --model YOUR_INSTALLED_MODEL --output release-validation.json --evidence-dir validation-evidence
```

Replace the placeholder with the exact identifier in `ollama list`. For llama.cpp use `--provider llama.cpp` and its installed model identity. A separate `security-check` is not necessary before the coordinated release command and would repeat acceptance in a different process. Do not run multiple admission-intensive validation commands at once. Check the persisted report and session artifacts. Resume across processes by rerunning checks in a new session; automatic selective resume/reuse is not implemented. Start the dashboard with `sh scripts/start.sh` and visit http://127.0.0.1:8000.

`requirements-linux-py313-observed.txt` is an observed 27-package dependency snapshot, not a verified cross-platform lock. Gymnasium and Harbor are absent. Full clean installation with all optional dependencies and target-platform lockfiles are not established. `docs/dependency-license-inventory.md` records local dependency metadata and recommends Apache-2.0 for owner approval. No license was applied without permission.

## Remaining work required before stable acceptance
1. On target WSL2, execute real Docker security/verification, both baseline seeds, actual local recovery on three distinct incidents (at least one strict success), and fix observed failures without relaxing security.
2. Run real Gymnasium and Harbor checks, finish applicable Harbor compatibility and isolated multi-container scenarios, and verify independent service behavior and persistence.
3. Complete real autonomous browser user journey, actual cancellation/provider behavior, resource-aware admission, crash/recovery and artifact retention gaps; measure target-host RAM, actual model telemetry and performance.
4. Verify clean optional dependency setup and target-specific locks, review license and publish only after all mandatory acceptance criteria are supported by actual evidence. Code/evidence gaps remain beyond installing prerequisites.

The consolidated validator is a tool for gathering evidence, not a security certification or proof of arbitrary-hostile workload safety. No user-editable report unlocks autonomous execution.

## Final sequential dataset and installation evidence
The sequential retest `python scripts/collect_training.py --output <fresh-directory>` exited 0. Three explicitly eligible task families, seeds 17/42/79, 18 actual recorded episodes: nine positive scripted recoveries and nine failed diagnostics. Offline RL: 27 transitions; SFT: 18; preference: 9; failure analysis: 9. All designated train. JSONL record counts and SHA-256 manifests were independently checked. These are small synthetic research datasets, not LLM-generated data or held-out performance evidence. The raw episode summaries and export files are under `reports/release-hardening/training-corpus/`.

`python scripts/wheel_smoke.py --output <fresh-directory>` exited 0 on the sequential retest: the 89,100-byte `agentforge_local-1.0.0rc2-py3-none-any.whl` built and installed offline in an isolated venv, all 15 registered tasks and installed dashboard/policy assets were checked, and an installed-package native configuration-drift Oracle episode completed with strict success and reward 1.0. Optional extras were not clean-installed. The earlier overlapping attempt timed out and is retained as evidence of admission contention, not misreported as a pass. A focused API version check confirmed the application reports 1.0.0rc2. All new evidence is included under `reports/release-hardening/`.
