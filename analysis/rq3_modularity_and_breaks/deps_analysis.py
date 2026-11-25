#!/usr/bin/env python3
"""Dependency structure of the five delta programs of fig:case_structure_delta (2026-10-25).

Python agent programs (snapshots of structmetrics_long_20261020/selections.json, extracted with `git archive` into
<SRC>/{s56,m56,s61,m61}):
  units, edges  = scripts/traj/pb/module_compare.py::structure, unchanged: top-level def/class units plus one <module>
                  pseudo-node per file; edge = distinct directed name reference (call, attribute, base, decorator, import).
  communities   = best-modularity of louvain(adj) and louvain(adj, file partition), as solo_multi_structure.py::communities.
  file graph    = unit edges aggregated to files (a -> b: a uses b), as module_compare / dep_graph_viz::layered.
Upstream Rust (src/delta at acd758f, 76 modules = 76 files):
  file graph    = the 09-26 census graph (rust_graph in scripts/traj/pb/upstream_structure_remote_0926.py, exec'd unchanged),
                  checked against artifacts/traj/out/plateau0926/pool/graphs/graphs_all.json.
  units         = approximation written here (no Rust unit graph existed): top-level items of each file after the census
                  comment/string/test stripping (fn, struct, enum, trait, union, macro_rules!, inline mod { }); an
                  `impl X` / `impl T for X` block joins X's unit when X is defined in the same file, else forms unit
                  `impl X`; const / static / type items, `use` lines, `mod x;` and other top-level statements form the
                  file's <module> node (as Python module-level names do in module_compare). Edge = an identifier in
                  unit u that names an item defined in u's own file, or in a file u's file references in the census graph
                  (all such candidates). Method calls on values are not resolved (as in the Python tool).
Metrics (per program):
  (a) cross_file_share  = unit edges whose ends lie in different files / all unit edges (also without <module> nodes);
      cross_comm_share  = same across communities of the unit graph.
  (b) on the file graph (and the community graph): SCCs with >1 member, largest SCC size, layers = nodes on the longest
      chain of the condensation (census longest_path convention).
  (c) hub = file depended on by the most other files (distinct in-neighbours); for the one-file program, the unit
      depended on by the most other units. Also: largest SCC when the hub is treated as a design rule (its out-edges
      removed), per docs/MEMO_REPO_STRUCTURE_AND_HYPOTHESIS_20260927.md.
usage: python3 deps_analysis.py <SRC> <out.json>
"""
import ast, collections, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "scripts/traj/pb"))
import module_compare as mc  # noqa: E402

# census Rust graph code, exec'd unchanged (the module itself writes to /data_fast at import)
_CEN = open(os.path.join(REPO, "scripts/traj/pb/upstream_structure_remote_0926.py")).read().split("\n")
_seg = lambda a, b: "\n".join(_CEN[a - 1:b])
US = {"re": re, "collections": collections, "os": os, "math": __import__("math"), "json": json}
exec(_seg(90, 405) + "\n" + _seg(563, 652), US)

PROGRAMS = [("s56", "GPT-5.6 Single-Ext."), ("m56", "GPT-5.6 Multi-Ext."), ("s61", "GPT-6.1 Single-Ext."),
            ("m61", "GPT-6.1 Multi-Ext."), ("up", "Upstream (Rust)")]


# ------------------------------------------------------------------ graph helpers
def sccs(nodes, edges):
    E = collections.defaultdict(set)
    for a, b in edges:
        E[a].add(b)
    return US["sccs_of"](sorted(nodes), E)


def layers(nodes, edges):
    E = collections.defaultdict(set)
    for a, b in edges:
        E[a].add(b)
    lp, depth, _ = US["longest_path"](sorted(nodes), E)
    return lp, depth


def graph_metrics(nodes, edges, size):
    """nodes: modules; edges: set of (a, b) a uses b, a != b; size: module -> lines"""
    sc = sccs(nodes, edges)
    big = [c for c in sc if len(c) > 1]
    largest = max(big, key=len) if big else []
    lp, depth = layers(nodes, edges)
    indeg = collections.Counter(b for a, b in edges)
    hub, hub_in = (max(sorted(nodes), key=lambda m: (indeg[m], size.get(m, 0))), 0)
    hub_in = indeg[hub]
    # hub as design rule: drop its out-edges
    e2 = {(a, b) for a, b in edges if a != hub}
    big2 = [c for c in sccs(nodes, e2) if len(c) > 1]
    tot = sum(size.get(m, 0) for m in nodes) or 1
    return dict(n_modules=len(nodes), n_edges=len(edges), n_scc_gt1=len(big), scc_sizes=sorted((len(c) for c in big), reverse=True),
                largest_scc=len(largest), largest_scc_line_share=sum(size.get(m, 0) for m in largest) / tot,
                largest_scc_members=sorted(largest), layers=lp, hub=hub, hub_in=hub_in,
                hub_rule_largest_scc=max((len(c) for c in big2), default=0),
                hub_rule_n_scc_gt1=len(big2), _depth=depth)


