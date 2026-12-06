# CommercePilot 交付进度

## 查询历史

- 工作台自动保存每条查询、回答和商品结果，支持重开、刷新恢复及删除整段对话。
- Compose 使用 PostgreSQL 的 `query_conversation`、`query_turn`，数据库更新通过启动迁移应用到已有卷。文件模式使用本地 SQLite 保存历史。
- 按浏览器 Cookie 隔离记录。重试同一请求保留同一条结果。历史记录与模型上下文仍分别处理，每条消息按当前输入独立查询。
- `pytest` 退出 0，15 项通过，覆盖重启、归属隔离、并发重试及删除。Chrome 与 PostgreSQL 联调验证了新建、切换、刷新、应用重启恢复和级联删除，退出 0。已在现有数据库卷上执行迁移，核对商品表仍有 30 个 SKU。

## 单 Agent 与采购工作台已交付

- LangChain `create_agent` 在一个图中选择商品筛选或 SKU 查询工具。页面可发送自然语言问题，查看目录结果、模拟参考价和型号规格。
- 默认规则模型支持离线演示。可配置 OpenAI 兼容模型，已用 Qwen Plus 的实际工具调用查到 AI-001 的 12 GB 显存。
- 单台预算、RAM、显存和 CUDA 条件在目录工具中执行。参考价来自公开合成样本，供应商的库存、交期和折扣仍在询价阶段处理。
- FastAPI 同源提供页面与 API，每条请求独立执行。
- 设计见 [ADR 0002](adr/0002-catalog-agent.md)，复现实验见 [单 Agent 学习笔记](learning/01-catalog-agent.md)。

| 验收 | 实际结果 |
| --- | --- |
| Pytest、Ruff、JavaScript 语法及锁文件检查 | 均退出 0，13 项测试通过 |
| `docker compose up -d --build --wait --wait-timeout 60` | 退出 0，应用和 PostgreSQL 均健康 |
| Chrome / Playwright 桌面操作 | 退出 0，预算示例显示 5 张商品卡片，重开后键盘提交 SKU 显示 1 张卡片 |
| Chrome / Playwright 390 px 宽度 | 退出 0，CUDA 配置示例显示 6 张商品卡片，页面无水平溢出和 JavaScript 异常 |
| Qwen Plus 实际调用 | 退出 0，`mode=model`，`tool=get_products`，显示 12 GB 显存 |

## M0 已完成 · 初始化与本地启动

- FastAPI 提供健康检查、合成目录和 Swagger UI。Compose 默认在 `127.0.0.1:8765` 发布服务，并使用 PostgreSQL 17 与 pgvector。
- 30 个 SKU、12 份中文模拟文档、两个独立供应商数据快照及 Golden Demo 请求已纳入工作区。公开目录以主键幂等导入，采购镜像仅包含公开样本。
- 本地 Python 3.12.4、容器 Python 3.12.16、uv 0.13.6、FastAPI 0.165.2、Psycopg 3.3.9、PostgreSQL 17.10、pgvector 0.8.2 已实际运行。
- 实现决策见 [ADR 0001](adr/0001-startup-and-storage.md)，复现实验与日志入口见 [启动学习笔记](learning/00-startup.md)。

### 实际验收记录

| 命令或检查 | 结果 |
| --- | --- |
| `uv lock --check --cache-dir /private/tmp/commercepilot-uv` | 退出 0，锁文件一致 |
| `uv run --locked --cache-dir /private/tmp/commercepilot-uv pytest` | 退出 0，5 项通过 |
| `uv run --locked --cache-dir /private/tmp/commercepilot-uv ruff check src tests` | 退出 0 |
| `uv run --locked --cache-dir /private/tmp/commercepilot-uv ruff format --check src tests` | 退出 0 |
| `docker compose config --quiet` | 退出 0 |
| `docker compose up -d --build --wait --wait-timeout 120` | 退出 0，API 与 PostgreSQL 均通过健康检查 |
| `docker compose restart app` 后执行 `docker compose up -d --wait --wait-timeout 30` | 两条命令均退出 0，HTTP 健康检查前后均返回 `{"status":"ok","storage":"postgres","products":30,"knowledge_documents":12}` |
| PostgreSQL 与容器核对 | 退出 0，确认扩展 0.8.2、采购账号无超级用户及目录 UPDATE 权限，采购镜像中无供应商目录 |
| HTTP 接口核对 | 退出 0，`/docs` 返回 200，`/openapi.json` 展示 CommercePilot，`AI-001` 返回 12 GB 显存 |

启动日志出现 `Application startup complete`，宿主机访问 `/health` 获得 HTTP 200。第一次检查发现 Docker daemon 处于关闭状态，启动 Docker Desktop 后完成了首次构建、数据导入及重启检查。

### 后续里程碑

| 阶段 | 待完成 | 完成门槛 |
| --- | --- | --- |
| M1 剩余 | 供应商报价结构、总价、可用数量、交期、有效期和版本校验 | 业务规则单测 |
| M2 | MCP 与混合检索 | 真实 MCP SDK 调用、证据引用、检索小评测 |
| M3 | LangGraph 编排、长短期记忆与压缩 | 多轮、跨会话、重启与隔离通过 |
| M4 | 两个独立供应商 Agent、私有存储与 A2A | 发现、报价、修订、幂等与超时降级通过 |
| M5 | Deep Agents、Research、Skills 与 Harness | Golden Demo 经真实协议走完询价、评估和确认 |
| M6 | Data Hub、Eval Hub | 50 条人工核对用例、真实实验与一个失败闭环 |
| M7 | 报价对比及确认、评测后台、SSE、文档、CI 与开源准备 | 干净环境启动、完整演示与可复现报告 |
