#!/usr/bin/env python3
"""Per-function (and per-line) last-semantic-change snapshot from a cell's
checkpoint history.

Usage:
  func_history.py --cell <cell_dir> --out <out_dir> --image <task image>

Reads <cell>/checkpoints/checkpoints.jsonl (snapshot order = index t = 0..n-1),
`git archive`s every snapshot commit from checkpoints/checkpoint.git into
<out>/trees/<id>/, then runs funcdump.go (go/ast, comments dropped, gofmt
layout, sha256 of the printed FuncDecl) on every tree inside the task image
(one docker run). For each function of the FINAL snapshot, keyed by
"<dir>/<Recv>.<Name>":

  t_last     last index t where hash_t != hash_{t-1} (absent counts as a change,
             so a rename = delete + insert = new function at that snapshot)
  first_seen first index the key exists
  n_changes  number of snapshots at which the body differed from the previous one

Also, line granularity: `git blame -w` of every non-test .go file of the final
commit, mapping each line to the snapshot index of the commit that last touched
it (whitespace-only changes ignored). Rename candidates (a key that disappears
while another key appears with the same body hash) are reported, not merged.

Output: <out>/func_history.json
  {"snapshots": [{index, id, commit, tree, elapsed_seconds, reason}],
   "functions": {key: {t_last, first_seen, n_changes, file, start, end,
                       hashes: [per snapshot or null]}},
   "lines": {file: [t_last per line (1-based -> index 0 unused)]},
   "code_lines": {file: [bool per line]},
   "rename_candidates": [...]}
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path


def git(git_dir: Path, *args: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "--git-dir", str(git_dir), *args], capture_output=True,
                          text=True, check=True, **kw)


def load_snapshots(cell: Path) -> list[dict]:
    rows = []
    for i, line in enumerate(l for l in (cell / "checkpoints/checkpoints.jsonl").read_text().splitlines() if l.strip()):
        r = json.loads(line)
        rows.append({"index": i, "id": r["checkpoint_id"], "commit": r["git_commit"],
                     "tree": r["git_tree"], "elapsed_seconds": r.get("elapsed_seconds"),
                     "reason": r.get("reason")})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cell", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--cpus", default="4")
    args = ap.parse_args()
    here = Path(__file__).resolve().parent
    git_dir = args.cell / "checkpoints/checkpoint.git"
    snaps = load_snapshots(args.cell)
    trees = args.out / "trees"
    trees.mkdir(parents=True, exist_ok=True)
    for s in snaps:
        d = trees / s["id"]
        if d.exists():
            subprocess.run(["rm", "-rf", str(d)], check=True)
        d.mkdir()
        p = subprocess.Popen(["git", "--git-dir", str(git_dir), "archive", s["commit"]], stdout=subprocess.PIPE)
        subprocess.run(["tar", "-x", "-C", str(d)], stdin=p.stdout, check=True)
        p.wait()
    script = "set -e; export PATH=/usr/local/go/bin:$PATH; cd /tmp && cp /covblame/funcdump.go . && go build -o /tmp/funcdump funcdump.go; " + \
             " ; ".join(f"/tmp/funcdump /trees/{s['id']} > /trees/{s['id']}.funcs.jsonl" for s in snaps)
    subprocess.run(["docker", "run", "--rm", "--cpus", args.cpus, "-v", f"{here}:/covblame:ro",
                    "-v", f"{trees.resolve()}:/trees", "--entrypoint", "bash", args.image, "-c", script],
                   check=True)
    subprocess.run(["docker", "run", "--rm", "-v", f"{trees.resolve()}:/trees", "--entrypoint", "bash", args.image,
                    "-c", f"chown -R {__import__('os').getuid()}:{__import__('os').getgid()} /trees"], check=False)

    per_snap: list[dict[str, dict]] = []
    broken: list[set[str]] = []  # files that did not parse at snapshot i (syntax error mid-edit)
    for s in snaps:
        table = {}
        bad = set()
        for line in (trees / f"{s['id']}.funcs.jsonl").read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                if "parse_error" in r:
                    bad.add(r["parse_error"])
                else:
                    table[r["key"]] = r
        per_snap.append(table)
        broken.append(bad)
    n = len(snaps)
    final = per_snap[-1]
    functions = {}
    for key, rec in final.items():
        hashes = []
        for i in range(n):
            h = per_snap[i].get(key, {}).get("hash")
            # a snapshot caught mid-edit (file does not parse) carries no
            # function-level information: keep the previous hash
            if h is None and rec["file"] in broken[i] and i > 0:
                h = hashes[i - 1]
            hashes.append(h)
        changes = [i for i in range(n) if hashes[i] is not None and hashes[i] != (hashes[i - 1] if i else None)]
        functions[key] = {
            "t_last": max(changes), "first_seen": min(i for i in range(n) if hashes[i] is not None),
            "n_changes": len(changes), "file": rec["file"], "start": rec["start"], "end": rec["end"],
            "hashes": [h[:12] if h else None for h in hashes],
        }
    renames = []
    for i in range(1, n):
        gone = {k: v["hash"] for k, v in per_snap[i - 1].items() if k not in per_snap[i]}
        new = {k: v["hash"] for k, v in per_snap[i].items() if k not in per_snap[i - 1]}
        for k, h in gone.items():
            for k2, h2 in new.items():
                if h == h2:
                    renames.append({"index": i, "from": k, "to": k2})
    # --- line granularity via git blame -w on the final commit -----------------
    commit_index = {s["commit"]: s["index"] for s in snaps}
    final_commit = snaps[-1]["commit"]
    lines: dict[str, list] = {}
    code_lines: dict[str, list] = {}
    files = sorted({rec["file"] for rec in final.values()})
    for f in files:
        blame = git(git_dir, "blame", "-w", "-l", "--line-porcelain", final_commit, "--", f).stdout
        out = [None]
        code = [None]
        src = (trees / snaps[-1]["id"] / f).read_text(errors="replace").splitlines()
        for chunk in re.finditer(r"^([0-9a-f]{40}) \d+ (\d+)(?: \d+)?\n", blame, re.M):
            sha, lineno = chunk.group(1), int(chunk.group(2))
            while len(out) <= lineno:
                out.append(None)
                code.append(False)
            out[lineno] = commit_index.get(sha)
            text = src[lineno - 1].strip() if lineno - 1 < len(src) else ""
            code[lineno] = bool(text) and not text.startswith("//") and text not in ("{", "}", "(", ")")
        lines[f] = out
        code_lines[f] = code
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "func_history.json").write_text(json.dumps({
        "snapshots": snaps, "functions": functions, "lines": lines, "code_lines": code_lines,
        "rename_candidates": renames,
        "unparsable": [{"index": i, "files": sorted(b)} for i, b in enumerate(broken) if b],
        "n_functions_per_snapshot": [len(t) for t in per_snap],
    }, indent=1))
    print(f"{len(functions)} functions in final tree; per-snapshot counts {[len(t) for t in per_snap]}; "
          f"{len(renames)} rename candidates")
    for k, v in sorted(functions.items(), key=lambda kv: kv[1]["start"]):
        print(f"  t_last={v['t_last']} first={v['first_seen']} changes={v['n_changes']} {k} {v['file']}:{v['start']}-{v['end']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
