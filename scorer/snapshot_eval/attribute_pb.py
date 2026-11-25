#!/usr/bin/env python3
"""ProgramBench per-test attribution + differential tests (D20L vs S0), same definitions as
scripts/traj/attribute_tests.py but reading the cov_blame per_test_coverage.json format.

Usage:
  attribute_pb.py attr  <events_full.jsonl> <replay.json> <per_test_coverage.json> <official programbench_eval.json> <out attribution.json>
  attribute_pb.py diff  <multi attribution.json> <solo attribution.json> <multi events> <solo events> <out diff_tests.json>

Test key = "<branch>/<junit name>" (names repeat across branches).  Necessary steps N(T) =
{ blame[path][line] : (path,line) executed by T } where executed lines come from Go cover
blocks (every line of a block) or the Python tracer (exact lines).  The official verdict
(programbench_eval.json) is kept next to the coverage-run verdict; they must agree, or the
test is flagged.
"""
import json
import sys
from collections import defaultdict


def load_official(path):
    d = json.load(open(path))
    out = {}
    for t in d.get("test_results", []):
        out[f"{t['branch']}/{t['name']}"] = t["status"]
    return out, d


def attr(ev_path, replay_path, cov_path, official_path, out):
    events = {e["seq"]: e for e in (json.loads(l) for l in open(ev_path) if l.strip())}
    rp = json.load(open(replay_path))
    blame, fallback = rp["blame"], rp.get("file_level_fallback", {})
    cov = json.load(open(cov_path))
    official, od = load_official(official_path)
    tests = {}
    norm = {"passed": "passed", "failure": "failed", "failed": "failed", "error": "error", "not_run": "error",
            "missing_from_junit": "error", None: "unknown"}
    for key, rec in cov["tests"].items():
        off = official.get(key)
        t = {"verdict": norm.get(off or rec.get("verdict"), "unknown"), "cov_verdict": rec.get("verdict"),
             "official": off, "message": "" if norm.get(off) == norm.get(rec.get("verdict")) else f"官方判定 {off}，覆盖运行判定 {rec.get('verdict')}",
             "branch": rec.get("branch"),
             "name": rec.get("name"), "files": {}, "n_lines": 0, "events": defaultdict(int),
             "by_actor": defaultdict(int), "child_lines": 0, "child_events": set(), "unblamed_lines": 0,
             "funcs": rec.get("funcs", [])}
        lines = set()
        for file, start, end in rec.get("blocks", []):
            # coverage paths are module-relative (e.g. 'curlie/main.go'); map to workspace path by suffix
            path = file
            if path not in blame:
                for cand in blame:
                    if path.endswith("/" + cand) or cand.endswith("/" + path) or path.split("/")[-1] == cand.split("/")[-1]:
                        path = cand
                        break
            for ln in range(int(start), int(end) + 1):
                lines.add((path, ln))
        for path, ln in sorted(lines):
            t["files"][path] = t["files"].get(path, 0) + 1
            t["n_lines"] += 1
            bl = blame.get(path)
            seq = None
            if bl and 0 <= ln - 1 < len(bl):
                seq = bl[ln - 1]
            elif path in fallback:
                seq = fallback[path]
            if seq is None:
                t["unblamed_lines"] += 1
                continue
            t["events"][seq] += 1
            actor = events.get(seq, {}).get("actor", "?")
            t["by_actor"][actor] += 1
            if actor.startswith("child"):
                t["child_lines"] += 1
                t["child_events"].add(seq)
        t["events"] = dict(sorted(t["events"].items()))
        t["by_actor"] = dict(t["by_actor"])
        t["child_events"] = sorted(t["child_events"])
        tests[key] = t
    # official tests absent from the coverage run
    for key, st in official.items():
        if key not in tests:
            tests[key] = {"verdict": norm.get(st, "unknown"), "cov_verdict": "missing_from_cov_run", "official": st,
                          "message": "覆盖运行中缺失该测试", "branch": key.split("/")[0],
                          "name": key.split("/", 1)[1], "files": {}, "n_lines": 0, "events": {}, "by_actor": {},
                          "child_lines": 0, "child_events": [], "unblamed_lines": 0, "funcs": []}
    e2t = defaultdict(set)
    for key, t in tests.items():
        for seq in t["events"]:
            e2t[seq].add(key)
    agree = sum(1 for t in tests.values() if t["official"] and norm.get(t["official"]) == norm.get(t.get("cov_verdict")))
    summary = {
        "n_tests": len(tests),
        "verdicts": {v: sum(1 for t in tests.values() if t["verdict"] == v) for v in ("passed", "failed", "error", "skipped", "unknown")},
        "official_verdicts": {v: sum(1 for t in tests.values() if t["official"] == v) for v in ("passed", "failure", "error", "not_run")},
        "cov_verdicts": {v: sum(1 for t in tests.values() if t.get("cov_verdict") == v) for v in ("passed", "failure", "error", "missing_from_cov_run", "missing_from_junit")},
        "verdict_agreement": f"{agree}/{sum(1 for t in tests.values() if t['official'])}",
        "tests_with_coverage": sum(1 for t in tests.values() if t["n_lines"]),
        "tests_with_child_lines": sorted(k for k, t in tests.items() if t["child_lines"]),
        "child_line_share": (sum(t["child_lines"] for t in tests.values()) / max(1, sum(t["n_lines"] for t in tests.values()))),
        "official_error_code": od.get("error_code"),
    }
    res = {"tests": tests, "events_to_tests": {str(k): sorted(v) for k, v in e2t.items()}, "summary": summary}
    json.dump(res, open(out, "w"), ensure_ascii=False)
    print(json.dumps(summary, ensure_ascii=False), file=sys.stderr)