# ------------------------------------------------------------------ Python programs
def python_program(root):
    st = mc.structure({"id": os.path.basename(root)}, root=root)
    fo, size = st["_file_of"], st["_size"]
    E = st["_edges"]
    nodes = sorted(set(st["_units"]) | {x for e in E for x in e})
    adj = {n: set() for n in nodes}
    for a, b in E:
        adj[a].add(b); adj[b].add(a)
    best = max([mc.louvain(adj), mc.louvain(adj, {n: fo[n] for n in adj})], key=lambda p: mc.modularity(adj, p) or 0)
    files = sorted(st["_repo"].files)
    flines = {f: len(st["_repo"].files[f].splitlines()) for f in files}
    return dict(st=st, E=E, nodes=nodes, file_of=fo, size=size, comm=best, files=files, flines=flines,
                q_comm=mc.modularity(adj, best))


# ------------------------------------------------------------------ Rust upstream
ITEM = re.compile(r"^(?:pub(?:\s*\([^)]*\))?\s+)?(?:default\s+)?(?:const\s+(?=fn|unsafe)|async\s+|unsafe\s+|extern\s+(?:\"\"\s+)?)*"
                  r"(fn|struct|enum|trait|union|const|static|type|macro_rules!|mod|impl)\b", re.M)
IDENT = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


def _block_end(code, i):
    """from position i (inside an item header at depth 0) to the end of the item: matching '}' of its first '{', or ';'"""
    depth = 0; n = len(code)
    while i < n:
        c = code[i]
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "{":
            j, d = i + 1, 1
            while j < n and d:
                if code[j] == "{": d += 1
                elif code[j] == "}": d -= 1
                j += 1
            return j
        elif c == ";" and depth == 0:
            return i + 1
        i += 1
    return n


def _impl_target(header):
    h = re.sub(r"<[^<>]*(?:<[^<>]*>[^<>]*)*>", "", header)          # drop generics (2 levels)
    m = re.search(r"\bfor\s+&?(?:mut\s+)?(?:[\w:]+::)?(\w+)", h) or re.search(r"\bimpl\s+&?(?:[\w:]+::)?(\w+)", h)
    return m.group(1) if m else "?"


def rust_units(code):
    """-> list of (unit name, text) for top-level items, plus the <module> remainder text."""
    units, i, rest, n = [], 0, [], len(code)
    # walk top level: brace depth 0 positions
    depth, pos, last = 0, 0, 0
    tops = []
    while pos < n:
        c = code[pos]
        if c == "{": depth += 1
        elif c == "}": depth -= 1
        elif depth == 0 and (pos == 0 or code[pos - 1] == "\n"):
            m = ITEM.match(code, pos)
            if m:
                end = _block_end(code, m.end())
                tops.append((pos, end, m.group(1)))
                pos = end
                continue
        pos += 1
    cur = 0
    for a, b, kind in tops:
        txt = code[a:b]
        if kind == "mod" and "{" not in txt:          # `mod x;` declaration: stays in <module>
            continue
        rest.append(code[cur:a]); cur = b
        head = txt.split("{", 1)[0]
        if kind == "impl":
            name = ("impl", _impl_target(head))
        elif kind == "macro_rules!":
            m = re.search(r"macro_rules!\s*(\w+)", head); name = ("item", m.group(1) if m else "?")
        else:
            m = re.search(r"\b" + re.escape(kind) + r"\s+(\w+)", head); name = ("item", m.group(1) if m else "?")
        units.append((name, kind, txt, code.count("\n", 0, a) + 1, code.count("\n", 0, b) + 1))
    rest.append(code[cur:])
    return units, "".join(rest)


