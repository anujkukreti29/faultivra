# Release status - final integration handoff

Source version remains `1.0.0rc2`; no stable release or RC3 declared. All 15 incident families preserved. New worker crash recovery, conservative model/cgroup-aware resource admission, pre-cancellation, reconnectable SSE, complete release evidence requirements and offline clean full-install validation implemented.

Fresh native baselines: 45/45 Oracle and 0/45 No-op successes across three seeds. Full regression: 155 passed, 1 failed, 18 skipped. The one fail-closed error-ordering regression was fixed; 15 targeted post-correction tests passed. The corrected wheel installed in a clean venv and passed native recovery. No second full regression run on corrected source. Real Docker, model, Harbor, Gymnasium and browser acceptance remain blocked. See RELEASE_REPORT.md and reports/final-handoff/ for raw evidence, exact commands, limits and remaining gaps.

Next: perform actual target-machine integration using the README preparation recipe and one consolidated release validation. Do not add another native-only feature cycle or bypass the gate.
