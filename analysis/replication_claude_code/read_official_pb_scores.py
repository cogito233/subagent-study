# Reads (does not write) the existing official final / last-snapshot scores, agent minutes, stop reasons and main-agent
# Agent/Task call counts of the cc-repro Opus 5.5 ProgramBench cells (logic of <DATA>/tmp/firstbatch_table.py).
# Run: ssh exechost-interactive python3 - < read_official_pb_scores.py

import json, glob, os
B = "<RUNNER>/artifacts/programbench-cc"
O55="claude-opus-5-5"
T=["altdesktop__i3-style.f93821b","parcel-bundler__lightningcss.aa2ed1e","riquito__tuc.16fb471","sirwart__ripsecrets.34c9e03","stranger6667__jsonschema.d52e881","quinn-rs__quinn.bb359cc","rbakbashev__elfcat.52f8cc7","sitkevij__hex.61ae69b"]
runs=[("Single","solo","cc-repro-ns-r1-20261002"),("Single(r1b)","solo","cc-repro-ns-r1b-20261002"),("Multi","subagent-optional","cc-repro-nm-r1-20261002"),("Haiku","subagent-optional","cc-repro-haiku-r1-20261002")]
def sc(d,ev,cid):
    try:
        r=json.load(open(f"{d}/{ev}/{cid}/result.json")); return r.get("n_passed"), r.get("n_tests"), r.get("status") or r.get("error")
    except Exception as e: return None,None,"missing"
def calls(d):
    n={}
    turns=glob.glob(f"{d}/raw/step-*/harbor/*/agent/claude-code.turn-*.txt") or glob.glob(f"{d}/raw/step-*/harbor/*/agent/claude-code.txt")
    for f in turns:
        for l in open(f,errors="replace"):
            if '"Agent"' not in l and '"Task"' not in l: continue
            try: e=json.loads(l)
            except Exception: continue
            if e.get("type")!="assistant" or e.get("parent_tool_use_id"): continue
            for c in e["message"].get("content") or []:
                if c.get("type")=="tool_use" and c.get("name") in ("Agent","Task"):
                    m=(c.get("input") or {}).get("model","default"); n[m]=n.get(m,0)+1
    return n
for t in T:
  for s,a,run in runs:
    d=f"{B}/{a}/{O55}/{run}/instances/{t}"
    if not os.path.exists(d): continue
    st=[json.loads(l) for l in open(f"{d}/steps.jsonl") if l.strip()] if os.path.exists(f"{d}/steps.jsonl") else []
    sec=next((x["seconds"] for x in st if "seconds" in x),None)
    stop=next((x for x in st if x.get("event")=="terminal"),{}).get("reason")
    evs=[e for e in sorted(os.listdir(d)) if e.startswith("evaluations")]
    res={}
    for ev in evs:
        ids=sorted(os.listdir(f"{d}/{ev}")) if os.path.isdir(f"{d}/{ev}") else []
        fin=[i for i in ids if i.endswith("final-workspace")]
        if fin:
            p,n,err=sc(d,ev,fin[0]); res[ev]=("final",p,n,err)
        per=[i for i in ids if not i.endswith("final-workspace")]
        if per and (not fin or not res[ev][2]):
            p,n,err=sc(d,ev,per[-1]); res[ev+"[last]"]=(per[-1],p,n,err)
    flags=[f for f in os.listdir(d) if f.isupper() or f.endswith(".json") and f[0].isupper()]
    exc=glob.glob(f"{d}/raw/step-*/harbor/*/exception.txt")
    print(json.dumps(dict(task=t.split("__")[1].split(".")[0],setup=s,run=run,min=None if sec is None else round(sec/60),stop=stop,calls=calls(d),evals={k:(v[0],v[1],v[2],(round(100*v[1]/v[2],1) if v[2] else None),v[3]) for k,v in res.items()},flags=flags,exc=len(exc))))
