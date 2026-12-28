import json
from pathlib import Path
import pytest
import yaml

DIRECTIONS = ('cpu','net','file','runq','epoll','futex')
G = yaml.load((Path(__file__).parents[3]/'init_data/workflows/zh/告警简单根因分析.yml').read_text(), Loader=yaml.CSafeLoader)['workflow']['graph']
N = {n['id']:n['data'] for n in G['nodes']}

def metrics(kind, points, start, pid='11'):
    return json.dumps({'unit':'ns','data':{'timeseries':[{'labels':{'type':'epoll_net' if kind=='epoll' else kind,'pid':pid,'tid_key':'12','pod_name':'pod','node_name':'node','container_id':'container'},'chart':{'chartData':{str(start+i+1):v*1000000 for i,v in enumerate(points)}}}]}})

def score(i, now, pre):
    ns={};exec(N[str(1796120000200+i)]['code'],ns)
    return json.loads(ns['main'](now,pre,'pod','11','container','node',4,8)['result'])

@pytest.mark.parametrize('culprit',DIRECTIONS)
def test_all_directions_use_same_scale_and_matched_comparison(culprit):
    results=[]
    for i,k in enumerate(DIRECTIONS):
        background=50000 if k=='futex' and k!=culprit else 10
        diff=6000 if k==culprit else 0
        now=metrics(k,[background,background+diff,background+diff,background],4);pre=metrics(k,[background]*4,0)
        results.append(score(i,now,pre))
    assert [r['direction'] for r in results if r['pairedCurrentMs']-r['pairedPreviousMs']>0] == [culprit]
    assert [r for r in results if r['direction']==culprit][0]['buckets'][1][2]==6000

def test_no_baseline_missing_and_unrelated_process_are_not_zero():
    r=score(0,metrics('cpu',[1,2],4),metrics('cpu',[2,3],0,pid='100'))
    assert r['pairedCurrentMs'] is None and r['previousSumMs'] is None and r['currentSumMs']==3
    for i,k in enumerate(DIRECTIONS):
        r=score(i,'{}','{}');assert r['currentSumMs'] is None and not r['buckets']

def test_each_previous_query_inherits_scope_and_has_equal_window():
    common=N['1796019900004']; variables={v['variable']:v['value_selector'] for v in common['variables']}
    for kind in DIRECTIONS:
        comp=N[variables[kind][0]];inputs={v['variable']:v['value_selector'][0] for v in comp['variables']}
        now=N[inputs['current']];prev=N[inputs['previous']];assert now['tool_name']==prev['tool_name']
        for key in ('tenantId','nodeName','pid','containerId','pod'):assert prev['tool_parameters'][key]==now['tool_parameters'][key]
        assert prev['tool_parameters']['endTime']==now['tool_parameters']['startTime']
        assert prev['tool_parameters']['startTime']['value']==['1742807803325','futexPreviousStart']
