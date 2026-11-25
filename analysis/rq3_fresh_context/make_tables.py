"""Markdown tables of the audit doc, from audit_out.json and pooled_se_out.json."""
import json
from statistics import mean
O = json.load(open('audit_out.json')); P = json.load(open('pooled_se_out.json'))
name = {'delta': 'delta', 'lcss': 'lightningcss', 'solar': 'solar'}
print("| 面板 | 臂（次数） | 1 h 最高分 | 1 h 当前分 | 3 h 最高分 | 3 h 当前分 | 12 h 最高分 | 12 h 当前分 |")
print("|---|---|---:|---:|---:|---:|---:|---:|")
for g in ('5.6', '6.1'):
    for t in ('delta', 'lcss', 'solar'):
        for arm, lab in (('same', '续会话'), ('clr', '新会话链')):
            cells = []
            for h in (1, 3, 12):
                G = O['gains'][f'{g}|{t}|{arm}|{h}']
                for k in ('bsf', 'cur'):
                    m = mean(x[k] for x in G); runs = '/'.join(f"{x[k]:+.1f}" for x in G)
                    cells.append(f"{m:+.2f}" + (f" ({runs})" if len(G) > 1 else ""))
            print(f"| {g} {name[t]} | {lab}（{len(O['gains'][f'{g}|{t}|{arm}|1'])}） | " + " | ".join(cells) + " |")
        mg = []
        for h in (1, 3, 12):
            for k in ('bsf', 'cur'):
                s = mean(x[k] for x in O['gains'][f'{g}|{t}|same|{h}']); c = mean(x[k] for x in O['gains'][f'{g}|{t}|clr|{h}'])
                mg.append(f"**{c - s:+.2f}**")
        print("| | 差（链 − 续） | " + " | ".join(mg) + " |")
print()
print("| 面板 | 1 h 差（最高分） | 重跑差 \\|r1−r2\\|（续 / 链） | 2 SE | 超出噪声？ |")
print("|---|---:|---|---:|---|")
for g in ('5.6', '6.1'):
    for t in ('delta', 'lcss', 'solar'):
        v = O['verdict_1h'][f'{g} {t}']; rs = O['rerun'].get(f'{g}|{t}|same'); rc = O['rerun'][f'{g}|{t}|clr']
        p = P['panels'][f'{g} {t}']
        print(f"| {g} {name[t]} | {v['margin_bsf']:+.2f} | {('%.2f' % rs['bsf']) if rs else '—（1 次）'} / {rc['bsf']:.2f} | {p['two_se_ex']:.2f} | {'是' if v['margin_bsf'] > p['two_se_ex'] else '否'} |")
