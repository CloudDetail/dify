"""不替换 requests、BuiltinTool、dataplane handler 或 COS Provider。"""

import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import requests
import yaml
from conftest import END, REPO, SERVICE, START
from workflow_scope import TOOL_NODES

from core.tools.builtin_tool.providers import data_source

TOOLS = Path(__file__).resolve().parents[2] / "core/tools/builtin_tool/providers/apo_select/tools"
NATIVE = json.loads((REPO / "pkg/datasource/cos/metrics.json").read_text())
EBPF = json.loads((REPO / "pkg/datasource/cos/ebpf_metrics.json").read_text())


def invoke(name, **params):
    module = importlib.import_module("core.tools.builtin_tool.providers.apo_select.tools." + name)
    cls = next(c for c in vars(module).values() if isinstance(c, type) and c.__module__ == module.__name__
               and hasattr(c, "_invoke"))
    return json.loads(next(cls.__new__(cls)._invoke("test-user", {
        "tenantId": "tenant-a", "providerId": 0, "startTime": START, "endTime": END, **params})).message.text)


def metric(name, labels=None, tenant="tenant-a"):
    return data_source.query_metric(name, START, END, 60_000_000, labels=labels, tenant_id=tenant)


def post(bridge, endpoint, **params):
    response = requests.post(bridge.url + "/datasource/" + endpoint, json={"tenantId": "tenant-a",
        "providerId": 0, "startTime": START, "endTime": END, **params}, timeout=10)
    response.raise_for_status()
    payload = response.json()
    assert payload["success"] is True, payload
    assert not any(p.get("error") for p in payload.get("data", []) if isinstance(p, dict)), payload
    return payload["data"]


