# Per-file driver appended to ../structmetrics_20261019/metrics_remote.py (unchanged), piped to the exechost lizard venv:
#   cat ../structmetrics_20261019/metrics_remote.py perfile_driver.py | sed "s#__SEL__#$(base64 < ../structmetrics_long_20261020/selections.json | tr -d '\n')#" |
#     ssh exechost-remote 'PYTHONDONTWRITEBYTECODE=1 <DATA>/tmp/structmetrics_20261019/venv/bin/python - snap' > perfile_delta.jsonl
# Read-only on exechost. Same product-code rule and same snapshots as measure_driver.py (tab:structure_long), but it
# also emits the per-file breakdown (lizard nloc, functions, CCN sum, class count) that measure() aggregates.
import base64
SEL = json.loads(base64.b64decode("__SEL__"))
def perfile(files):
    rows = []
    for p, src in files.items():
        ext = os.path.splitext(p)[1].lower(); lg = LANG.get(ext)
        if GEN_RX.search("\n".join(src.split("\n", 40)[:40])): continue
        try:
            fi = lizard.analyze_file.analyze_source_code(p, src); nloc = fi.nloc; fl_ = fi.function_list
        except Exception:
            nloc = sum(1 for l in src.split("\n") if l.strip() and not l.strip().startswith(("#", "//"))); fl_ = []
        if nloc == 0: continue
        rx = TYPE_RX.get(lg)
        nt = sum(1 for l in src.split("\n") if rx and rx.match(l)) if rx else 0
        rows.append(dict(path=p, nloc=nloc, n_func=len(fl_), ccn_sum=sum(f.cyclomatic_complexity for f in fl_),
                         fn_nloc_sum=sum(f.nloc for f in fl_), n_types=nt))
    return sorted(rows, key=lambda r: -r["nloc"])
def snapfiles(s):
    I = s["path"]; G = I + "/checkpoints/checkpoint.git"
    cks = [json.loads(l) for l in open(I + "/checkpoints/checkpoints.jsonl") if l.strip()]
    byid = {c["checkpoint_id"]: c for c in cks if c.get("git_commit")}
    c0 = [c for c in cks if c.get("git_commit")][0]
    t0 = tree(G, c0["git_commit"]); t1 = tree(G, byid[s["ckpt"]]["git_commit"])
    keep = {p: h for p, h in t1.items() if p not in t0 and is_code(p) and os.path.basename(p) != "executable"}
    if not keep:
        keep = {p: h for p, h in t1.items() if p not in t0 and is_code(p, True) and os.path.basename(p) != "executable"}
    texts = cat_many(G, sorted(set(keep.values())))
    return {p: texts.get(h, "") for p, h in keep.items()}, byid[s["ckpt"]]["git_commit"]
for s in SEL:
    if s["task"] != "delta" or s["role"] not in ("S_eqc", "M", "M_eqc"): continue
    files, commit = snapfiles(s)
    print(json.dumps(dict(gen=s["gen"], task=s["task"], role=s["role"], ckpt=s["ckpt"], git_commit=commit, files=perfile(files))), flush=True)
src = f"{UP}/src/delta"; scope = json.load(open(f"{UP}/out/delta.json"))
fm = oracle_files("delta", src, scope); ofiles = {}
for rel, fp in fm.items():
    t = open(fp, encoding="utf-8", errors="replace").read()
    if rel.endswith(".rs"): t = strip_rust_cfg_test(t)
    ofiles[rel] = t
print(json.dumps(dict(gen="oracle", task="delta", role="oracle", files=perfile(ofiles))), flush=True)
