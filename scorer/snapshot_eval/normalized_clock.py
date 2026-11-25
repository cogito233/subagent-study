#!/usr/bin/env python3
"""Link-independent "normalized clock" for Codex curve cells (docs/MEMO_NORMALIZED_CLOCK_20260922.md).

Wall-clock on a curve cell = model latency + tool time (+ nothing else on the main
thread; Codex 0.154 has no explicit wait tool). Model latency depends on the serving
path (OAuth vs relay: same ~50 tok/s decode, different per-call fixed overhead), so
two batches on different paths are not comparable on the wall axis. This script
re-times each cell on a reference latency model:

    tau = sum(tool durations) + sum over model calls (a_ref + b_ref * output_tokens)

measured on the MAIN thread only (children run in parallel and do not add). Tool
durations come from custom_tool_call -> custom_tool_call_output pairs (same call_id);
model calls from token_usage_record (one per response, output_tokens includes
reasoning). Snapshots are mapped to tau through their captured_at timestamp.

Usage:
  normalized_clock.py fit  <cell_root>                       # print a, b, R^2 for that cell's main thread
  normalized_clock.py table <cell_root:label> ... [--a 5.4 --b 19.6] [--targets 400,450,...]
  normalized_clock.py annotate <charts.json> --cell "<label>=<cell_root>" ... [--scale "<label>=0.62"] [--a 3 --b 10]
      adds norm_min (tau) to every point of the named arms in a codex4h_curves.py charts.json (in place),
      so render_v2.py draws a "归一化时间→通过数" chart; --scale gives an arm without a main rollout a
      wall*ratio estimate (flagged norm_estimated, drawn dashed).
      cell_root = directory holding checkpoints/checkpoints.jsonl, evaluations_direct/, and the
      cell's rollouts somewhere below (raw/**/sessions or checkpoints/extra/**/sessions).
Default a_ref/b_ref = fit on the OAuth speed-max cell (codex4h-20260920): 5.4 s + 19.6 s/ktok.
"""
import argparse, bisect, datetime, glob, json, statistics, sys


def P(t):
    return datetime.datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp()


def main_rollout(root):
    cands = [x for x in glob.glob(root + "/**/rollout-*.jsonl", recursive=True)
             if json.loads(open(x).readline())["payload"].get("thread_source") == "user"]
    if not cands:
        sys.exit(f"no main rollout under {root}")
    return max(cands, key=lambda x: sum(1 for _ in open(x)))


def segments(rollout):
    """per model call: (model_seconds, output_tokens, following_tool_seconds, response_ts)"""
    recs = [json.loads(l) for l in open(rollout)]
    pending, tool = {}, {}
    for r in recs:
        pl = r.get("payload") or {}
        if pl.get("type") in ("custom_tool_call", "function_call"):
            pending[pl.get("call_id")] = P(r["timestamp"])
        elif pl.get("type") in ("custom_tool_call_output", "function_call_output") and pl.get("call_id") in pending:
            t0 = pending.pop(pl["call_id"])
            tool[t0] = P(r["timestamp"]) - t0
    tu = [(P(r["timestamp"]), (r["payload"].get("usage") or {}).get("output_tokens") or 0)
          for r in recs if r["type"] == "token_usage_record"]
    outs = sorted(t0 + d for t0, d in tool.items())
    call_ts = sorted(tool)
    seg = []
    for i, (t, o) in enumerate(tu):
        k = bisect.bisect_right(outs, t)
        prev_out = outs[k - 1] if k else (tu[i - 1][0] if i else t)
        model = max(0.0, t - prev_out)
        j = bisect.bisect_left(call_ts, t)
        tdur = tool[call_ts[j]] if j < len(call_ts) else 0.0
        seg.append((model, o, tdur, t))
    return seg


def fit(seg):
    xs = [o for _, o, _, _ in seg]; ys = [m for m, _, _, _ in seg]
    n = len(xs); mx = sum(xs) / n; my = sum(ys) / n
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    a = my - b * mx
    ss = sum((y - my) ** 2 for y in ys); sr = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    return a, b, 1 - sr / ss


def snapshots(root):
    ck = {}
    for l in open(root + "/checkpoints/checkpoints.jsonl"):
        c = json.loads(l)
        if c.get("elapsed_seconds") is not None:
            ck[c["checkpoint_id"]] = (c["elapsed_seconds"] / 60, P(c["captured_at"]))
    rows = []
    for r in glob.glob(root + "/evaluations_direct/*/result.json"):
        d = json.load(open(r))
        if d.get("n_passed") is None or d["checkpoint_id"] not in ck:
            continue
        m, abs_t = ck[d["checkpoint_id"]]
        rows.append((m, abs_t, d["n_passed"]))
    return sorted(rows)