def rust_program(root, graphs_json):
    crates, code_names, files = US["rust_sources"](root, ".")
    mods, edges, entries, code, lits, extra = US["rust_graph"](root, {"bin": "."})
    met, edges2, preds, leaves, core, dep = US["metrics"](mods, edges, entries)
    ref = json.load(open(graphs_json))["dandavison__delta.acd758f"]
    mine = sorted([a, b] for a in edges2 for b in edges2[a])
    assert sorted(n["id"] for n in ref["nodes"]) == sorted(mods), "module set differs from census"
    assert mine == ref["edges"], "edge set differs from census"
    fedges = {(a, b) for a in edges2 for b in edges2[a]}
    # units
    defs = collections.defaultdict(set)      # item name -> files defining it
    uinfo = {}                               # unit id -> (file, text, lines)
    file_units = {}
    for rel in sorted(mods):
        us, rest = rust_units(code[rel])
        local = {}
        for (k, nm), kind, txt, a, b in us:
            if k == "item" and kind in ("const", "static", "type"):   # module-level values: the file's <module> node,
                local[nm] = f"{rel}::<module>"; defs[nm].add(rel)       # as Python globals in module_compare
                rest += txt
                continue
            if k == "item":
                uid = f"{rel}::{nm}"
                local[nm] = uid
                defs[nm].add(rel)
                prev = uinfo.get(uid)
                uinfo[uid] = (rel, (prev[1] if prev else "") + txt, (prev[2] if prev else 0) + (b - a + 1))
        uinfo[f"{rel}::<module>"] = (rel, rest, 0)
        for (k, nm), kind, txt, a, b in us:
            if k == "impl":
                uid = local.get(nm) or f"{rel}::impl {nm}"
                prev = uinfo.get(uid)
                uinfo[uid] = (rel, (prev[1] if prev else "") + txt, (prev[2] if prev else 0) + (b - a + 1))
        file_units[rel] = local
    E = set()
    for uid, (rel, txt, _) in uinfo.items():
        own = uid.split("::", 1)[1]
        own_name = own[5:] if own.startswith("impl ") else own
        for nm in set(IDENT.findall(txt)):
            if nm == own_name:
                continue
            if nm in file_units[rel]:
                tgt = file_units[rel][nm]
                if tgt != uid: E.add((uid, tgt))
                continue
            for f2 in defs.get(nm, ()):
                if f2 != rel and f2 in edges2[rel]:
                    E.add((uid, file_units[f2][nm]))
    touched = {x for e in E for x in e}
    nodes = sorted(u for u in uinfo if not u.endswith("::<module>") or u in touched)
    size = {u: v[2] for u, v in uinfo.items()}
    file_of = {u: v[0] for u, v in uinfo.items()}
    return dict(mods=mods, fedges=fedges, E=E, nodes=nodes, file_of=file_of, size=size,
                n_units=sum(1 for u in uinfo if not u.endswith("::<module>")), census=met)


def cross_shares(E, part):
    E1 = [(a, b) for a, b in E]
    E2 = [(a, b) for a, b in E if not a.endswith("::<module>") and not b.endswith("::<module>")]
    s = lambda es: (sum(1 for a, b in es if part[a] != part[b]), len(es))
    return s(E1), s(E2)


def module_edges(E, part):
    return {(part[a], part[b]) for a, b in E if part[a] != part[b]}


PERFILE = os.path.join(REPO, "artifacts/analysis/case_structure_delta_20261025/perfile_delta.jsonl")
PF_KEY = {"s56": ("5.6", "S_eqc"), "m56": ("5.6", "M"), "s61": ("6.1", "S_eqc"), "m61": ("6.1", "M"), "up": ("oracle", "oracle")}


def nloc_of(key):
    for l in open(PERFILE):
        d = json.loads(l)
        if (d["gen"], d["role"]) == PF_KEY[key]:
            return {f["path"]: f["nloc"] for f in d["files"]}


