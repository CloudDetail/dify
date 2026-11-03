# COS 与四个告警工作流的底层查询测试

不需要模型、数据库或测试环境密码。执行真实工具 `_invoke`、真实 Python HTTP、Go HTTP handler 与 COS Provider；只在外部 COS 和既有 Backend 查询边界使用本地响应服务。`requests.Session.send` 仅记录请求，仍调用原始 transport。

工作流范围：告警有效性确认、告警简单根因分析、可用性告警分析、资源告警分析。工具清单由 `workflow_scope.py` 从这四个 YAML 读取；不测试其他 Provider。知识检索、历史根因报告、LLM 推理及报告保存不属于本套底层 COS 查询测试。

```bash
cd /Users/misluyu/repos/dify/api
APO_DATAPLANE_REPO=/Users/misluyu/repos/apo-dataplane \
  .venv/bin/python -m pytest tests/query_bridge -q -o junit_family=xunit1
```

图中 7 类告警使用实际 YAML 的分类 Code、标签 Code、节点参数绑定与当前/历史工具调用。其余工具为独立调用验证，不声称完整 GraphEngine、模型或业务流程验收。模拟 COS 返回值不执行 PromQL 表达式；断言出站表达式、过滤、单位、时间转换、数值保留、分页及失败传播。

测试不把不支持的目录项当作有数据能力。`test_actual_metric_tool_entries` 的 `capability=unsupported` 属性只证明该边界；实际必需路径仍通过失败断言暴露缺口。失败测试是待修复问题清单，不使用 xfail 隐藏。

2026-10-12 已按用户确认保存独立源码副本，正式结果以电子云工作区 `部署准备/20261012-query-tests/测试报告.md` 为准。共享仓库仍有外部修改，直接运行上述命令可能与固定副本结果不同。
