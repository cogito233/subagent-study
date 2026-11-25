"""A(iii): automatic compactions in the continued sessions after the seed (compact.jsonl from compact_remote.py: 'compacted'
records of the latest captured rollout; continued_steps.jsonl from ep_remote.py: resume epochs and t0)."""
import json, datetime as dt
from pathlib import Path
H = Path(__file__).resolve().parent
S = {(d["cell"], d["inst"]): d for d in map(json.loads, open(H / "continued_steps.jsonl"))}
ep = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
out = {}
for d in map(json.loads, open(H / "compact.jsonl")):
    s = S[(d["cell"], d["inst"])]
    if "s1-" in d["cell"] or "s1g61" in d["cell"]:
        start = [r[1] for r in s["resumes"] if r[0] == 2][0]   # first resumed step = 0 h of the figure
    else:
        start = s["t0"] + {"dandavison": 29403, "paradigmxyz": 29405, "parcel-bundler": 29405}[d["inst"].split("__")[0]]
    ts = sorted(ep(c[1]) for r in d["rollouts"] for c in r["compactions"])
    after = [(t - start) / 3600 for t in ts if start <= t <= start + 12.5 * 3600]
    before = [t for t in ts if t < start]
    key = d["cell"].split("/")[-1] + "|" + d["inst"].split("__")[1].split(".")[0]
    out[key] = dict(compactions_before_seed=len(before), within_12h=len(after), first_h=after[0] if after else None, in_first_1h=sum(1 for a in after if a <= 1))
    print(f"{key:45s} before seed {len(before):2d}  in 12 h {len(after):2d}  first at {after[0] if after else float('nan'):.2f} h  in first 1 h {out[key]['in_first_1h']}")
json.dump(out, open(H / "compaction_out.json", "w"), indent=1)
