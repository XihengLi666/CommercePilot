# M5 · Deep Agents 单 Agent Harness

通过 [README 的示例](../../README.md) 跑大促和一个简单问题。大促响应的 `harness.events` 显示 `planning.updated`、`skill.loaded`、`file.offloaded` 和 `file.read`，MCP 调用见 `data.tool_spans`。`loaded_files` 包含版本化 Skill 和本次报告；`candidate_directions` 与 `planning_evidence_ids` 可用于说明建议方向。历史和政策输入来自同一个快照。

在简单经营问答的 `visible_tools` 中查看业务工具。简单任务不加载促销技能和大促报告。重新执行一条请求时，原生 `StateBackend` 从新文件域开始。越权文件和委托请求会在执行前拦截。故意把模型调用上限设为 1 可观察 `MODEL_CALL_LIMIT`，轨迹保留原生待办步骤且不会产生可确认提案。[Harness 测试](../../tests/test_harness.py) · [真实数据库集成测试](../../tests/integration/test_retail_postgres.py)

`harness-compare` 用同一冻结数据和预设问题，通过 M4 持久工作流比较两个模式。独立评分检查 SQL 销量、三策略三情景、预算、组合毛利、重点 SKU 缺货和校验结果。归一化后比较实际方案及数值。按案例分别查看模型调用、MCP 调用、token 和延迟。先运行离线模型对照，再按已配置的真实模型运行；测试和对照应使用各自的隔离数据库。[交付进度](../PROGRESS.md)
