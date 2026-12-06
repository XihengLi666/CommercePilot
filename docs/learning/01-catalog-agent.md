# 单 Agent · 从问题到目录证据

浏览器把问题提交给 `POST /agent/ask`。FastAPI 调用 [ProcurementAgent](../../src/commercepilot/procurement_agent.py)，由 LangChain 在 `get_products` 和 `search_products` 中选择工具。工具拿到 [CatalogQuery](../../src/commercepilot/catalog_query.py) 的结构化约束，对公开目录做确定性匹配。

请求 `AI-001 的显存是多少？` 时，离线模式和 Qwen Plus 都调用 `get_products`，结果中有 AI-001 的 32 GB RAM 和 12 GB 显存。模型负责选择工具，页面显示的规格和价格取自返回的目录记录。

```bash
curl --noproxy '*' --fail http://127.0.0.1:8765/agent/ask \
  -H 'Content-Type: application/json' \
  -d '{"message":"AI-001 的显存是多少？"}'
uv run --locked pytest
```

在返回中查看 `mode`、`tool` 和 `products`，即可观察查询用了哪条路径。用“低于 2399 元的笔记本”重试会触发无匹配路径；用“采购 4 台设备，7 天到货”会收到单件目录查询的范围提示。
