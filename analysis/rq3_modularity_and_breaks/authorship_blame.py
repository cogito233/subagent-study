"""u3 blame 1016 with one fix: a subagent rollout's rows before its first `thread_settings_applied` are dropped
only when that prefix is a copy of the parent's history (GPT-5.6 v2 forks). GPT-6.1 subagents start with a fresh
context and emit `thread_settings_applied` mid-rollout, so the original rule dropped their first turn's patches."""
import importlib.util, json, sys, os, glob, collections
spec = importlib.util.spec_from_file_location("bl", "<REPO>/scripts/traj/pb/u3_blame_1016/blame.py")
bl = importlib.util.module_from_spec(spec); spec.loader.exec_module(bl)
_orig_loads = json.loads
STATS = collections.Counter()

def patched_rollout_files(I):
    return bl_codex_rollout_files(I)
bl_codex_rollout_files = bl.codex_rollout_files

def call_ids(f):
    s = set()
    for l in open(f, errors="replace"):
        if '"call_id"' in l:
            try:
                p = json.loads(l).get("payload") or {}
            except Exception:
                continue
            if p.get("call_id"): s.add(p["call_id"])
    return s

def fixed_codex_rollout_files(I):
    by = bl_codex_rollout_files(I)
    # Neutralise the prefix drop for rollouts whose pre-settings prefix shares no call_id with any other thread
    allids = {tid: set().union(*[call_ids(f) for f in fs]) for tid, fs in by.items()}
    for tid, fs in by.items():
        for f in fs:
            rows = [l for l in open(f, errors="replace")]
            first = next((i for i, l in enumerate(rows) if '"thread_settings_applied"' in l), None)
            if first is None: continue
            pre = set()
            for l in rows[:first]:
                if '"call_id"' in l:
                    try: p = json.loads(l).get("payload") or {}
                    except Exception: continue
                    if p.get("call_id"): pre.add(p["call_id"])
            others = set().union(*[v for t, v in allids.items() if t != tid]) if len(allids) > 1 else set()
            if pre and not (pre & others):
                FRESH.add(os.path.abspath(f)); STATS["fresh_files"] += 1
            elif pre:
                STATS["fork_files"] += 1
    return by
FRESH = set()
bl.codex_rollout_files = fixed_codex_rollout_files

# wrap codex_events: re-implement the prefix rule by temporarily hiding thread_settings_applied in FRESH files
_orig_open = open
import builtins
class _Filter:
    def __init__(self, f): self.f = f
    def __iter__(self):
        for l in self.f:
            yield l.replace('"thread_settings_applied"', '"thread_settings_applied_ignored"')
    def __enter__(self): return self
    def __exit__(self, *a): self.f.close()
def _open(path, *a, **k):
    fh = _orig_open(path, *a, **k)
    if isinstance(path, str) and os.path.abspath(path) in FRESH: return _Filter(fh)
    return fh
bl.open = _open   # blame.py's module-level open() lookups resolve here

if __name__ == "__main__":
    k = sys.argv[1]
    r = bl.run_cell(f"cells/{k}", "codex")
    r["fix_stats"] = dict(STATS)
    json.dump(r, _orig_open(f"blame_out/{k}_fixed.json", "w"), indent=1)
    print(k, json.dumps({x: r.get(x) for x in ("fix_stats","n_sub","n_sub_wrote_code","lines_total","lines_root","lines_sub","lines_unattr","lines_root_weak","lines_sub_weak","lines_root_file","lines_sub_file")}))
