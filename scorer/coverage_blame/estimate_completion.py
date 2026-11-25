#!/usr/bin/env python3
"""Coverage-blame completion estimator + calibration against direct per-snapshot verdicts.

Usage:
  estimate_completion.py --cell <cell_dir> --dataset <task_dir> \
      --coverage <out>/coverage/per_test_coverage.json \
      --history  <out>/history/func_history.json \
      [--direct-eval <out>/direct_eval] --out <out>/cov_blame [--thetas 0.5,0.8,1.0]

Estimator (per test T, per ubiquity threshold theta, per granularity):
  C(T)      elements executed by T: functions ("func") or code lines inside
            executed coverage blocks ("line")
  u(e)      fraction of covered tests that execute e
  key(T)    C(T) ∩ {e : u(e) <= theta}; if empty -> all of C(T), flagged
  tau(T)    rule over key(T):
              last   max t_last(e)              (owner's estimator: path in final form)
              q80    0.8-quantile of t_last(e)  (tolerates a few late edits on the path)
              first  max first_seen(e)          (func only: path merely exists)
            first <= truth <= last is the bracket coverage blame can justify.

Direct truth per snapshot t (in order of preference): the runner's own
evaluation (evaluations/<id>/raw/.../programbench_eval.json, following
dedup_of), a direct re-evaluation under --direct-eval/<id>/verifier/ (for the
snapshots the runner skipped for missing compile.sh), `compile_failed` -> all
fail, a tree with no functions at all -> all fail; otherwise "unevaluated".
Per-test verdicts follow programbench_evaluator.scored_results (active tests,
last junit entry wins).

first_pass(T) = first evaluated snapshot with T passed; regressed(T) = fails
at some evaluated snapshot after first_pass.  Calibration compares tau(T)
with first_pass(T) over tests that pass at the last snapshot.

Writes <out>/curve_est.jsonl (per snapshot: direct counts vs estimated
count(tau <= t) per theta/granularity), <out>/calibration.json (stats,
worst cases, flags, per-test table) and prints markdown tables.
"""

from __future__ import annotations

import argparse
import glob
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def load_json(p: Path):
    return json.loads(Path(p).read_text())


def active_tests(metadata: dict) -> set[str]:
    out = set()
    for b, info in metadata["branches"].items():
        if info.get("ignored"):
            continue
        ig = {i["name"] for i in info.get("ignored_tests", []) if "name" in i}
        out.update(f"{b}/{n}" for n in info["tests"] if n not in ig)
    return out


def verdicts_from_eval(path: Path, active: set[str]) -> dict[str, str]:
    r = load_json(path)
    by_key: dict[str, str] = {}
    for t in r["test_results"]:
        k = f"{t['branch']}/{t['name']}"
        if k in active:
            by_key[k] = t["status"]  # last entry wins, as in scored_results
    return {k: by_key.get(k, "not_run") for k in active}


def truth_per_snapshot(cell: Path, snaps: list[dict], active: set[str], direct: Path | None,
                       n_funcs: list[int]) -> list[dict]:
    rows = []
    compact = {}
    for s in snaps:
        p = cell / "evaluations" / s["id"] / "result.json"
        compact[s["id"]] = load_json(p) if p.exists() else {}

    def official_eval_json(cid: str) -> Path | None:
        c = compact.get(cid, {})
        if c.get("dedup_of"):
            return official_eval_json(c["dedup_of"])
        hits = glob.glob(str(cell / "evaluations" / cid / "raw/checkpoint-eval/*/verifier/programbench_eval.json"))
        return Path(hits[0]) if hits else None

    for s in snaps:
        c = compact.get(s["id"], {})
        row = {"index": s["index"], "id": s["id"], "source": None, "verdicts": None,
               "error_code": c.get("error_code")}
        off = official_eval_json(s["id"])
        dj = direct / s["id"] / "verifier/programbench_eval.json" if direct else None
        if off and c.get("error_code") in (None, "compile_failed"):
            row["source"] = "official" if not c.get("dedup_of") else f"official(dedup {c['dedup_of']})"
            row["verdicts"] = verdicts_from_eval(off, active)
        elif dj and dj.exists():
            row["source"] = "direct(injected compile.sh)"
            row["verdicts"] = verdicts_from_eval(dj, active)
            ec = load_json(dj).get("error_code")
            if ec:
                row["source"] += f" [{ec}]"
        elif c.get("error_code") == "compile_failed":
            row["source"] = "compile_failed->all fail"
            row["verdicts"] = {k: "not_run" for k in active}
        elif n_funcs[s["index"]] == 0 and c.get("error_code") == "missing_compile_sh":
            row["source"] = "no code yet->all fail"
            row["verdicts"] = {k: "not_run" for k in active}
        else:
            row["source"] = "unevaluated"
        rows.append(row)
    return rows


