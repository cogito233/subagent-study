#!/usr/bin/env python3
"""List-price cost of every Opus 5.5 RQ1 replication cell (10 ProgramBench + 10 NL2Repo tasks x Single /
Multi / Multi+Haiku), by the method of docs/archive/2026-10/RESULTS_CLAUDE_COST_20261003.md §0:
token usage from every assistant message's message.usage in the Claude Code session JSONLs (main session
*.jsonl and subagents/agent-*.jsonl), de-duplicated by message id across a continuation chain, taking the
MAX of each usage field per id (streamed partial records), <synthetic> skipped; prices USD/Mtok:
Opus 5.5 in 4 / out 20, Haiku 4.5 in 1 / out 5; cache read 0.1x input, cache write 1.25x input.
Subagent = message found in a subagents/ file. Also counts subagent sessions (agent-*.jsonl with usage)
and main-session Agent/Task tool calls. Run on exechost as pc (session files are mode 600, owner pc).
Prints one JSON line per cell; reads only."""
import glob, json, os
P = {"claude-opus-5-5": (4, 20), "claude-haiku-4-5-20251001": (1, 5)}
B = "<RUNNER>/artifacts/programbench-cc"
J = "<DATA>/nl2repo-cc283/jobs"
O = "claude-opus-5-5"
PB = {"elfcat": "rbakbashev__elfcat.52f8cc7", "hex": "sitkevij__hex.61ae69b", "quinn": "quinn-rs__quinn.bb359cc",
      "delta": "dandavison__delta.acd758f", "solar": "paradigmxyz__solar.5190d0e",
      "jsonschema": "stranger6667__jsonschema.d52e881", "tuc": "riquito__tuc.16fb471",
      "ripsecrets": "sirwart__ripsecrets.34c9e03", "lightningcss": "parcel-bundler__lightningcss.aa2ed1e",
      "i3-style": "altdesktop__i3-style.f93821b"}
def pbchain(task, setup):
    t = PB[task]
    if setup == "Single":
        run = {"delta": "cc-ns-solo-r1-20260930", "solar": "cc-gen-ns-r1-20260930"}.get(task, "cc-repro-ns-r1-20261002")
        return [f"{B}/solo/{O}/{run}/instances/{t}"]
    if setup == "Multi":
        run = {"delta": "cc-gen-nm-r1-20260930"}.get(task, "cc-repro-nm-r1-20261002")
        return [f"{B}/subagent-optional/{O}/{run}/instances/{t}"]
    if task in ("delta", "solar"):
        return [f"{B}/subagent-optional/{O}/cc-gen-haiku-r1-20260930/instances/{t}",
                f"{B}/subagent-optional/{O}/cc-gen-haiku-r1c-20261002/instances/{t}"]
    return [f"{B}/subagent-optional/{O}/cc-repro-haiku-r1-20261002/instances/{t}"]
def pbfiles(d):
    h = f"{d}/raw/step-*/harbor/*/agent/sessions/projects/*"
    return glob.glob(f"{h}/*.jsonl"), glob.glob(f"{h}/*/subagents/*.jsonl")
def nlfiles(job):
    h = f"{J}/{job}/*/agent/sessions/projects/*"
    return glob.glob(f"{h}/*.jsonl"), glob.glob(f"{h}/*/subagents/*.jsonl")
def stream_calls(paths):
    n = 0
    for f in paths:
        for l in open(f, errors="replace"):
            if '"Agent"' not in l and '"Task"' not in l: continue
            try: e = json.loads(l)
            except Exception: continue
            if e.get("type") != "assistant" or e.get("parent_tool_use_id"): continue
            for c in (e.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") in ("Agent", "Task"): n += 1
    return n
def cost(mains, subs):
    msgs = {}; unreadable = 0; subsess = 0
    for f, sub in [(x, False) for x in mains] + [(x, True) for x in subs]:
        try: fh = open(f, errors="replace")
        except PermissionError: unreadable += 1; continue
        had = False
        for l in fh:
            try: e = json.loads(l)
            except Exception: continue
            if e.get("type") != "assistant": continue
            m = e.get("message") or {}; u = m.get("usage") or {}; mid = m.get("id")
            if not mid or m.get("model") == "<synthetic>" or not u: continue
            had = True
            c = msgs.setdefault(mid, {"model": m.get("model"), "sub": sub})
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                c[k] = max(c.get(k, 0), u.get(k) or 0)
        if sub and had: subsess += 1
    tot = main = sub = 0.0; by = {}; unk = set()
    for v in msgs.values():
        if v["model"] not in P: unk.add(v["model"]); continue
        i, o = P[v["model"]]
        c = (v.get("input_tokens", 0) * i + v.get("output_tokens", 0) * o
             + v.get("cache_read_input_tokens", 0) * i * 0.1 + v.get("cache_creation_input_tokens", 0) * i * 1.25) / 1e6
        tot += c; by[v["model"]] = by.get(v["model"], 0) + c
        if v["sub"]: sub += c
        else: main += c
    return dict(usd=round(tot, 2), main_usd=round(main, 2), sub_usd=round(sub, 2),
                by_model={k: round(x, 2) for k, x in by.items()}, sub_sessions=subsess,
                unpriced_models=sorted(unk), unreadable_files=unreadable, n_msgs=len(msgs))
for task in PB:
    for setup in ("Single", "Multi", "Haiku"):
        chain = pbchain(task, setup); mains, subs = [], []
        for d in chain:
            a, b = pbfiles(d); mains += a; subs += b
        st = []
        for d in chain:
            st += glob.glob(f"{d}/raw/step-*/harbor/*/agent/claude-code.txt") or []
        r = dict(bench="ProgramBench", task=task, setup=setup, chain=[d.split("/")[-3] for d in chain],
                 main_agent_calls=stream_calls(st), **cost(mains, subs))
        print(json.dumps(r))
for task in ["verifiers", "frontmatter", "sqlparse", "synthetic", "flask-restful",
             "pyquery", "markdownify", "markupsafe", "autopep8", "python-pathspec"]:
    for setup, s in (("Single", "solo"), ("Multi", "multi"), ("Haiku", "multi-haiku")):
        job = f"cc-repro-nl2r-opus55-{s}-r1-20261002-{task}"
        mains, subs = nlfiles(job)
        r = dict(bench="NL2Repo", task=task, setup=setup, chain=[job],
                 main_agent_calls=stream_calls(glob.glob(f"{J}/{job}/*/agent/claude-code.txt")), **cost(mains, subs))
        print(json.dumps(r))
