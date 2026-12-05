# Training data v2

AgentForge writes evaluation metadata or checksummed JSONL structured-action research datasets. Current eligibility is intentionally narrow: known synthetic diagnostic actions from completed recorded episodes, and successful `scripted-recovery` actions for `cache-consistency-recovery`, `memory-leak-recovery` and `deployment-rollback-recovery`. Oracle reference actions and arbitrary unreviewed model outputs are excluded. These three tasks are explicitly in train and must not be treated as held-out model evaluation. Other eligible negative diagnostic data uses deterministic task-family split assignment.

Each eligible transition contains observation, recorded action, resulting observation, terminal reward where appropriate, termination flag, task/seed/backend/version/digest and trajectory provenance. SFT rows are successful demonstration transitions; preference records compare positive and negative recorded trajectories on identical task/version/seed/backend. These are custom research schemas, not pretokenized trainer-specific data. Export checks trajectory checksum, current task digest, exact reviewed action and observation shape, deduplicates and writes a SHA-256 manifest with exclusions. Unrecognized data is rejected instead of inventing missing actions.

Historical v0.4 validated proof: one genuine successful scripted cache recovery and one failed diagnostic on seed 72 yielded 3 offline RL transitions, 2 SFT rows and 1 preference pair. This is not a large corpus or LLM-generated dataset. General PII redaction, broader model trajectory eligibility and large-scale trainer integrations remain pending. See README commands to reproduce.

RC1 adds reviewed memory and deployment repairs. See RELEASE_REPORT.md for current measured export counts.

The release-hardening build adds `failure-analysis` (only failed eligible transitions) and `scripts/collect_training.py` to collect the three explicitly designated families across seeds 17, 42 and 79. These remain reviewed synthetic demonstrations, not model-generated or held-out benchmark data.
