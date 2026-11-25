# supervisor-inputs prompts

Templates for protocol `protocols/supervisor-input-channel-v0.1.md`. The round script (`scripts/supervisor_inputs_round.py`, see `docs/HANDOFF_EXPERIMENT_SUPERVISOR_INPUTS_20261016.md`) fills the placeholders.

| File | Used by | Placeholders |
|---|---|---|
| `input-writer-v0.1.txt` | input writer (gpt-5.6-luna) | `{M}` count, `{EARLIER_INPUTS}` JSON lines from earlier rounds, `{DOCS}` fixed README/doc excerpt |
| `nudge-e1.txt` | arm E1 | `{H}` `{M}` budget, `{N}` valid inputs, `{K}` disagreements |
| `nudge-e1-nobuild.txt` | arms E1–E3 when `./compile.sh` fails | `{H}` `{M}` |
| `nudge-e2.txt` | arm E2 | as E1 plus `{INPUTS}` |
| `nudge-e3.txt` | arm E3 | as E2; `{INPUTS}` also carries the worker program's output |

`{INPUTS}` block format, one entry per disagreeing input (max 5, total ≤ 4 KB; stdin and outputs truncated to 600 bytes each with `…[truncated]`):

```
--- input 1
args: ["--flag", "value"]
stdin: "line1\nline2\n"
reference exit: 0
reference stdout: "..."
your exit: 1            (E3 only)
your stdout: "..."      (E3 only)
```

E0 uses `artifact_fse27/prompts/codex_curve_lane/curve-nudge-4h-plain.txt` unchanged.
