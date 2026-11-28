# When Are Parallel Subagents Effective for Coding? An Empirical Study on Repository Construction

[![arXiv](https://img.shields.io/badge/arXiv-2611.33893-b31b1b.svg)](https://arxiv.org/abs/2611.33893)
[![HTML Paper](https://img.shields.io/badge/HTML-arXiv%20v1-blue.svg)](https://arxiv.org/html/2611.33893v1)
[![Hugging Face Dataset](https://img.shields.io/badge/🤗%20Dataset-subagent--study--data-FFD21E.svg)](https://huggingface.co/datasets/cogito233/subagent-study-data)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Zhiheng Lyu, Chengyu Yin, Lingming Zhang**  
University of Illinois Urbana-Champaign

---

## Overview

Modern coding agent products such as **Codex** and **Claude Code** allow a main agent to spawn parallel subagents with a single instruction, multiplying run cost by 2.6–3.8×. This repository accompanies our empirical study comparing single-agent and parallel-subagent setups on whole-repository construction tasks from **NL2Repo** and **ProgramBench**, across **GPT-5.6 Sol**, **GPT-6 Sol**, **GPT-6.1 Sol**, and **Claude Code (Opus 5.5)**.

![Overview of Mechanisms](assets/fig1_overview.png)

### Key Findings

1. **Small gain at several times the cost on random tasks (RQ1):** On randomly drawn tasks, parallel subagents raise the share of hidden tests passed by only **+1.2 to +4.7 percentage points** at **2.6–3.8×** the list-price cost of a single agent. At equal cost, a single agent matches or beats them; delegating to a weaker model scores below a single agent.
2. **Self-checking explains much of the hard-task gain (RQ2):** On hard ProgramBench tasks, single agents often stop after shallow checks pass. With GPT-5.6 Sol, adding **one sentence** telling the single agent to probe the reference program recovers most of the multi-agent gain (**+6.7 pp** vs. **+8.8 pp**) at a fraction of the cost. From GPT-5.6 Sol to GPT-6.1 Sol, single agents check their own work more and the multi-agent gain shrinks from **+8.8 → +6.0 → +2.8 pp**.
3. **Fresh context gives a faster start in long runs (RQ3):** In extended runs, periodically clearing a single agent's conversation while keeping its code (*chain of fresh sessions*) makes faster early progress than resuming the conversation in every comparison, and matches a restarted multi-agent session at equal cost.
4. **Modularity cuts both ways (RQ3):** Multi-agent runs produce more modular code (e.g., on `delta`, 22 files vs. a single 7,728-line file for GPT-5.6 Sol Single), closer to upstream repositories. However, coupling breaks cost multi-agent runs more tests, and unowned cross-module interfaces (e.g., `lua`) can cause multi-agent runs to trail a single agent.

![Equal-time vs Equal-cost Curves](assets/fig2_time_vs_cost.png)

---

## Repository Structure

This repository contains **code, prompts, configurations, scoring tooling, and analysis/figure scripts only** (no raw trajectory or large data blobs).

```text
subagent-study/
├── assets/                          # Main paper figures (PNG) for README
├── prompts/
│   ├── codex/                       # Codex single, multi, and intervention prompts
│   ├── claude_code/                 # Claude Code replication prompts
│   ├── directed/                    # Directed fresh-session prompts
│   └── supervisor_inputs/           # Extended-run continuation & supervision prompts
├── configs/
│   ├── codex/                       # Codex runtime configuration files
│   └── model_pricing.json           # List-price token table used for cost accounting
├── scorer/
│   ├── replay_curves/               # Snapshot replay, rollout parser, and isolated NL2Repo rescorer
│   ├── snapshot_eval/               # Direct snapshot evaluation and test timeline tooling
│   └── coverage_blame/              # Per-test coverage and authorship attribution tools
├── analysis/
│   ├── rq1_parallelism/             # RQ1 equal-time / equal-cost / difficulty analyses
│   ├── rq2_self_checking/           # RQ2 early-stopping, differential-test, and probe analyses
│   ├── rq3_fresh_context/           # RQ3 fresh vs. resumed session & compaction analyses
│   ├── rq3_modularity_and_breaks/   # RQ3 code structure, coupling breaks, and case studies
│   └── replication_claude_code/     # Claude Code (Opus 5.5) replication analysis scripts
├── figures/                         # Plotting scripts for the paper figures
├── requirements.txt
├── CITATION.bib
└── LICENSE
```

---

## Dataset & Trajectory Archives

Raw agent rollouts, per-snapshot score tables, per-test pass/fail results, and derived trajectory datasets are hosted on Hugging Face Datasets: **[`cogito233/subagent-study-data`](https://huggingface.co/datasets/cogito233/subagent-study-data)** (see [`docs/DATASET_MAPPING.md`](docs/DATASET_MAPPING.md) for the arm/run naming map):

| Archive | Contents |
| :--- | :--- |
| `tier1-reproduce.tar.zst` | Per-snapshot scores, per-test pass/fail results, and cost inputs |
| `tier2-derived-trajectories.tar.zst` | Derived event tables, differential-test traces, subagent timelines, and structure extractions |
| `tier3-raw.tar.zst` | Sanitized raw agent rollouts and workspace git histories |
| `subagent_study_v56_supplement.tar.zst` | Sanitized rollouts and scores for the cross-generation (GPT-6 / 6.1 Sol), fresh-context, and Opus 5.5 replication runs |

> **Sanitization:** All released archives have been stripped of API keys, auth tokens, account identifiers, internal hostnames, private local paths, and opaque `encrypted_content` reasoning blobs.

---

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## Citation

```bibtex
@misc{lyu2026subagents,
  title={When Are Parallel Subagents Effective for Coding? An Empirical Study on Repository Construction},
  author={Zhiheng Lyu and Chengyu Yin and Lingming Zhang},
  year={2026},
  eprint={2611.33893},
  archivePrefix={arXiv},
  primaryClass={cs.MA},
  url={https://arxiv.org/abs/2611.33893}
}
```
