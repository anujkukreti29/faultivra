# Authoring reproducible incidents

1. Add a unique `agentforge/task_assets/<task-id>/task.toml` with the ID, version, category, instruction and a realistic efficiency budget. Supply only the visible broken application files.
2. Add seeded fixtures, initialization and a trusted recovery command in the appropriate incident module. Keep the oracle and hidden expected outputs outside the candidate workspace. Use synthetic data only.
3. Add behavioral checks to the verifier. Verify dynamic requests with independently computed expected values, original data integrity, repeatability across fresh processes and appropriate task-specific properties. Avoid checking only exact source strings or a candidate-written success flag.
4. Test the healthy state, broken/no-op state, oracle and an incorrect solution across varied seeds. Use `python -m agentforge tasks validate <task-id> --backend native` for trusted baselines. Add mutation and alternate-solution checks to `tests/`.
5. Use the isolated Docker probe path for untrusted agents. Run actual daemon acceptance, resource checks and cleanup before enabling autonomous execution. Do not infer Docker results from native tests.
6. Declare training eligibility only for reviewed public synthetic tasks. Keep held-out task solutions and unreviewed model logs out of exports. Increment the version when the task or evaluation semantics change.

Current additional families use a synthetic offline wheel, a long-running process with an externally measured RSS growth limit, a release flag, two IPC processes and a receipt pipeline. These are bounded research incidents, not replicas of distributed production infrastructure. The manifest digest also includes shared verification modules.
