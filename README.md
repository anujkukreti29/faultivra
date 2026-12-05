# AgentForge v1.0 release-hardening candidate (RC2)

Local-first engineering incident recovery, agent evaluation, and reinforcement learning framework. The release candidate retains the local-first architecture and registers all 15 planned incident families. Five new families exercise offline package resolution, process RSS, release rollback, inter-process protocol recovery and cascading receipt processing. It adds a serializable CPU Q-learning policy, a separate held-out evaluation, multi-family reviewed demonstrations and dashboard RL reporting.

**Status: release candidate, not a verified stable or production release.** Docker, Gymnasium, Harbor and actual local-model recovery were not available in the build environment. The autonomous path remains disabled there. No mandatory paid API, cloud service or model download.

## Quick start (Linux / WSL2)

Extract the archive, enter `AgentForge`, and run:

```bash
sh scripts/setup.sh
source .venv/bin/activate
python -m agentforge doctor
sh scripts/start.sh
```

Use a Linux filesystem under WSL2 and Python 3.11 or newer. Python 3.13.5 was tested. The setup script installs Python extras only; it does not install privileged system components or download models. If Gymnasium cannot be installed, install the native/API extras separately:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[api,dev,monitor]'
```

Dashboard: http://127.0.0.1:8000. API: http://127.0.0.1:8000/docs. The lightweight standalone HTML dashboard has no frontend build step. Browser end-to-end remains blocked by the development environment's administrator policy; API workflows were tested.

## Native evaluation and training

```bash
python -m agentforge tasks list
python -m agentforge tasks validate race-condition-recovery --backend native
python -m agentforge run race-condition-recovery --agent oracle --backend native
python -m agentforge benchmark --backend native --agent oracle --runs 3
python -m agentforge benchmark --backend native --agent noop --runs 3
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q
python -m agentforge train-rl --advanced --episodes 12000 --seed 23 --eval-runs 300 --output advanced-rl.json
python -m agentforge evaluate-policy advanced-rl.json --eval-runs 300
```

Native execution is **trusted-only**. The advanced RL trainer is a separate CPU simulator, not LLM training and not a substitute for the canonical software environment. It holds the triple-fault combination out of training. Oracle recovery is not model performance. A No-op strict failure is expected; the individual `run` command returns 1 for an unsuccessful completed recovery.

## Training data

Run a positive and negative baseline with the same task/seed, then export to new paths:

```bash
python -m agentforge run cache-consistency-recovery --agent scripted-recovery --backend native --seed 72
python -m agentforge run cache-consistency-recovery --agent scripted --backend native --seed 72
python -m agentforge export dataset --format offline-rl --output transitions.jsonl
python -m agentforge export dataset --format sft --output sft.jsonl
python -m agentforge export dataset --format preference --output preference.jsonl
python -m agentforge export dataset --format failure-analysis --output failures.jsonl
# Or collect reviewed runs across three seeds for each eligible family:
python scripts/collect_training.py --output reviewed-corpus
```

The second command is expected to return 1. Cache consistency, memory leak and deployment rollback are explicitly training-eligible incidents for these exports; Oracle actions and unreviewed model logs are excluded. Data files are accompanied by checksummed manifests. Existing paths are not overwritten. SFT and preference records are AgentForge structured-action research schemas, not a turnkey model-trainer format.

## Docker and real local agents (requires actual acceptance)

On your own Linux/WSL2 environment, configure Docker and pull the base explicitly. An actual immutable base digest is preferable. Docker is not equivalent to a VM, and the system is not suitable for arbitrary hostile code.

```bash
docker info
docker pull python:3.12-slim
python -m agentforge security-check
```

The gate checks real isolation, writable quota, snapshot/cleanup, baseline and mutation outcomes, daemon/source/image fingerprints and rejects missing evidence. Evidence is process-local: a new CLI or dashboard process repeats live acceptance before the first autonomous episode. A successful gate check in one process is not a transferable certificate. Unsupported tmpfs volume configurations fail closed. Never bypass the gate.

Start an already-installed local Ollama model server and check the model name with `ollama list`. No model is downloaded automatically. Replace `YOUR_INSTALLED_MODEL` with an installed model identifier:

```bash
python -m agentforge run configuration-drift-recovery --agent local --backend docker --provider ollama --model YOUR_INSTALLED_MODEL --profile balanced --steps 40
python scripts/autonomous_acceptance.py --provider ollama --model YOUR_INSTALLED_MODEL --output autonomous-acceptance.json
```

Alternatively start an already-installed llama.cpp server at `127.0.0.1:8080`, use `--provider llama.cpp`, and avoid using port 8080 for the dashboard. Ollama defaults to port 11434. Actual model and Docker integration remain unverified here. The redundant `adaptive` alias was removed from public execution choices; no distinct adaptive policy was demonstrated.

## Full validation and Harbor

```bash
python scripts/validate_local.py --mode native --output native-validation.json
python -m playwright install chromium
python scripts/validate_local.py --mode integration --provider ollama --model YOUR_INSTALLED_MODEL --output integration-validation.json
python scripts/validate_local.py --mode release --provider ollama --model YOUR_INSTALLED_MODEL --output release-validation.json --evidence-dir validation-evidence --wheelhouse wheelhouse --dependency-lock target-dependencies.lock
```

Install a compatible Harbor release separately if using Harbor. The release validation remains blocked by mandatory external acceptance, even with all 15 incident families registered. The integration and release modes distinguish skipped/blocked from passed checks. The release validator preserves reports and raw outputs in a fresh session under the supplied evidence directory. It runs Docker security, baseline validation, canonical Gymnasium, autonomous attempts and the autonomous browser workflow in one process, measuring Windows host memory during the actual attempts when available. Missing, duplicate, optionalized or unsuccessful mandatory release checks prevent acceptance. Security-sensitive checks are rerun in a new process; report files never grant authorization. Interrupted validation retains completed evidence, but automatic resume/reuse across sessions is not implemented. Run one admission-intensive validation at a time. Checks have explicit deadlines.

```bash
python -m agentforge export harbor --task partial-migration-recovery --output harbor_tasks/partial-migration
harbor run -p harbor_tasks/partial-migration -a oracle
harbor run -p harbor_tasks/partial-migration -a nop
```

Only four database-only incidents support the experimental separate-verifier export. Actual Harbor schema/version, artifact handoff, and scoring parity require real execution. Imported records are marked `IMPORTED_UNATTESTED`; they are not proof of a valid benchmark run. Result import is available through `agentforge.harbor_adapter.import_trial` and used by validation code.

## Queue, replay and cleanup

```bash
python -m agentforge queue add configuration-drift-recovery --agent oracle --runs 3
python -m agentforge queue work
python -m agentforge queue list
python -m agentforge history
python -m agentforge replay EPISODE_ID
python -m agentforge replay EPISODE_ID --execute
python -m agentforge cleanup --episode EPISODE_ID
python -m agentforge cleanup --episode EPISODE_ID --confirm
```

Do not clean up an active episode; confirm ownership and inspect the preview. Cleanup is scoped to the episode's labelled containers and volumes. A scheduler owns a per-store kernel lock through execution and finalization. A replacement scheduler marks linked abandoned jobs and episodes INTERRUPTED, preserves partial events, and attempts ownership-checked Docker cleanup. Never run older versions against the same store concurrently. Direct CLI or unlinked startup failures still require manual reconciliation. If Docker cleanup is reported as pending, inspect and clean the listed episode before continuing. Cancellation of native subprocesses and simulated stuck provider-client workers is tested; cancellation through a real Docker daemon and model server is not yet verified. A client subprocess being stopped does not prove server-side generation stopped.

## Evidence and architecture

- `RELEASE_REPORT.md`, `PROGRESS.md`: current release-hardening evidence, results, blockers and commands.
- `FINAL_VALIDATION.md`, `V04_CHANGELOG.md`: historical v0.4 evidence, not current acceptance.
- `PERFORMANCE_REPORT.md`: historical v0.4 measurements; current comparison in `RELEASE_REPORT.md`.
- `ARCHITECTURE.md`: lifecycle and trust boundaries.
- `docs/threat-model.md`, `docs/integrations.md`, `docs/datasets.md`: operational constraints.
- `reports/`: measured baseline runs and RL results, test logs and blocked attempts.

The package is a release-hardening source snapshot. `requirements-linux-py313-observed.txt` records installed versions for the dependency closure available here, including Playwright; it excludes unavailable Gymnasium and Harbor and is not a verified full platform lock. `requirements-validated.txt` is historical. No `uv.lock` was fabricated. `python scripts/wheel_smoke.py --output wheel-evidence` builds and installs a wheel in an isolated virtual environment without network access and checks the installed assets and a native episode. Run it separately from the regression suite because the admission lock serializes episodes. The native wheel smoke does not validate optional extras in a clean environment.


### Prepare an offline dependency lock for the target WSL Python environment

The release check requires actual optional dependency installation in a clean virtual environment. The Linux observed versions in this archive are not a target lock. Once on the target machine, explicitly download the lightweight Python dependencies (no model downloads), then hash the actual selected wheels. Run the following in a fresh directory named `wheelhouse` from the extracted repository. This command requires initial package-index access and uses the target Python resolver. Do not use a wheelhouse built for a different platform/Python ABI.

```bash
python - <<'LOCK'
import hashlib, subprocess, sys, tomllib, zipfile, re
from email.parser import BytesParser
from pathlib import Path
wheelhouse = Path('wheelhouse')
wheelhouse.mkdir(exist_ok=False)
project = tomllib.loads(Path('pyproject.toml').read_text())['project']
extras = ('api', 'dev', 'rl', 'monitor', 'browser')
requirements = sorted({r for name in extras for r in project['optional-dependencies'][name]})
subprocess.run([sys.executable, '-m', 'pip', 'download', '--only-binary=:all:', '--dest', str(wheelhouse), *requirements], check=True)
entries = {}
for wheel in sorted(wheelhouse.glob('*.whl')):
    with zipfile.ZipFile(wheel) as z:
        metadata = [name for name in z.namelist() if name.endswith('.dist-info/METADATA')]
        if len(metadata) != 1:
            raise RuntimeError(f'Invalid wheel metadata: {wheel.name}')
        msg = BytesParser().parsebytes(z.read(metadata[0]))
    key = re.sub(r'[-_.]+', '-', msg['Name']).lower()
    if key in entries:
        raise RuntimeError(f'Duplicate resolved distribution: {key}')
    with wheel.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    entries[key] = f"{msg['Name']}=={msg['Version']} --hash=sha256:{digest}"
if not entries:
    raise RuntimeError('No dependency wheels downloaded')
Path('target-dependencies.lock').write_text('\n'.join(entries[k] for k in sorted(entries)) + '\n')
LOCK
```

The release validator installs from that wheelhouse without an index and requires all hashes, version compatibility, imports, `pip check`, packaged assets and an installed-package native smoke. The recipe must be executed and validated on the target; it was not executed here because the target and required packages are unavailable. Harbor is installed/verified separately, not represented by this Python extras lock.

### Resource admission and recovery limits

The single-episode lock now considers system and Linux cgroup-v2 available memory, the configured Docker container caps, a conservative local-model reserve (including model size from the installed provider listing when known), and headroom. These are estimates, not measured Windows peak RAM or proof that all WSL/Windows process memory is included. A conservative budget may refuse a valid workload; choose an appropriately sized installed model/profile or adjust WSL resources, never bypass Docker security controls. The dashboard now reconnects episode streams using Last-Event-ID and the server emits an explicit terminal marker. The real autonomous browser and Docker behavior remain unverified until the target acceptance command succeeds.
