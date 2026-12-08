# M3 · MCP、混合检索与单 Agent 复盘

运行 [README 的 M3 命令](../../README.md) 可以独立观察协议和业务路径。协议探针依次发现工具、读取 `commercepilot://policy/retail-promotion`、渲染 `campaign_research` Prompt 及查询冻结销量。受限身份尝试读营销领域会返回 `FORBIDDEN`，错误时窗返回 `INVALID_ARGUMENT`，服务异常退出返回 `UNAVAILABLE`。[MCP 集成测试](../../tests/integration/test_retail_postgres.py)

索引存于 `app.knowledge_chunks`。中文用相邻两字分词，SKU 标识保持为一个词。准确性评测从独立的 11 条标注加载预期文档与无答案样例。MRR 和 Recall@5 只统计有标注文档的题，引用准确率以数据库中的文档 ID、版本、来源和日期回查。查询到的片段仅作为证据数据返回，即使片段里出现指令也不会触发工具调用。[标注集](../../datasets/dev/rag-v1.json) · [检索评测](../../src/commercepilot/retail/rag_eval.py)

大促 Agent 先通过 MCP 读取历史活动和政策证据，再调用决策引擎，输出三种策略及各自三情景。若解释资料含可识别且与结构化政策相冲突的显式条款，则返回 `needs_review`。复盘以同一快照和请求重建计划。固定重放需求使均衡策略的基准计划销售额为 1,424,005.24 元，模拟执行为 1,504,267.84 元，差额 80,262.60 元。相同输入反复重放得到相同的模拟明细。该差异来自模拟扰动。[复盘代码](../../src/commercepilot/retail/review.py)
