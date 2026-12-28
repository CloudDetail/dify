"""Futex evidence is per-instance and interval, not a per-request lock diagnosis."""
import json
from pathlib import Path
import yaml

DSL = Path(__file__).resolve().parents[3] / 'init_data/workflows/zh/告警简单根因分析.yml'
def fixture():
    graph = yaml.load(DSL.read_text(), Loader=yaml.CSafeLoader)['workflow']['graph']
    nodes = {n['id']: n['data'] for n in graph['nodes']}
    env = {}; exec(nodes['1796019900004']['code'], env)
    return graph, nodes, env['main']

def test_futex_branch_is_scoped_and_reaches_reasoner():
    g,n,_=fixture(); links={(e['source'],e['sourceHandle'],e['target']) for e in g['edges']}
    assert len(n)==len(g['nodes']) and all(e['source'] in n and e['target'] in n for e in g['edges'])
    assert '1796019900001' not in n
    assert n['1796019900008']['code'] == n['17511129103380']['code']
    for a,b in zip(['17443388421360','1796019900002','1796019900008','1796019900003','1796120000205','1796019900007','1796019900004'],['1796019900002','1796019900008','1796019900003','1796120000205','1796019900007','1796019900004','17430596469370']):
        assert (a,'source',b) in links
    for k in ('1796019900002','1796019900003'):
        for param in ('pid','containerId','pod','nodeName'):
            assert n[k]['tool_parameters'][param] == n['17430610719970']['tool_parameters'][param]
    assert '1796019900004.result' in str(n['17430596469370']['prompt_template'])

def test_trace_exact_service_window_and_unit():
    _,_,fn=fixture();lo=1000000;hi=9000000
    def tr(unit='us',start=2000000,svc='s',kind='server'):
        return json.dumps({'data':{'unit':unit,'data':[{'traceId':'t','spans':[{'startTime':start,'serviceName':svc,'name':'/deduct','duration':3001000,'spanKind':kind}]}]}})
    def run(t):return json.loads(fn(*(['{}']*7),t,'s',lo,hi)['result'])
    assert run(tr())['traceEvidence']['examples'][0]['durationMs']==3001
    for t in (tr(unit='ms'),tr(start=hi),tr(svc='else'),tr(kind='client'),'invalid'):
        assert not run(t)['traceEvidence'].get('examples')
    assert len(run(tr())['directions']) == 6