def classify(t, events):
    """三类归因: 子线程写错 / main 改坏(子线程写后被 main 覆盖) / main 自写"""
    if not t["n_lines"]:
        return "无覆盖"
    if t["child_lines"]:
        return "含子线程行"
    # any child event ever wrote a file this test covers?  (overwritten by main afterwards)
    files = set(t["files"])
    child_wrote = any(e["actor"].startswith("child") and set(e.get("writes", [])) & files for e in events.values())
    return "main 改写子线程文件" if child_wrote else "main 自写"


def diff(multi_attr, solo_attr, multi_ev, solo_ev, out):
    ma = json.load(open(multi_attr)); sa = json.load(open(solo_attr))
    mev = {e["seq"]: e for e in (json.loads(l) for l in open(multi_ev) if l.strip())}
    sev = {e["seq"]: e for e in (json.loads(l) for l in open(solo_ev) if l.strip())}
    keys = set(ma["tests"]) | set(sa["tests"])
    rows = []
    for k in sorted(keys):
        m = ma["tests"].get(k); s = sa["tests"].get(k)
        mv = (m or {}).get("official"); sv = (s or {}).get("official")
        if mv == sv:
            continue
        row = {"key": k, "multi": mv, "solo": sv,
               "multi_events": (m or {}).get("events", {}), "multi_by_actor": (m or {}).get("by_actor", {}),
               "solo_events": (s or {}).get("events", {}), "solo_by_actor": (s or {}).get("by_actor", {}),
               "multi_class": classify(m, mev) if m else "无覆盖", "solo_class": classify(s, sev) if s else "无覆盖"}
        if mv != "passed" and sv == "passed":
            row["kind"] = "只在 multi 挂"
        elif sv != "passed" and mv == "passed":
            row["kind"] = "只在 solo 挂"
        else:
            row["kind"] = "两侧不同非通过"
        rows.append(row)
    summary = defaultdict(lambda: defaultdict(int))
    for r in rows:
        side = "multi_class" if r["kind"] == "只在 multi 挂" else "solo_class"
        summary[r["kind"]][r[side]] += 1
    res = {"rows": rows, "summary": {k: dict(v) for k, v in summary.items()},
           "n_common": len(set(ma["tests"]) & set(sa["tests"]))}
    json.dump(res, open(out, "w"), ensure_ascii=False)
    print(json.dumps(res["summary"], ensure_ascii=False), file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1] == "attr":
        attr(*sys.argv[2:7])
    elif sys.argv[1] == "diff":
        diff(*sys.argv[2:7])
    else:
        raise SystemExit(__doc__)
