"""仅从用户指定的四个中文工作流提取工具；不扫描其他工作流。"""
from pathlib import Path

import yaml

API = Path(__file__).resolve().parents[2]
TOOLS = API / "core/tools/builtin_tool/providers/apo_select/tools"
WORKFLOWS = ("告警有效性确认", "告警简单根因分析", "可用性告警分析", "资源告警分析")
GRAPHS = {name: yaml.safe_load((API / f"init_data/workflows/zh/{name}.yml").read_text())["workflow"]["graph"]
          for name in WORKFLOWS}
TOOL_FILES = {yaml.safe_load(p.read_text())["identity"]["name"]: p.stem for p in TOOLS.glob("*.yaml")}
TOOL_NODES = {}
for name, graph in GRAPHS.items():
    for node in graph["nodes"]:
        data = node["data"]
        if data["type"] == "tool" and data.get("provider_id") == "apo_select":
            filename = TOOL_FILES[data["tool_name"]]
            TOOL_NODES.setdefault(filename, []).append((name, node["id"]))


def code(node, **inputs):
    namespace = {}
    exec(compile(node["code"], "workflow-code", "exec"), namespace)
    return namespace["main"](**inputs)


def parameters(node, values):
    import re

    result = {}
    for name, p in node["tool_parameters"].items():
        if p["type"] == "variable":
            result[name] = values[tuple(p["value"])]
        elif p["type"] == "mixed":
            result[name] = re.sub(r"\{\{#([^#]+)#\}\}", lambda m: str(values[tuple(m[1].split("."))]), p["value"] or "")
        else:
            result[name] = p["value"]
    return result