def suffix_match(covpath: str, candidates) -> str | None:
    parts = covpath.split("/")
    best, bestk = None, 0
    for cand in candidates:
        cp = cand.split("/")
        k = 0
        while k < min(len(parts), len(cp)) and parts[-1 - k] == cp[-1 - k]:
            k += 1
        if k > bestk:
            best, bestk = cand, k
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cell", type=Path, required=True)
    ap.add_argument("--dataset", type=Path, required=True)
    ap.add_argument("--coverage", type=Path, required=True)
    ap.add_argument("--history", type=Path, required=True)
    ap.add_argument("--direct-eval", type=Path, default=None)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--thetas", default="0.5,0.8,1.0")
    args = ap.parse_args()
    thetas = [float(x) for x in args.thetas.split(",")]
    metadata = load_json(args.dataset / "tests/programbench_task.json")
    active = active_tests(metadata)
    cov = load_json(args.coverage)
    hist = load_json(args.history)
    snaps = hist["snapshots"]
    n = len(snaps)
    elapsed = []
    for s in snaps:
        elapsed.append(s["elapsed_seconds"] if s["elapsed_seconds"] is not None else (elapsed[-1] if elapsed else 0))

    # ---- truth -----------------------------------------------------------------
    truth = truth_per_snapshot(args.cell, snaps, active, args.direct_eval, hist["n_functions_per_snapshot"])
    evaluated = [r for r in truth if r["verdicts"] is not None]
    last = evaluated[-1]
    final_pass = {k for k, v in last["verdicts"].items() if v == "passed"}
    first_pass: dict[str, int] = {}
    regressed: set[str] = set()
    for r in evaluated:
        # a snapshot caught mid-edit (compile_failed) is not a per-test regression
        broken = r["error_code"] == "compile_failed"
        for k, v in r["verdicts"].items():
            if v == "passed":
                first_pass.setdefault(k, r["index"])
            elif k in first_pass and not broken:
                regressed.add(k)

    # ---- coverage elements ---------------------------------------------------------
    tests = {k: v for k, v in cov["tests"].items() if k in active}
    covrun_pass = {k for k, v in tests.items() if v.get("verdict") == "passed"}
    func_t = {k: v["t_last"] for k, v in hist["functions"].items()}
    line_t = hist["lines"]
    code_lines = hist["code_lines"]
    elements = {"func": {}, "line": {}}
    for k, v in tests.items():
        elements["func"][k] = set(v.get("funcs") or [])
        lines = set()
        for file, start, end in v.get("blocks") or []:
            hf = suffix_match(file, line_t.keys())
            if hf is None:
                continue
            for ln in range(start, end + 1):
                if ln < len(line_t[hf]) and code_lines[hf][ln] and line_t[hf][ln] is not None:
                    lines.add((hf, ln))
        elements["line"][k] = lines
    t_last = {"func": func_t, "line": {(f, ln): t for f, arr in line_t.items() for ln, t in enumerate(arr) if t is not None}}
    first_seen = {"func": {k: v["first_seen"] for k, v in hist["functions"].items()}, "line": t_last["line"]}

    def apply_rule(rule: str, gran: str, key: set) -> int:
        if rule == "first":
            return max(first_seen[gran][e] for e in key)
        vals = sorted(t_last[gran][e] for e in key)
        if rule == "last":
            return vals[-1]
        q = float(rule[1:]) / 100
        return vals[min(len(vals) - 1, int(q * (len(vals) - 1) + 0.999999))] if rule.startswith("q") else vals[-1]

    per_test: dict[str, dict] = {}
    stats: dict[str, dict] = {}
    curves: dict[str, dict[int, int]] = {}
    worst: dict[str, list] = {}
    for gran in ("func", "line"):
        covered = [k for k in tests if elements[gran][k]]
        n_cov = len(covered)
        ubiq = Counter(e for k in covered for e in elements[gran][k])
        u = {e: c / n_cov for e, c in ubiq.items()}
        rules = ["last", "q80", "first"] if gran == "func" else ["last", "q80"]
        for rule in rules:
          for theta in thetas:
            name = f"{gran}/{rule}@{theta}"
            taus = {}
            fallback = 0
            for k in tests:
                C = elements[gran][k]
                if not C:
                    per_test.setdefault(k, {})[name] = None
                    continue
                key = {e for e in C if u[e] <= theta}
                fb = not key
                if fb:
                    key = C
                    fallback += 1
                tau = apply_rule(rule, gran, key)
                taus[k] = tau
                per_test.setdefault(k, {})[name] = {"tau": tau, "fallback": fb, "n_key": len(key)}
            calib = [k for k in final_pass if k in taus and k in first_pass]
            diffs = [taus[k] - first_pass[k] for k in calib]
            dmin = [(elapsed[taus[k]] - elapsed[first_pass[k]]) / 60 for k in calib]
            stats[name] = {
                "n_calibrated": len(calib),
                "n_final_pass": len(final_pass),
                "n_final_pass_no_coverage": len([k for k in final_pass if k not in taus]),
                "exact": sum(d == 0 for d in diffs) / max(1, len(diffs)),
                "within_1": sum(abs(d) <= 1 for d in diffs) / max(1, len(diffs)),
                "late_gt0": sum(d > 0 for d in diffs) / max(1, len(diffs)),
                "early_lt0": sum(d < 0 for d in diffs) / max(1, len(diffs)),
                "mean_bias_snapshots": statistics.mean(diffs) if diffs else None,
                "median_bias_snapshots": statistics.median(diffs) if diffs else None,
                "mean_bias_minutes": statistics.mean(dmin) if dmin else None,
                "median_bias_minutes": statistics.median(dmin) if dmin else None,
                "mean_abs_minutes": statistics.mean(abs(x) for x in dmin) if dmin else None,
                "n_fallback_no_key_nodes": fallback,
                "diff_histogram": dict(sorted(Counter(diffs).items())),
                "n_elements": len(u), "n_elements_le_theta": sum(1 for e in u if u[e] <= theta),
            }
            curves[name] = {t: sum(1 for k in calib if taus[k] <= t) for t in range(n)}
            ranked = sorted(calib, key=lambda k: -abs(taus[k] - first_pass[k]))[:6]
            worst[name] = []
            for k in ranked:
                C = elements[gran][k]
                key = {e for e in C if u[e] <= theta} or C
                worst[name].append({
                    "test": k, "tau": taus[k], "first_pass": first_pass[k], "regressed": k in regressed,
                    "key_nodes": sorted(((str(e), t_last[gran][e], round(u[e], 3)) for e in key), key=lambda x: -x[1])[:8],
                    "n_key": len(key), "n_C": len(C),
                })

    bracket = {}
    for theta in thetas:
        lo, hi = f"func/first@{theta}", f"func/last@{theta}"
        ks = [k for k in final_pass if k in first_pass and per_test.get(k, {}).get(lo) and per_test[k].get(hi)]
        inside = sum(1 for k in ks if per_test[k][lo]["tau"] <= first_pass[k] <= per_test[k][hi]["tau"])
        width = [per_test[k][hi]["tau"] - per_test[k][lo]["tau"] for k in ks]
        bracket[str(theta)] = {"n": len(ks), "inside": inside / max(1, len(ks)),
                               "mean_width_snapshots": statistics.mean(width) if width else None,
                               "width_histogram": dict(sorted(Counter(width).items()))}

    # ---- curves ------------------------------------------------------------------
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "curve_est.jsonl").open("w") as fh:
        for s in snaps:
            r = truth[s["index"]]
            row = {"index": s["index"], "id": s["id"], "elapsed_seconds": elapsed[s["index"]],
                   "truth_source": r["source"],
                   "direct_passed": sum(v == "passed" for v in r["verdicts"].values()) if r["verdicts"] else None,
                   "direct_passed_finally_passing": sum(1 for k in final_pass if r["verdicts"] and r["verdicts"][k] == "passed") if r["verdicts"] else None,
                   "covrun_passed_final": len(covrun_pass) if s["index"] == n - 1 else None}
            for name, c in curves.items():
                row[f"est_{name}"] = c[s["index"]]
            fh.write(json.dumps(row) + "\n")
    summary = {
        "cell": str(args.cell), "n_active": len(active), "n_final_pass": len(final_pass),
        "n_regressed_among_final_pass": len(final_pass & regressed),
        "n_regressed_total": len(regressed),
        "covrun_vs_official_final": {
            "covrun_passed": len(covrun_pass), "official_passed": len(final_pass),
            "agree": len([k for k in active if (k in covrun_pass) == (k in final_pass)]),
            "only_covrun": sorted(covrun_pass - final_pass)[:20], "only_official": sorted(final_pass - covrun_pass)[:20],
        },
        "n_tests_with_coverage": len([k for k in tests if elements["func"][k]]),
        "first_pass_histogram": dict(sorted(Counter(first_pass[k] for k in final_pass if k in first_pass).items())),
        "truth_sources": [(r["index"], r["id"], r["source"]) for r in truth],
        "stats": stats, "worst_cases": worst, "bracket_first_seen_to_t_last": bracket,
        "function_t_last": {k: v["t_last"] for k, v in hist["functions"].items()},
        "function_ubiquity": {k: round(c / max(1, len([t for t in tests if elements['func'][t]])), 3)
                              for k, c in Counter(e for t in tests for e in elements["func"][t]).items()},
        "per_test": {k: {"first_pass": first_pass.get(k), "final_pass": k in final_pass, "regressed": k in regressed,
                         "est": per_test.get(k)} for k in sorted(active)},
    }
    (args.out / "calibration.json").write_text(json.dumps(summary, indent=1))

    # ---- report ------------------------------------------------------------------
    print(f"## {args.cell.name}: active {len(active)}, finally passing {len(final_pass)}, "
          f"regressed-then-recovered {len(final_pass & regressed)}, cov-run passed {len(covrun_pass)} "
          f"(agree with official on {summary['covrun_vs_official_final']['agree']}/{len(active)})")
    print("truth sources: " + "; ".join(f"t{i}={src}" for i, _, src in summary["truth_sources"]))
    print("first_pass histogram (finally passing): " + json.dumps(summary["first_pass_histogram"]))
    print()
    print("| estimator | n | exact | ±1 snap | late | early | mean bias (snap) | median (snap) | mean bias (min) | mean |bias| (min) | no key nodes (fallback) | no coverage |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for name, s in stats.items():
        print(f"| {name} | {s['n_calibrated']} | {s['exact']:.1%} | {s['within_1']:.1%} | {s['late_gt0']:.1%} | {s['early_lt0']:.1%} | "
              f"{s['mean_bias_snapshots']:+.2f} | {s['median_bias_snapshots']:+.1f} | {s['mean_bias_minutes']:+.1f} | {s['mean_abs_minutes']:.1f} | "
              f"{s['n_fallback_no_key_nodes']} | {s['n_final_pass_no_coverage']} |")
    print()
    print("bracket max first_seen <= first_pass <= max t_last (func): " + json.dumps(bracket))
    print()
    hdr = "| t | id | min | truth | direct passed | direct (finally-passing) | " + " | ".join(f"est {n_}" for n_ in curves) + " |"
    print(hdr)
    print("|" + "---|" * (6 + len(curves)))
    for line in (args.out / "curve_est.jsonl").read_text().splitlines():
        r = json.loads(line)
        print(f"| {r['index']} | {r['id']} | {r['elapsed_seconds']/60:.0f} | {r['truth_source']} | {r['direct_passed']} | {r['direct_passed_finally_passing']} | "
              + " | ".join(str(r[f'est_{n_}']) for n_ in curves) + " |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
