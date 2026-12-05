# Integrations

See the current README for setup and executable commands. Native Python/SQLite and API test workflows were run. Docker, Harbor, actual local LLM recovery, Gymnasium compatibility and real browser navigation are outstanding.

- Docker: explicit local base image, bounded tmpfs volume, inspected image/configuration and live process-local acceptance. Unsupported volume/daemon settings fail closed. Cleanup is scoped to inspected episode ownership labels. No automatic privilege installation or base pull.
- Local models: Ollama localhost 11434 and llama.cpp localhost 8080, installed model selected by name. Bounded worker prevents indefinite client blocking; real server behavior is not yet verified. Profiles are eco/balanced/advanced. No automatic model download.
- Gymnasium: `agentforge.canonical_gym.CanonicalIncidentEnv` wraps actual Docker task sessions; `agentforge.rl` retains the simplified discrete simulator adapter. Both require actual Gymnasium checker execution. The standalone `advanced_rl` simulator is tested without Gymnasium.
- Harbor: four database-only tasks use the experimental 1.3 separate-verifier export; actual installed-version compatibility is not established. `parse_trial` requires one binary trial without infrastructure exception; `import_trial` validates export digest and deduplicates in SQLite, marking records unattested. Integration validation invokes real Harbor Oracle/Nop and checks parity when installed. Application tasks are not exported.
- Browser: Playwright Chromium launched; policy blocked the local URL. Run `python scripts/browser_smoke.py --output browser-results.json` in your own environment after installing Chromium. API tests are not browser E2E tests.

The consolidated acceptance command preserves artifacts and shares the live security gate inside one worker. A new process always requires fresh live evidence. Raw reports can be inspected after interruption, but no disk report is reused as security authorization.

The current release command also requires the autonomous browser workflow (including an active cancellation) and an offline clean installation from a hash-pinned target-platform wheelhouse. The browser runner retains its failure report and screenshots when capture is allowed. The autonomous browser server runs within the coordinated acceptance process to reuse only live process-local security evidence. See the README for preparation and validation commands.