def main(src, out):
    res = {}
    for key, label in PROGRAMS:
        if key == "up":
            P = rust_program(os.path.join(src, "up"), os.path.join(REPO, "artifacts/traj/out/plateau0926/pool/graphs/graphs_all.json"))
            fo = P["file_of"]
            (cx, ne), (cx2, ne2) = cross_shares(P["E"], fo)
            flines = {m: P["mods"][m]["loc"] for m in P["mods"]}
            fm = graph_metrics(sorted(P["mods"]), P["fedges"], flines)
            # unit hub
            uin = collections.Counter(b for a, b in P["E"] if not b.endswith("<module>"))
            uh = uin.most_common(1)[0]
            r = dict(label=label, n_files=len(P["mods"]), n_units=P["n_units"], unit_edges=ne, cross_file_edges=cx,
                     cross_file_share=cx / ne, unit_edges_no_module=ne2, cross_file_share_no_module=cx2 / ne2,
                     file_graph={k: v for k, v in fm.items() if not k.startswith("_")},
                     unit_hub=[uh[0], uh[1]], census_check=dict(n_modules=P["census"]["n_modules"], longest_chain=P["census"]["longest_chain"],
                                                                 largest_scc_n=P["census"]["largest_scc_n"], largest_scc_loc_share=P["census"]["largest_scc_loc_share"]),
                     file_lines=flines, file_edges=sorted(P["fedges"]), file_layer=fm["_depth"])
            res[key] = r
            continue
        P = python_program(os.path.join(src, key))
        st, E, fo, comm, size = P["st"], P["E"], P["file_of"], P["comm"], P["size"]
        (cx, ne), (cx2, ne2) = cross_shares(E, fo)
        (cc, _), (cc2, _) = cross_shares(E, comm)
        files = P["files"]
        fm = graph_metrics(files, module_edges(E, fo), P["flines"])
        cl = collections.Counter()
        for n in P["nodes"]:
            cl[comm[n]] += size[n]
        cm = graph_metrics(sorted(cl), module_edges(E, comm), cl)
        uin = collections.Counter(b for a, b in E if not b.endswith("<module>"))
        uh = uin.most_common(1)[0]
        cnames = {}
        for c in cl:
            ms = [n for n in P["nodes"] if comm[n] == c and not n.endswith("<module>")]
            top = max(ms, key=lambda n: size[n]) if ms else [n for n in P["nodes"] if comm[n] == c][0]
            cnames[str(c)] = top
        r = dict(label=label, n_files=len(files), n_units=len(st["_units"]), unit_edges=ne, cross_file_edges=cx,
                 cross_file_share=cx / ne, unit_edges_no_module=ne2, cross_file_share_no_module=cx2 / ne2,
                 n_comm=len(cl), q_comm=P["q_comm"], cross_comm_edges=cc, cross_comm_share=cc / ne, cross_comm_share_no_module=cc2 / ne2,
                 file_graph={k: v for k, v in fm.items() if not k.startswith("_")},
                 comm_graph={k: (v if k not in ("hub", "largest_scc_members") else (cnames[str(v)] if k == "hub" else [cnames[str(x)] for x in v]))
                             for k, v in cm.items() if not k.startswith("_")},
                 unit_hub=[uh[0], uh[1]],
                 file_lines=P["flines"], file_edges=sorted(module_edges(E, fo)), file_layer=fm["_depth"],
                 comm_lines={cnames[str(c)]: v for c, v in cl.items()},
                 comm_edges=sorted([cnames[str(a)], cnames[str(b)]] for a, b in module_edges(E, comm)),
                 comm_layer={cnames[str(c)]: d for c, d in cm["_depth"].items()},
                 comm_files={cnames[str(c)]: collections.Counter(fo[n] for n in P["nodes"] if comm[n] == c).most_common(3) for c in cl})
        res[key] = r
    for key, r in res.items():
        nl = nloc_of(key); tot = sum(nl.values())
        r["file_nloc"] = nl; r["nloc_total"] = tot
        r["file_graph"]["largest_scc_nloc_share"] = sum(nl.get(m, 0) for m in r["file_graph"]["largest_scc_members"]) / tot
    json.dump(res, open(out, "w"), indent=1, default=list)
    for k, r in res.items():
        fg = r["file_graph"]
        print(f"{r['label']:22s} files={r['n_files']:3d} units={r['n_units']:4d} edges={r['unit_edges']:5d} "
              f"cross-file={r['cross_file_share']:.1%} (no<module> {r['cross_file_share_no_module']:.1%})"
              + (f" comm={r['n_comm']} cross-comm={r['cross_comm_share']:.1%} (no<module> {r['cross_comm_share_no_module']:.1%})" if "n_comm" in r else ""))
        print(f"   file graph: edges={fg['n_edges']} SCC>1={fg['n_scc_gt1']} sizes={fg['scc_sizes']} largest={fg['largest_scc']} "
              f"({fg['largest_scc_line_share']:.0%} lines, {fg['largest_scc_nloc_share']:.0%} NLOC) layers={fg['layers']} hub={fg['hub']} in={fg['hub_in']} "
              f"hub-as-rule largest SCC={fg['hub_rule_largest_scc']} | unit hub={r['unit_hub']}")
        if "comm_graph" in r:
            cg = r["comm_graph"]
            print(f"   comm graph: n={cg['n_modules']} edges={cg['n_edges']} SCC>1={cg['n_scc_gt1']} sizes={cg['scc_sizes']} largest={cg['largest_scc']} "
                  f"({cg['largest_scc_line_share']:.0%} lines) layers={cg['layers']} hub={cg['hub']} in={cg['hub_in']} hub-as-rule={cg['hub_rule_largest_scc']}")
        if "census_check" in r:
            print("   census:", r["census_check"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
