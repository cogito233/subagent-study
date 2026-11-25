"""gittype GPT-5.6 Sol Single: commands that run the reference program and mention export/history/stats; how they capture streams."""
import json,sys,re
M='<TMP>'
d=json.load(open('<REPO>/artifacts/analysis/selfcheck_rq2_20261020/runs_remote.json'))
for r in d:
    if not(r['gen']=='GPT-5.6' and r['setup']==sys.argv[2] and r['task']==sys.argv[1]): continue
    f=M+r['rollouts'][0][-1]
    rows=[json.loads(l) for l in open(f)]
    t0=None; calls=[]; outs={}
    for x in rows:
        p=x.get('payload',{}); t=p.get('type')
        if t in('custom_tool_call','function_call'): calls.append((x['timestamp'],p.get('call_id'),str(p.get('input') or p.get('arguments'))))
        elif t in('custom_tool_call_output','function_call_output'):
            o=p.get('output'); o=''.join(i.get('text','') for i in o) if isinstance(o,list) else o; outs[p.get('call_id')]=str(o)
    print('\n#####',r['task'],r['rep'],r['run'],len(calls))
    for i,(ts,cid,inp) in enumerate(calls):
        if re.search(sys.argv[3],inp):
            print(f'--- [{i}] {ts}', inp[:int(sys.argv[4])].replace('\\n','\n'))
            print('   >>>', outs.get(cid,'')[:300].replace('\\n','\n'))