def normalized_rows(root, a, b):
    seg = segments(main_rollout(root))
    ts = [t for _, _, _, t in seg]
    cum = [0.0]
    for m, o, tdur, _ in seg:
        cum.append(cum[-1] + (a + b * o) + tdur)
    return [(m, cum[bisect.bisect_right(ts, abs_t)] / 60, n) for m, abs_t, n in snapshots(root)], seg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["fit", "table", "annotate"])
    ap.add_argument("cells", nargs="+")
    ap.add_argument("--cell", action="append", default=[], help="annotate: label=cell_root")
    ap.add_argument("--scale", action="append", default=[], help="annotate: label=ratio for arms without a rollout")
    ap.add_argument("--a", type=float, default=5.4, help="reference fixed seconds per model call")
    ap.add_argument("--b", type=float, default=19.6, help="reference seconds per 1k output tokens")
    ap.add_argument("--targets", default="400,450,500,550,600,650,700")
    args = ap.parse_args()
    if args.mode == "fit":
        for root in args.cells:
            seg = segments(main_rollout(root))
            a, b, r2 = fit(seg)
            print(f"{root}: calls={len(seg)} model={sum(m for m,_,_,_ in seg)/60:.0f} min tool={sum(t for _,_,t,_ in seg)/60:.0f} min "
                  f"fit a={a:.1f} s b={b*1000:.1f} s/ktok R2={r2:.2f} median_tok={statistics.median(o for _,o,_,_ in seg):.0f}")
        return
    b = args.b / 1000
    if args.mode == "annotate":
        path = args.cells[0]
        C = json.load(open(path))
        roots = dict(x.split("=", 1) for x in args.cell)
        scales = {k: float(v) for k, v in (x.split("=", 1) for x in args.scale)}
        for arm in C["arms"]:
            lab = arm["label"]
            if lab in roots:
                seg = segments(main_rollout(roots[lab]))
                ts = [t for _, _, _, t in seg]
                cum = [0.0]
                for m, o, tdur, _ in seg:
                    cum.append(cum[-1] + (args.a + b * o) + tdur)
                ck = {}
                for l in open(roots[lab] + "/checkpoints/checkpoints.jsonl"):
                    c = json.loads(l)
                    if c.get("elapsed_seconds") is not None:
                        ck[round(c["elapsed_seconds"] / 60)] = P(c["captured_at"])
                for pt in arm["points"]:
                    abs_t = ck.get(round(pt["min"]))
                    pt["norm_min"] = None if abs_t is None else round(cum[bisect.bisect_right(ts, abs_t)] / 60, 1)
                if arm["points"] and arm["points"][0].get("norm_min") is None:
                    arm["points"][0]["norm_min"] = 0.0
                arm["norm_estimated"] = False
            elif lab in scales:
                for pt in arm["points"]:
                    pt["norm_min"] = round(pt["min"] * scales[lab], 1)
                arm["norm_estimated"] = True
            else:
                continue
            arm["norm_stop_min"] = max((pt["norm_min"] or 0) for pt in arm["points"])
        C["clock"] = {"a_s": args.a, "b_s_per_ktok": args.b,
                      "note": f"归一化时间 τ = Σ工具实测 + Σ({args.a:g} s + {args.b:g} s/ktok × 输出 token)，main 线程；无 rollout 的臂按墙钟×比例估计（虚线）"}
        json.dump(C, open(path, "w"), ensure_ascii=False, indent=1)
        print("annotated", path, {a["label"]: a.get("norm_stop_min") for a in C["arms"] if "norm_stop_min" in a})
        return
    R = {}
    for spec in args.cells:
        root, _, label = spec.partition(":")
        rows, seg = normalized_rows(root, args.a, b)
        R[label or root] = rows
    tg = [int(x) for x in args.targets.split(",")]
    print(f"{'到达':>5s} | " + " | ".join(f"{k:^20s}" for k in R))
    print(f"{'':>5s} | " + " | ".join(f"{'墙钟min':>9s} {'归一min':>9s} " for _ in R))
    for t in tg:
        out = []
        for k, rows in R.items():
            h = [r for r in rows if r[2] >= t]
            out.append(f"{h[0][0]:9.0f} {h[0][1]:9.0f} " if h else f"{'—':>9s} {'':9s} ")
        print(f"{t:5d} | " + " | ".join(out))
    print("终态 (墙钟 min, 归一 min, 分):", {k: (round(r[-1][0]), round(r[-1][1]), r[-1][2]) for k, r in R.items()})


if __name__ == "__main__":
    main()
