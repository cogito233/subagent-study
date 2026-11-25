#!/usr/bin/env python3
"""What separates a fast-climbing speed-max cell from a slow one.

Every delta speed-max cell gets the same contract and the same 20-thread ceiling, yet
terminal scores run 583 -> 811. This joins, per cell, the score curve (evaluations_direct
on the normalized clock tau, so cells on different serving paths are comparable) with the
delegation shape read out of threads.json, and prints one row per cell plus the rank
correlation of every variable against climb rate.

  climb_metrics.py <label=cell_root> ... [--a 3 --b 10] [--json out.json]

Climb rate = passed per tau-minute over the cell's first 40 tau-minutes (the window every
cell reaches), measured from the first scored snapshot.
"""
import argparse, bisect, json, os, statistics, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from normalized_clock import P, main_rollout, segments  # noqa: E402


def tau_map(root, a, b):
    """absolute epoch -> tau minutes on the main thread's normalized clock."""
    seg = segments(main_rollout(root))
    ts = [t for _, _, _, t in seg]
    cum = [0.0]
    for _m, o, tdur, _t in seg:
        cum.append(cum[-1] + (a + b * o) + tdur)
    return lambda abs_t: cum[bisect.bisect_right(ts, abs_t)] / 60, cum[-1] / 60


def tau_curve(root, a, b):
    """[(tau_min, wall_min, passed)] for one cell."""
    tau, _end = tau_map(root, a, b)
    ck = {}
    for line in open(os.path.join(root, "checkpoints/checkpoints.jsonl")):
        c = json.loads(line)
        if c.get("elapsed_seconds") is not None:
            ck[c["checkpoint_id"]] = (c["elapsed_seconds"] / 60, P(c["captured_at"]))
    rows = []
    for rp in sorted(os.listdir(os.path.join(root, "evaluations_direct"))):
        f = os.path.join(root, "evaluations_direct", rp, "result.json")
        if not os.path.exists(f):
            continue
        r = json.load(open(f))
        if r.get("n_passed") is None or r["checkpoint_id"] not in ck:
            continue
        wall, abs_t = ck[r["checkpoint_id"]]
        rows.append((tau(abs_t), wall, r["n_passed"]))
    rows.sort()
    return rows


def at_tau(rows, x):
    """score at tau <= x (carry forward); None before the first snapshot."""
    hit = [p for t, _w, p in rows if t <= x]
    return max(hit) if hit else None


def first_at(rows, score):
    for t, w, p in rows:
        if p >= score:
            return t, w
    return None, None


def shape(root, tau=None):
    t = json.load(open(os.path.join(root, "threads.json")))
    th = t["threads"]
    main = next(x for x in th if x["role"] == "main")
    kids = [x for x in th if x["role"] != "main"]
    t0 = P(main["first"])
    starts = sorted((P(k["first"]) - t0) / 60 for k in kids)
    lives = sorted(k["minutes"] for k in kids)
    wrote = [k for k in kids if k["files_written"]]
    main_files = set(main["files_written"])
    kid_files = set(f for k in kids for f in k["files_written"])
    lanes = []
    if tau is not None:
        for k in [main] + sorted(kids, key=lambda k: P(k["first"])):
            lanes.append({
                "role": k["role"],
                "name": (k.get("agent_path") or "main").split("/")[-1],
                "tau_start": round(tau(P(k["first"])), 2),
                "tau_end": round(tau(P(k["last"])), 2),
                "wall_start": round((P(k["first"]) - t0) / 60, 1),
                "minutes": k["minutes"],
                "wrote": len(k["files_written"]),
                "tool_calls": k["tool_calls"],
                "out_tok": k["tokens"]["output_tokens"],
            })
    return {
        "lanes": lanes,
        "children": len(kids),
        "spawn_calls": main["spawn_calls"],
        "first_spawn_min": round(starts[0], 1) if starts else None,
        # how spread out the delegation is: minutes between the first and the last child's start
        "fanout_span_min": round(starts[-1] - starts[0], 1) if len(starts) > 1 else 0.0,
        "late_children": sum(1 for s in starts if s > 60),
        "median_child_min": round(statistics.median(lives), 1) if lives else 0.0,
        "child_min_total": round(sum(lives)),
        "children_writing": len(wrote),
        "write_share": round(len(wrote) / len(kids), 2) if kids else 0.0,
        "main_tool_calls": main["tool_calls"],
        "main_out_tok": main["tokens"]["output_tokens"],
        "child_out_tok": sum(k["tokens"]["output_tokens"] for k in kids),
        "main_files": len(main_files),
        "child_files": len(kid_files),
        "shared_files": len(main_files & kid_files),
        "main_minutes": round(main["minutes"]),
    }


def spearman(xs, ys):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        for pos, i in enumerate(order):
            r[i] = pos + 1
        return r
    rx, ry = rank(xs), rank(ys)
    n = len(xs)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return num / den if den else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cells", nargs="+", help="label=cell_root")
    ap.add_argument("--a", type=float, default=3.0)
    ap.add_argument("--b", type=float, default=10.0)
    ap.add_argument("--window", type=float, default=40.0, help="tau-min window for the climb rate")
    ap.add_argument("--json")
    args = ap.parse_args()
    b = args.b / 1000
    out = []
    for spec in args.cells:
        label, _, root = spec.partition("=")
        rows = tau_curve(root, args.a, b)
        if not rows:
            print(f"{label}: no scored snapshots", file=sys.stderr)
            continue
        s = shape(root, tau_map(root, args.a, b)[0])
        w = args.window
        early, late = at_tau(rows, 10) or 0, at_tau(rows, w) or 0
        t600, w600 = first_at(rows, 600)
        t700, w700 = first_at(rows, 700)
        rec = dict(label=label, root=root, terminal=rows[-1][2], peak=max(p for _t, _w, p in rows),
                   tau_stop=round(rows[-1][0], 1), wall_stop=round(rows[-1][1]),
                   tau10=early, tau40=late, climb=round((late - early) / (w - 10), 2),
                   tau_to_600=round(t600, 1) if t600 else None, wall_to_600=round(w600) if w600 else None,
                   tau_to_700=round(t700, 1) if t700 else None, wall_to_700=round(w700) if w700 else None,
                   **s)
        # the renderer draws the tau curve, so ship it with the metrics
        rec["curve"] = [[round(t, 2), round(w, 1), p] for t, w, p in rows]
        out.append(rec)
    for r in out:
        r["lanes"] = r.pop("lanes", [])
    out.sort(key=lambda r: -r["climb"])
    cols = ["label", "terminal", "peak", "tau40", "climb", "tau_to_600", "tau_to_700", "children",
            "spawn_calls", "first_spawn_min", "fanout_span_min", "late_children", "median_child_min",
            "children_writing", "write_share", "main_tool_calls", "main_out_tok", "child_out_tok",
            "main_files", "child_files", "shared_files", "tau_stop", "wall_stop"]
    print("\t".join(cols))
    for r in out:
        print("\t".join("" if r.get(c) is None else str(r[c]) for c in cols))
    print("\n# Spearman ρ vs climb rate (n=%d)" % len(out))
    ys = [r["climb"] for r in out]
    for c in cols:
        if c in ("label", "climb") or any(r.get(c) is None for r in out):
            continue
        try:
            xs = [float(r[c]) for r in out]
        except (TypeError, ValueError):
            continue
        print(f"  {c:<20} {spearman(xs, ys):+.2f}")
    if args.json:
        json.dump(out, open(args.json, "w"), ensure_ascii=False, indent=1)
        print("wrote", args.json)


if __name__ == "__main__":
    main()
