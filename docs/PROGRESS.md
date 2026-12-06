# CommercePilot 交付进度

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
| M1 | 报价与校验规则、商品问答、LangChain 单采购 Agent 基线 | 简单查询和硬约束测试通过 |
| M2 | MCP 与混合检索 | 真实 MCP SDK 调用、证据引用、检索小评测 |
| M3 | LangGraph 编排、长短期记忆与压缩 | 多轮、跨会话、重启与隔离通过 |
| M4 | 两个独立供应商 Agent、私有存储与 A2A | 发现、报价、修订、幂等与超时降级通过 |
| M5 | Deep Agents、Research、Skills 与 Harness | Golden Demo 经真实协议走完询价、评估和确认 |
| M6 | Data Hub、Eval Hub | 50 条人工核对用例、真实实验与一个失败闭环 |
| M7 | 采购前端、文档、CI 与开源准备 | 干净环境启动、完整演示与可复现报告 |
