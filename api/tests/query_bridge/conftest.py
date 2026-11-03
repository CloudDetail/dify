"""真实 Dify 查询实现 -> Go HTTP/Provider -> 本地 COS/Backend fixture。"""

import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
import requests

START = 1_791_763_200_000_000
END = START + 120_000_000
SERVICE = "prod:v1::orders|ns|"
REPO = Path(os.environ.get("APO_DATAPLANE_REPO", Path(__file__).resolve().parents[4] / "apo-dataplane"))


@pytest.fixture(scope="session")
def bridge(tmp_path_factory):
    work = tmp_path_factory.mktemp("query-bridge")
    state = SimpleNamespace(calls=[], violations=[], fault=None)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            parsed = urlparse(self.path)
            body = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            state.calls.append((parsed.path, None, body))
            if self.headers.get("x-iner-token"):
                state.violations.append("COS credential leaked to Backend proxy")
            if parsed.path != "/api/dataplane/instances":
                state.violations.append("unexpected GET: " + parsed.path)
            raw = json.dumps({"results": [{"podName": "orders-pod", "nodeName": "worker-1", "pid": 123}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            tenant = self.headers.get("tenantId")
            state.calls.append((self.path, tenant, body))
            backend = self.path.startswith("/api/")
            if self.headers.get("x-iner-token") != (None if backend else "bridge-test-token"):
                state.violations.append("authentication header leaked or missing: " + self.path)
            if not backend and tenant not in ("tenant-a", "tenant-b"):
                state.violations.append("tenant missing: " + self.path)
            fault = state.fault
            if fault and (fault[0] == "*" or self.path.endswith(fault[0])):
                status, value = fault[1:]
            else:
                status, value = 200, self.payload(body, tenant)
            raw = value.encode() if isinstance(value, str) else json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def payload(self, b, tenant):
            path = self.path
            data = None
            if path.endswith("/service/list"):
                # 故意短页：若调用方用 len(items) < pageSize 提前终止，会漏第二页。
                idx = b["pageIndex"]
                data = {"totalCount": 2, "items": [{"serviceId": tenant + ("-orders" if idx == 1 else "-db"),
                    "serviceName": SERVICE if idx == 1 else "db", "env": "prod"}]}
            elif path.endswith("/metrics/query_range"):
                data = {"result": [{"queryName": "A", "series": [{"labels": {
                    "tenant": tenant, "k8s_pod_name": "orders-pod", "k8s_namespace_name": "ns",
                    "k8s_node_name": "worker-1"},
                    "values": [{"timestamp": b["start"], "value": "0"},
                               {"timestamp": b["end"], "value": "12.5"}]}]}]}
            elif path.endswith("/metric/detail"):
                name, v = b["name"], b["variables"]
                if "service_instance" in name:
                    if v.get("serviceInstanceName") != "instance@10.0.0.1" or v.get("entityId"):
                        state.violations.append("instance identity overwritten: " + repr(v))
                if v.get("serviceName") != SERVICE:
                    state.violations.append("service identity lost: " + repr(v))
                value = 250 if "fail_rate" in name else 120 if "cpm" in name else 42
                # 固定两分钟窗口、三点含零和极值，用于独立检查转换。
                data = {"simple": value, "items": {"values": [0, value, value * 2]}}
            elif path.endswith("/topology/detail"):
                if set(b.get("serviceIds", [])) != {tenant + "-orders", tenant + "-db"}:
                    state.violations.append("topology lost catalogue page/tenant")
                data = {"nodes": [{"id": tenant + "-orders", "name": SERVICE, "type": "service"},
                    {"id": tenant + "-db", "name": "db", "type": "service"}],
                    "calls": [{"source": tenant + "-orders", "target": tenant + "-db"}]}
            elif path.endswith("/traces"):
                data = {"totalCount": 1, "items": [{"traceId": tenant + "-trace"}]}
            elif path.endswith("/span/tree"):
                trace = b["traceId"]
                data = {"traceId": trace, "segmentId": "seg-a", "spanId": 0, "parentSpanId": -1,
                    "serviceCode": SERVICE, "serviceInstanceName": "instance@10.0.0.1",
                    "startTime": START // 1000 + 100, "endTime": START // 1000 + 142,
                    "endpointName": "GET /orders", "type": "Entry", "isError": True,
                    "tags": [{"key": "http.status_code", "value": "500"}],
                    "child": [{"traceId": trace, "segmentId": "seg-b", "spanId": 0, "parentSpanId": -1,
                        "refs": [{"traceId": trace, "parentSegmentId": "seg-a", "parentSpanId": 0,
                                  "type": "CROSS_PROCESS"}], "serviceCode": "db", "startTime": START // 1000 + 102,
                        "endTime": START // 1000 + 120, "endpointName": "SELECT", "type": "Entry"}]}
            elif path.endswith("/log/list"):
                if b.get("serviceId") != tenant + "-orders":
                    state.violations.append("log service id lost: " + repr(b))
                size, page = b["pageSize"], b["pageIndex"]
                data = {"totalCount": 105, "items": [{"id": str(i), "serviceName": SERVICE,
                    "timestamp": START // 1000 + 105 - i, "content": "timeout-" + str(i),
                    "traceId": tenant + "-trace", "tags": [{"key": "level", "value": "ERROR"}]}
                    for i in range((page - 1) * size, min(page * size, 105))]}
            elif path == "/api/metric/query":
                return {"result": {"title": b["metricName"], "unit": "ns", "timeseries": [{
                    "legend": "orders-pod", "legendFormat": "{{pod}}", "labels": {"pod": "orders-pod",
                    "pid": "123", "node_name": "orders"}, "chart": {"chartData": {str(b["startTime"]): 12.5}}}]}}
            elif path == "/api/dataplane/servicename":
                return {"result": SERVICE}
            else:
                state.violations.append("unexpected endpoint: " + path)
                return {"code": 404, "msg": "unexpected fixture endpoint"}
            return {"code": "200" if path.endswith("/service/list") else 200, "data": data}

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    process = None
    try:
        binary = work / "dataplane.test"
        build = subprocess.run(["go", "test", "-c", "-o", str(binary), "./pkg/httpserver"], cwd=REPO,
                               capture_output=True, text=True, timeout=180)
        assert build.returncode == 0, build.stdout + build.stderr
        env = {**os.environ, "DIFY_BRIDGE_COS_URL": f"http://127.0.0.1:{server.server_port}",
               "DIFY_BRIDGE_READY_FILE": str(work / "ready"), "DATAPLANE_CONFIG": str(REPO / "config/dataplane.yml")}
        with (work / "dataplane.log").open("w") as log:
            process = subprocess.Popen([str(binary), "-test.run=^TestDifyQueryBridge$", "-test.timeout=180s"],
                cwd=REPO, env=env, stdin=subprocess.PIPE, stdout=log, stderr=log)
            deadline = time.monotonic() + 30
            while not (work / "ready").exists():
                assert process.poll() is None, (work / "dataplane.log").read_text()
                assert time.monotonic() < deadline, "dataplane readiness timeout"
                time.sleep(0.05)
            state.url = (work / "ready").read_text()
            catalog_response = requests.get(state.url + "/datasource/queryMetricList", timeout=10)
            catalog_response.raise_for_status()
            state.catalog = {e["metric"]: e for e in catalog_response.json()["data"]}
            yield state
            process.stdin.close()
            assert process.wait(timeout=15) == 0, (work / "dataplane.log").read_text()
    finally:
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


@pytest.fixture(autouse=True)
def configure(bridge, monkeypatch):
    from configs import dify_config

    bridge.calls.clear()
    bridge.violations.clear()
    bridge.fault = None
    bridge.requests = []
    send = requests.Session.send

    def record_send(session, request, **kwargs):
        # 仅记录已序列化的请求；原 transport 仍真实发送 HTTP，响应不替换。
        if request.url.startswith(bridge.url + "/datasource/") and request.body:
            bridge.requests.append(json.loads(request.body))
        return send(session, request, **kwargs)

    monkeypatch.setattr(requests.Session, "send", record_send)
    monkeypatch.setattr(dify_config, "DATA_SOURCE", "dataplane")
    monkeypatch.setattr(dify_config, "DATAPLANE_URL", bridge.url)
    monkeypatch.setattr(dify_config, "APO_BACKEND_URL", "http://127.0.0.1:1")
    yield
    assert not bridge.violations, bridge.violations