@pytest.mark.parametrize("entry", NATIVE, ids=lambda e: e["metric"])
def test_all_108_native_metrics(bridge, entry):
    labels = dict.fromkeys(entry["params"], 'orders"\\x')
    result = metric(entry["metric"], labels)
    series = result.data["timeseries"]
    assert len(series) == 1, result
    assert result.unit == entry["unit"]
    assert series[0]["chart"]["chartData"] == {str(START): 0, str(END): 12.5}
    assert series[0]["labels"]["tenant"] == "tenant-a"
    path, tenant, b = bridge.calls[-1]
    assert path.endswith("/metrics/query_range") and tenant == "tenant-a"
    assert (b["start"], b["end"], b["step"]) == (START // 1000, END // 1000, 60)
    query = b["compositeQuery"]["promQueries"]["A"]["query"]
    assert query.startswith(entry["metric"])
    for key in labels:
        assert key + '="orders\\"\\\\x"' in query


@pytest.mark.parametrize("scope", ["service", "endpoint", "service_instance"])
@pytest.mark.parametrize("kind,value,unit", [("cpm", 120, "requests/min"),
    ("fail_rate", 0.025, "percentunit"), ("resp_time", 42, "ms")])
@pytest.mark.parametrize("mode", ["vector", "single"])
def test_all_red_types(bridge, scope, kind, value, unit, mode):
    labels = {"serviceName": SERVICE}
    if scope == "endpoint":
        labels["endpointName"] = "GET /orders"
    if scope == "service_instance":
        labels["serviceInstanceName"] = "instance@10.0.0.1"
    # 端点查询使用服务指标名加 endpointName，由 Provider 转为 COS endpoint_*。
    name_scope = "service" if scope == "endpoint" else scope
    result = metric(f"{mode}_{name_scope}_{kind}", labels)
    assert result.unit == unit, result
    chart = result.data["timeseries"][0]["chart"]
    if mode == "vector":
        assert chart["chartData"] == {str(START): 0, str(START + 60_000_000): value, str(END): value * 2}
        assert chart.get("value") is None
    else:
        assert chart == {"chartData": {}, "value": value}
    b = bridge.calls[-1][2]
    assert b["name"] == f"{mode}_{scope}_{kind}"
    assert (b["startTime"], b["endTime"]) == (START // 1000, END // 1000)


@pytest.mark.parametrize("entry", EBPF, ids=lambda e: e["metric"])
def test_ebpf_forwarding_without_cos_credentials(bridge, entry):
    labels = dict.fromkeys(entry["params"], "orders")
    labels.update(pod="orders-pod", pid="123")
    result = metric(entry["metric"], labels)
    assert result.data["timeseries"][0]["chart"]["chartData"] == {str(START): 12.5}
    assert result.unit == "ns"
    assert len(bridge.calls) == 1
    path, _, b = bridge.calls[0]
    assert path == "/api/metric/query" and b["metricName"] == entry["metric"]
    expected = dict(labels)
    if "node" in expected:
        expected["related_nodes"] = expected["node"]
    assert b["params"] == expected
    assert (b["startTime"], b["endTime"], b["step"]) == (START, END, 60_000_000)


def test_promql_directory_and_dedicated_red(bridge):
    services = post(bridge, "queryServiceList")
    assert SERVICE in json.dumps(services) and "tenant-a-db" in json.dumps(services)
    result = post(bridge, "queryPromQL", providerId=1,
                  query='sum(rate(requests_total{service="orders"}[5m]))', step=60_000_000)
    assert "12.5" in json.dumps(result)
    b = bridge.calls[-1][2]
    assert b["compositeQuery"]["promQueries"]["A"]["query"] == 'sum(rate(requests_total{service="orders"}[5m]))'
    result = invoke("dataplane_service_redcharts", service=SERVICE)
    assert [x["unit"] for x in result["data"]] == ["requests/min", "percentunit", "ms"]
    assert result["data"][1]["timeseries"][0]["chart"]["chartData"][str(END)] == 0.05
    value = post(bridge, "queryServiceRedValue", providerId=1, serviceName=SERVICE)
    assert value["errorRate"] == 0.025 and value["avgDurationMs"] == 42


@pytest.mark.parametrize("name", ["dataplane_traces", "dataplane_spans"])
def test_trace_and_span_cross_segment_identity(bridge, name):
    result = invoke(name, traceId="tenant-a-trace", limit=10, **({"service": "db"} if name == "dataplane_spans" else {}))
    assert not result.get("error") and result.get("data"), result
    data = result["data"]["data"]
    spans = data[0]["spans"] if name == "dataplane_traces" else data
    assert {s["spanId"] for s in spans} == ({"seg-a:0", "seg-b:0"} if name == "dataplane_traces" else {"seg-b:0"})
    child = next(s for s in spans if s["spanId"] == "seg-b:0")
    assert child["parentSpanId"] == "seg-a:0"
    assert child["duration"] == 18000 and child["traceId"] == "tenant-a-trace"
    assert child["startTime"] == START + 102_000


def test_error_span_candidates_and_filters(bridge):
    result = invoke("dataplane_spans", service=SERVICE, isError=True, operation="GET /orders",
                    minDuration=40000, maxDuration=50000, limit=1)
    assert not result.get("error") and result.get("data"), result
    assert len(result["data"]["data"]) == 1
    b = next(b for p, _, b in bridge.calls if p.endswith("/traces"))
    assert b["state"] == "ERROR" and b["queryOrder"] == "BY_DURATION"
    assert (b["startTime"], b["endTime"]) == (START // 1000, END // 1000)


def test_service_topology(bridge):
    result = invoke("dataplane_service_topology", service=SERVICE)
    assert result["data"]["children"][0]["service"] == "db", result


def test_log_filter_pagination_and_time(bridge):
    result = invoke("query_full_logs", query=f"serviceName='{SERVICE}' and level='ERROR'", pageSize=105)
    rows = result["data"]["logContents"]["contents"]
    assert len(rows) == 105 and len({r["tags"]["id"] for r in rows}) == 105
    assert rows[0]["body"] == "timeout-0" and rows[-1]["body"] == "timeout-104"
    bodies = [b for p, _, b in bridge.calls if p.endswith("/log/list")]
    assert [b["pageIndex"] for b in bodies] == [1, 2]
    assert all(b["tags"] == ["level=ERROR"] and b["startTime"] == START // 1000 for b in bodies)


def test_same_service_concurrent_tenants(bridge):
    def run(tenant):
        return metric("k8s_node_uptime", {"k8s_node_name": "same-node"}, tenant)
    tenants = ["tenant-a", "tenant-b"] * 8
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, tenants))
    assert [r.data["timeseries"][0]["labels"]["tenant"] for r in results] == tenants


def test_workflow_instance_identity_and_existing_service(bridge):
    result = invoke("dataplane_service_instances", service=SERVICE)
    assert result["status"] == "ok" and result["source"] == "trace_samples"
    instance = result["data"][0]
    assert instance["instanceId"] == "instance@10.0.0.1"
    assert instance["identityStatus"] == "unresolved"
    assert instance["podName"] == instance["pid"] == ""
    assert all(not path.startswith("/api/dataplane") for path, _, _ in bridge.calls)
    before = len(bridge.calls)
    assert invoke("dataplane_instance_service_name", service=SERVICE)["data"] == SERVICE
    assert len(bridge.calls) == before


@pytest.mark.parametrize("status,payload", [(401, {}), (503, {}), (200, "bad json"),
    (200, {"code": 500, "msg": "COS failed"}), (200, {"code": 200, "data": None})])
@pytest.mark.parametrize("kind", ["metric", "trace", "topology", "log", "red"])
def test_upstream_failure_never_becomes_empty_success(bridge, status, payload, kind):
    bridge.fault = ("*", status, payload)
    if kind == "metric":
        result = metric("k8s_node_uptime").data
        assert result.get("status") == "error" or result.get("error"), result
    elif kind == "trace":
        result = invoke("dataplane_traces", traceId="tenant-a-trace")
        assert result.get("error") or result.get("status") == "error", result
    elif kind == "topology":
        result = invoke("dataplane_service_topology", service=SERVICE)
        assert result.get("error") or result.get("status") == "error", result
    elif kind == "log":
        result = invoke("query_full_logs", query=f"serviceName='{SERVICE}'")
        assert result["status"] == "error" and result["queryGaps"]
    else:
        assert invoke("dataplane_service_redcharts", service=SERVICE).get("error")


def test_empty_and_invalid_scope(bridge):
    bridge.fault = ("/metrics/query_range", 200, {"code": 200, "data": {"result": []}})
    result = metric("k8s_node_uptime")
    assert result.data["timeseries"] == [] and result.data.get("status") != "error"
    before = len(bridge.calls)
    result = metric("k8s_node_uptime", tenant="").data
    assert result.get("status") == "error" or result.get("error"), result
    assert len(bridge.calls) == before


def metric_tools():
    return [p.stem for p in sorted(TOOLS.glob("*.py"))
            if p.stem in TOOL_NODES and p.stem != "dataplane_instance_evidence" and p.with_suffix(".yaml").exists()
            and ("query_metric(" in p.read_text() or "query_legacy_metric(" in p.read_text()
                 or "ProcessResourceMetricTool)" in p.read_text())]


@pytest.mark.parametrize("name", metric_tools())
def test_actual_metric_tool_entries(bridge, name, record_property):
    params = {p["name"]: False if p["type"] == "boolean" else 1 if p["type"] == "number" else "orders"
              for p in yaml.safe_load((TOOLS / f"{name}.yaml").read_text())["parameters"]}
    params.update(tenantId="tenant-a", startTime=START, endTime=END, providerId=0,
                  pid="123", node="orders", nodeName="orders", service_name=SERVICE, service=SERVICE,
                  content_key=".*", type="cpu")
    result = invoke(name, **params)
    assert result["type"] == "metric", result
    assert bridge.requests, (name, result)
    assert all(r["startTime"] < r["endTime"] for r in bridge.requests), bridge.requests
    queried = [r["metric"] for r in bridge.requests]
    record_property("metrics", json.dumps(queried, ensure_ascii=False))
    record_property("upstream_calls", len(bridge.calls))
    if bridge.calls:
        if name in ("service_last_seen", "service_process_count"):
            assert result["data"] not in (None, ""), result
        else:
            assert result["data"]["timeseries"], result
    else:
        # 必须逐个核对目录，不将能力未接入标记为有数据查询通过。
        assert all(m not in bridge.catalog or not bridge.catalog[m]["supported"] for m in queried), (queried, result)
        record_property("capability", "unsupported")
        assert result["data"]["timeseries"] == []
