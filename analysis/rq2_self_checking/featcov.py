"""GPT-5.6 Sol delta / lightningcss Single: failing hidden tests split by whether Single ever compared their feature
(features_cmp_end_list from selfcheck_runs_v4.jsonl, checkcov_1001 matcher), overall and on tests both... Multi passes."""
import json,collections,os
ROOT='<REPO>'
runs={(r['task'],r['run']):r for r in map(json.loads,open(ROOT+'/artifacts/analysis/selfcheck_rq2_20261020/selfcheck_runs_v4.jsonl')) if r['gen']=='GPT-5.6'}
S=json.load(open('pertest56.json')); M=json.load(open('pertest56M.json'))
for task in ('delta','lightningcss'):
    F=json.load(open(f'{ROOT}/artifacts/traj/out/checkcov_1001/features_{task}.json'))
    mfail=None
    Mp=collections.Counter(); nM=0
    for k,v in M.items():
        if not k.startswith(task+'|') or sum(s=='P' for s in v['tests'].values())==0: continue
        nM+=1
        for t,s in v['tests'].items():
            if s=='P': Mp[t]+=1
    for k,v in S.items():
        if not k.startswith(task+'|'): continue
        run=k.split('|')[1]; R=runs[(task,run)]
        cmp_=set(R['features_cmp_end_list'])
        fail=[t for t,s in v['tests'].items() if s=='F' and t in F]
        gap=[t for t in fail if Mp[t]==nM]
        nc=lambda L: sum(F[t]['primary'] not in cmp_ for t in L)
        ff=collections.Counter(F[t]['primary'] for t in gap if F[t]['primary'] not in cmp_)
        print(task, run[:50], 'features compared',len(cmp_),'| fail',len(fail),'never-compared',nc(fail),'| gap',len(gap),'never-compared',nc(gap), ff.most_common(6))
