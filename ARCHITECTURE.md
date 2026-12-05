# AgentForge v1.0 RC1 - architecture

```mermaid
flowchart TD
    A[CLI / Dashboard / API] --> B[Scheduler and shared episode admission]
    C[Canonical Gym adapter] --> B
    B --> D{Trusted baseline or autonomous?}
    D -->|Trusted baseline| E[Native or Docker runtime]
    D -->|Autonomous| F[Live isolation and acceptance gate]
    F -->|Accepted| G[Docker candidate]
    F -->|Missing evidence| H[Fail closed]
    I[Local Ollama or llama.cpp] --> J[Bounded provider worker and structured action loop]
    J --> G
    E --> K[Independent evaluation]
    G --> L[Stop candidate and collect bounded snapshot]
    L --> K
    K --> M[Reward, provenance, SQLite and compressed trajectory]
    M --> N[API events, analytics and reviewed exports]
    O[Separate multi-fault simulator] --> P[CPU tabular Q-learning and held-out evaluation]
```

## Trust boundaries and lifecycle

The host orchestrator and local Docker daemon are trusted. Native mode runs only trusted built-in agents. Autonomous local agents and canonical Gym sessions require live daemon acceptance and matching runtime image identity. The candidate is configured for a non-root read-only container with one bounded workspace and restricted network; a separate holder preserves the tmpfs for extraction after the candidate is stopped. Independent verification and scoped teardown follow. This lifecycle is implemented but not daemon-verified in the current environment.

SQLite and compressed trajectories preserve actual actions and evaluator outcomes. API and dashboard consume recorded data, never invented benchmark rows. A per-POSIX-user admission lock limits overlapping episodes. Model requests use a separate bounded worker; a trusted local inference server is not itself sandboxed. Harbor is a distinct external backend with conservative four-task export and unattested result import. Native and external evidence must not be conflated.

The canonical Gym adapter executes actual task fixtures through Docker when accepted. The separate RL simulator never substitutes for that runtime. Training exports require explicit synthetic action eligibility and provenance checks; the cache, memory leak and deployment rollback demonstration tasks are not held-out evaluation material. The recorded RL reference includes a frozen serializable Q table and independent held-out seed evaluation. New application probes use fresh processes and externally observed state; Docker implementation remains unverified.
