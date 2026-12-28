import json
from pathlib import Path

import pytest
import yaml


@pytest.fixture(scope='module')
def score():
    graph = yaml.safe_load((Path(__file__).parents[3] / 'init_data/workflows/zh/告警简单根因分析.yml').read_text())['workflow']['graph']
    ns = {}
    exec(next(n['data']['code'] for n in graph['nodes'] if n['id'] == '1779332548470'), ns)
    def run(now, history, **target):
        wrap = lambda rows: json.dumps({'data': {'timeseries': rows}})
        return json.loads(ns['main'](wrap(now), wrap(history), {'podName':'orders', 'namespace':'ns', 'containerPid':'7', **target})['result'])
    return run


def row(pid, value, resource='cpu', **labels):
    return {'labels': {'pod_name':'orders','namespace':'ns','container_id':'c','pid':pid,'type':resource, **labels},
            'chart':{'chartData':{'1':value}}}


def test_history_only_processes_do_not_affect_comparison(score):
    r = score([row('10', 9)], [row('9', 999), row('7', 500), row('10', 3)])
    assert (r['instance']['pid'], r['score'], r['resourceScores']['cpu']['baseline']) == ('10', 2, 3)


def test_multiple_live_processes_rank_only_same_identity_pairs(score):
    now = [row('1', 3),row('2', 9),row('3', 1000),row('2', 10000, namespace='other')]
    history = [row('2', 3),row('1', 3)]
    assert score(now, history) == score(now[::-1], history[::-1])
    assert score(now, history)['instance']['pid'] == '2'
    assert score(now, history, pid='1')['instance']['pid'] == '1'
    assert score(now, history, pid='1')['score'] == 0


@pytest.mark.parametrize('hist', [[row('8', 15)], [row('9', 15, container_id='different')],
                                  [row('9', 20, 'net')], [row('9', None)]])
def test_missing_matching_baseline_is_not_a_zero_baseline(score, hist):
    r = score([row('9', 100)], hist)
    assert (r['queryStatus'],r['score'],r['resourceScores']) == ('no_comparable_history',0,{})


def test_history_without_current_never_selects_old_pid(score):
    r = score([], [row('4', 10), row('5', 20)])
    assert r['queryStatus'] == 'no_data' and r['instance']['pid'] == ''
