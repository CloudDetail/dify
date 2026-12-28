"""执行有效性工作流自身的代码节点，不复制判断实现。"""
import json
from pathlib import Path

import pytest
import yaml


@pytest.fixture(scope="module")
def run():
    path = Path(__file__).parents[3] / "init_data/workflows/zh/告警有效性确认.yml"
    nodes = yaml.safe_load(path.read_text())["workflow"]["graph"]["nodes"]
    ns = {}
    exec(next(n["data"]["code"] for n in nodes if n["id"] == "1744339618961"), ns)
    return lambda *items, complete=True: ns["main"]("svc", 1, 2, json.dumps({"data": items, "complete": complete}))


def metric(value, pid="42"):
    return {"data": {"timeseries": [{"labels": {"pid": pid, "tid_key": "123"},
                                     "chart": {"chartData": {"1": None, "2": value}}}]}}


def item():
    ebpf = {p: {k: metric(10) for k in ("net", "epoll", "cpu", "runq")} for p in ("current", "history")}
    ebpf["rtt"] = metric(0.01)
    return {"podName": "orders", "pid": "42", "ebpf": ebpf}


def test_sparse_pod_evidence_reports_findings_and_specific_gaps(run):
    i = item()
    i.update(pid="", containerPid="6")
    for p in ("current", "history"):
        i["ebpf"][p]["epoll"] = {"data": {"timeseries": []}}
    i["ebpf"]["rtt"] = {"error": "unsupported metric name: RTT"}
    result = run(i)
    assert result["abnormal"] == "unknown"
    for k in ("net", "cpu", "runq"):
        assert f"{k}：未达异常阈值（当前 1 条线程序列，可比 1 条" in result["conclusion"]
    assert "当前窗无样本、历史窗无样本" in result["conclusion"]
    assert "数据源不支持该指标" in result["conclusion"]
    i["ebpf"]["current"]["runq"] = metric(13)
    assert run(i)["abnormal"] == "false"


def test_missing_self_evidence_does_not_block_non_dependency_verdict(run):
    i = item()
    del i["ebpf"]["rtt"], i["ebpf"]["history"]["cpu"]
    assert run(i)["abnormal"] == "false"


@pytest.mark.parametrize("pid,value", [("42", 0.01), ("42", 0.1), ("1", 0.01), ("42", None)])
def test_positive_ignore_requires_valid_matching_rtt(run, pid, value):
    i = item()
    i["ebpf"]["current"]["net"] = metric(13)
    i["ebpf"]["rtt"] = metric(value, pid)
    expected = "unknown" if value is None or pid != "42" else "false" if value > 0.05 else "true"
    assert run(i)["abnormal"] == expected
    i.update(pid="", containerPid=pid)
    assert run(i)["abnormal"] == "unknown"


def test_nonmatching_history_and_null_points_are_not_normal(run):
    i = item()
    i["ebpf"]["current"]["net"] = metric(13)
    i["ebpf"]["history"]["cpu"] = metric(10, pid="99")
    assert run(i)["abnormal"] == "unknown"
    i["ebpf"]["history"]["cpu"] = metric(None)
    assert run(i)["abnormal"] == "unknown"


def test_service_rollup_is_conservative(run):
    i = item()
    i["ebpf"]["current"]["net"] = metric(13)
    unresolved = {"identityStatus": "unresolved"}
    assert run(i, complete=False)["abnormal"] == "unknown"
    assert run(i, unresolved)["abnormal"] == "unknown"
    assert run(i, unresolved, item())["abnormal"] == "false"
    assert run()["abnormal"] == "unknown"


@pytest.mark.parametrize('current,expected', [(4,'false'), (0,'true'), (None,'unknown')])
def test_latency_end_always_returns_trend_verdict(current, expected):
    graph = yaml.safe_load((Path(__file__).parents[3] / 'init_data/workflows/zh/告警有效性确认.yml').read_text())['workflow']['graph']
    nodes = {n['id']: n['data'] for n in graph['nodes']}
    ns = {}
    exec(nodes['1744599772545']['code'], ns)
    trend = ns['main'](json.dumps(metric(current)), json.dumps(metric(1)), 1, 2)
    assert trend['abnormal'] == expected
    branch = nodes['1744599891369']['cases'][0]['conditions'][0]
    assert branch['variable_selector'] == ['1744599772545', 'abnormal'] and branch['value'] == 'false'
    for end in ('1744343454355', '1744599930141'):
        outputs = {v['variable']:v['value_selector'] for v in nodes[end]['outputs']}
        assert outputs['text'] == ['1744599772545','abnormal']
        if end == '1744599930141':
            assert outputs['output'] == ['1744599772545','conclusion']
        else:
            assert outputs['output'] == ['1744627472534','output']
    formatter = nodes['1744627472534']
    assert {v['variable']:v['value_selector'] for v in formatter['variables']} == {
        'trend':['1744599772545','conclusion'], 'advice':['1744339618961','conclusion']}
    exec(formatter['code'],ns)
    report = ns['main'](trend['conclusion'], '无法归因')['output']
    assert report.startswith(trend['conclusion'].rstrip()) and report.endswith('无法归因')
