"""图中七种告警：执行真实分类/标签 Code 和节点参数绑定，再走工具 HTTP。"""
import json

import pytest
from conftest import END, START
from test_queries import invoke
from workflow_scope import GRAPHS, TOOL_FILES, code, parameters

ALERTS = [
    ("CPU高负载", "cpu高负载", "host_cpu_pressure"),
    ("CPU高IO Wait", "cpu高io wait", "host_cpu_iowait"),
    ("异常网络入吞吐量", "异常网络入吞吐量", "host_net_recv"),
    ("主机内存使用率持续10分钟超过90%", "主机内存使用率", "host_memory_pressure"),
    ("磁盘不足20%", "磁盘不足", "host_disk_used"),
    ("容器内存使用率超过80%", "容器内存使用率", "container_memory_usage_containerd_bytes"),
    ("容器CPU使用率超过80%", "容器cpu使用率", "container_cpu_usage_containerd"),
]


@pytest.mark.parametrize("alert,category,tool", ALERTS)
@pytest.mark.parametrize("history", [False, True], ids=["current", "history"])
def test_seven_alert_query_paths(bridge, alert, category, tool, history, record_property):
    graph = GRAPHS["告警有效性确认"]
    nodes = {n["id"]: n["data"] for n in graph["nodes"]}
    # 输入遵循 backend AlertAnalyzeWorkflowParams；COS 原始标签放在 raw_tags。
    event = {"tenantId": "tenant-a", "alertName": alert, "node": "worker-1", "nodeName": "worker-1",
             "instanceName": "worker-1", "raw_tags": {"k8s_node_name": "worker-1"}, "status": "firing"}
    if alert.startswith("容器"):
        event.update(pod="orders-pod", namespace="ns")
    extracted = code(nodes["1742806924635"], arg=json.dumps(event))
    assert extracted["tenantId"] == "tenant-a" and extracted["node"] == "worker-1"
    assert code(nodes["1750057744917"], alert_name=alert)["result"] == category
    case = next(c for c in nodes["1750058827536"]["cases"] if c["conditions"][0]["value"] == category)
    target = next(e["target"] for e in graph["edges"]
                  if e["source"] == "1750058827536" and e["sourceHandle"] == case["case_id"])
    assert TOOL_FILES[nodes[target]["tool_name"]] == tool
    if history:
        target = next(e["target"] for e in graph["edges"] if e["source"] == target
                      and nodes[e["target"]]["type"] == "tool")
    record_property("node_id", target)
    record_property("tool", tool)
    values = {("1742806924635", k): v for k, v in extracted.items()}
    values.update({("1741157526222", "startTime"): START, ("1741157526222", "endTime"): END,
                   ("1742433446760", "history_st"): START - 86_400_000_000})
    values.update({("1742433446760", k): v for k, v in code(nodes["1742433446760"], arg1=START, arg2=END).items()})
    result = invoke(tool, **parameters(nodes[target], values))
    assert len(bridge.requests) == 1
    request = bridge.requests[0]
    assert request["providerId"] == 0 and request["tenantId"] == "tenant-a"
    assert request["startTime"] == (START - 86_400_000_000 if history else START)
    assert "worker-1" in request["labels"].values() or "orders-pod" in request["labels"].values()
    record_property("metric", request["metric"])
    record_property("upstream_calls", len(bridge.calls))
    record_property("startTime", request["startTime"])
    record_property("endTime", request["endTime"])
    if tool in ("host_cpu_pressure", "host_memory_pressure"):
        pytest.xfail("COS 无 PSI 等价指标；不能用 CPU/内存使用率冒充压力，现场能力缺口保留")
    assert result["data"]["timeseries"], f"告警分类后工具没有查询到已准备的 COS 样本: {request} -> {result}"
    if history:
        assert request["endTime"] <= START, f"历史基线包含了当前告警窗口: {request}"


@pytest.mark.parametrize("name", ["file", "epoll"])
def test_resource_process_direction_has_query(bridge, name):
    # 资源分析四个实例方向节点实际使用 file/epoll，而不是其他未使用的类型。
    result = invoke("polaris_time_by_pid", type=name, node="orders", pid="123")
    assert bridge.requests and bridge.calls and result["data"]["timeseries"], result
    assert bridge.requests[0]["labels"] == {"node_name": "orders", "pid": "123"}


def test_resource_label_extraction_and_real_curve_consumption(bridge):
    nodes = {n["id"]: n["data"] for n in GRAPHS["资源告警分析"]["nodes"]}
    event = {"tenantId": "tenant-a", "node": "worker-1", "instanceName": "worker-1",
             "pod": "orders-pod", "namespace": "ns", "alertName": "容器CPU使用率超过80%"}
    extracted = code(nodes["1744959389144"], arg=json.dumps(event), nodeName="")
    assert extracted["nodeName"] == "worker-1" and extracted["pod"] == "orders-pod"
    result = invoke("container_cpu_usage_containerd", pod=extracted["pod"], namespace=extracted["namespace"])
    text = json.dumps(result)
    # COS 原标签经 Dify 别名补齐后，真实 Code 节点能够取得对象。
    assert code(nodes["1752741434678"], data_json=text)["node"] == "worker-1"
