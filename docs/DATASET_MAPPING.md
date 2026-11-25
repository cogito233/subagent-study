# Dataset & Archive Naming Map

This table maps the directory/arm identifiers used inside the trajectory archives to the setup names reported in the paper.

| Archive Arm / Prefix | Paper Setup Name | Section |
| :--- | :--- | :--- |
| `solo` | Single | RQ1 / RQ2 / §6 |
| `subagent-optional` (same model) | Multi (Same Subagent) | RQ1 / RQ2 / §6 |
| `subagent-optional` (weaker model, e.g. Luna / Haiku) | Multi (Weaker Subagent) | RQ1 / §6 |
| `*-probe-*` | Single-Probe | RQ2 / §6 |
| `*-ext-*` / `codex20h-nudged-*` | Single-Extended | RQ3 |
| `speedmax` / `lh4-*` | Multi-Extended | RQ3 |
| `branch-solo` / `e1-*` / `s2-*` / `s3-*` | Chain of Fresh Sessions | RQ3 |
| `branch-same` / `s1-*` | Resumed Session | RQ3 |
| `branch-multi` / `branch-v1-*` | Restarted Multi-Extended | RQ3 |

## Archive Overview

- **Baseline archives (`tier1-reproduce.tar.zst`, `tier2-derived-trajectories.tar.zst`, `tier3-raw.tar.zst`)**: Initial GPT-5.6 Sol runs on NL2Repo and ProgramBench, per-snapshot scores, derived trajectory tables, and sanitized raw rollouts + workspace git histories.
- **Cross-generation & replication supplement (`subagent_study_v56_supplement.tar.zst`)**: Single merged archive containing `rollouts/`, `scores/`, `MANIFEST.tsv`, and `README.md` for the GPT-6 Sol, GPT-6.1 Sol, fresh-session chains, and Claude Code (Opus 5.5) runs.
