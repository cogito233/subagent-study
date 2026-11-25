"""11-04: NL2Repo RQ1 30 tasks — does the subagent gain grow with difficulty, as on ProgramBench?

Labels: NL2RepoBench's own test_files/task_difficulty.csv at the pinned revision 781a1da
(the file our task draw read; see protocols/queues/native-subagent-single-writer-selection-v0.{1,2}.json).
Per-task scores: ../supp30_20261103/nl2repo30/out_pertask_gc3_20261104.csv
  (Single_final = mean of 3 runs; Same_xhigh_final = Multi (Same Subagent); Weaker_final).
Paired bootstrap of the group mean over tasks: 4000 resamples, random.Random(1104), fresh per cell.
No model runs; read-only.
"""
import csv, random, statistics as st
from pathlib import Path

HERE = Path(__file__).resolve().parent
PER = HERE.parent / "supp30_20261103/nl2repo30/out_pertask_gc3_20261104.csv"
LAB = HERE / "task_difficulty_upstream_781a1da.csv"  # raw.githubusercontent.com/multimodal-art-projection/NL2RepoBench/781a1da.../test_files/task_difficulty.csv

lab = {r["task-name"].lower(): r["Level"].lower() for r in csv.DictReader(open(LAB))}
rows = list(csv.DictReader(open(PER)))
for r in rows:
    r["lvl"] = lab[r["task"].lower()]

def boot(d, n=4000, seed=1104):
    rng = random.Random(seed)
    bs = sorted(st.mean([rng.choice(d) for _ in d]) for _ in range(n))
    return bs[int(0.025 * n)], bs[int(0.975 * n) - 1]

def boot_gap(a, b, n=4000, seed=1104):
    """bootstrap CI of mean(a) - mean(b), resampling each group independently"""
    rng = random.Random(seed)
    bs = sorted(st.mean([rng.choice(a) for _ in a]) - st.mean([rng.choice(b) for _ in b]) for _ in range(n))
    return bs[int(0.025 * n)], bs[int(0.975 * n) - 1]

GROUPS = [("easy", {"easy"}), ("medium", {"medium"}), ("hard", {"hard"}),
          ("easy+medium", {"easy", "medium"}), ("all", {"easy", "medium", "hard"})]
CMP = [("Multi (Same) − Single", "Same_xhigh_final"), ("Weaker − Single", "Weaker_final")]

out = ["# NL2Repo: subagent gain by difficulty (2026-11-04)", "",
       "Labels: NL2RepoBench `test_files/task_difficulty.csv` at revision 781a1da (benchmark's own label; same file our draw used).",
       f"Per-task data: `{PER.relative_to(HERE.parent.parent.parent)}`. Single = mean of 3 runs. Paired bootstrap 95% CI of the mean, 4000 resamples, seed 1104.", ""]
out.append("## Task labels")
for g in ("easy", "medium", "hard"):
    ts = sorted(r["task"] for r in rows if r["lvl"] == g)
    out.append(f"- {g} ({len(ts)}): " + ", ".join(ts))
out.append("")
for name, col in CMP:
    out += [f"## {name}", "", "| group | n | mean | median | 95% CI (mean) | #>+5 | #<−5 | #Single<75 |", "|---|---|---|---|---|---|---|---|"]
    for gname, gs in GROUPS:
        sub = [r for r in rows if r["lvl"] in gs]
        d = [float(r[col]) - float(r["Single_final"]) for r in sub]
        lo, hi = boot(d)
        out.append(f"| {gname} | {len(d)} | {st.mean(d):+.1f} | {st.median(d):+.1f} | [{lo:+.1f}, {hi:+.1f}] | "
                   f"{sum(x > 5 for x in d)} | {sum(x < -5 for x in d)} | {sum(float(r['Single_final']) < 75 for r in sub)} |")
    h = [float(r[col]) - float(r["Single_final"]) for r in rows if r["lvl"] == "hard"]
    em = [float(r[col]) - float(r["Single_final"]) for r in rows if r["lvl"] != "hard"]
    lo, hi = boot_gap(h, em)
    out += ["", f"hard − easy+medium gap in mean: {st.mean(h) - st.mean(em):+.1f} [{lo:+.1f}, {hi:+.1f}] (unpaired bootstrap)", ""]

out += ["## Per task", "", "| task | level | Single | Multi (Same) | Δ Same | Weaker | Δ Weaker |", "|---|---|---|---|---|---|---|"]
order = {"easy": 0, "medium": 1, "hard": 2}
for r in sorted(rows, key=lambda r: (order[r["lvl"]], float(r["Same_xhigh_final"]) - float(r["Single_final"]))):
    s, m, w = float(r["Single_final"]), float(r["Same_xhigh_final"]), float(r["Weaker_final"])
    out.append(f"| {r['task']} | {r['lvl']} | {s:.1f} | {m:.1f} | {m - s:+.1f} | {w:.1f} | {w - s:+.1f} |")
(HERE / "out.md").write_text("\n".join(out) + "\n")
print("\n".join(out))
