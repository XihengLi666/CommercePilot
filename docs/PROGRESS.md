# CommercePilot 交付进度

## V4.1 M1 · 经营查询、直降试算和前端

- 当前应用统一使用 V4.1 业务，替换网页、API、CLI 和示例。移除历史采购原型的运行代码与旧 Docker 定义，原数据库数据保留。
- 成交、销售额、毛利、销量变化、库存覆盖、流量转化和竞品最低有效价来自原生 PostgreSQL。页面提供经营总览、运营问答和直降试算。
- 按最大兑换数量校验预算、单品毛利、活动期限、政策排除与安全库存。草稿返回快照、政策版本、金额及工具 trace。
- 隔离原生 PostgreSQL 验收的 `pytest -q` 退出 0，10 项通过。含独立 SQL 参考、折扣舍入、库存阈值、缺失竞品、毛利和预算边界、工具及权限。
- Qwen Plus 真实工具调用退出 0，查询键盘近 30 天经营指标，结果为 482 件；默认仍可用离线演示模型。
- 本机 Chrome 自动化验收退出 0，覆盖总览、类目与窗口切换、运营问答、直降排除和毛利阻断，并确认 390 px 界面无水平溢出以及旧 API 返回 404。旧采购容器已停用，旧 PostgreSQL 历史仍可读。
- 见 [设计记录](adr/0004-operating-metrics-and-discounts.md) 和 [学习笔记](learning/03-revenue-and-discount.md)。

## V4.1 M0 · 经营数据底座

- 已把项目规格同步为电商大促决策平台 V4.1。新版以原生 PostgreSQL、CLI 和只读 FastAPI 为第一条可运行路径。
- `business` 保存固定种子快照，`observability` 记录快照读取的 `run_id` 与起止事件。预留应用 schema，集成测试使用独立数据库和不可被应用身份读取的 `evaluation` schema。
- 截止日 `2026-10-31`。4 个类目、60 个 SKU、180 天、8,369 笔模拟订单、21,600 条流量聚合、3 家虚构竞品、24 次历史活动、20 份知识文档。另有独立的 [4-SKU Golden 输入](../fixtures/retail/golden_small.json)，供后续 M2 手算模拟。
- PostgreSQL 18.7、pgvector 0.8.7、Python 3.12.4，Apple Silicon macOS 原生运行。样本使用固定种子 `20261208`。详见 [ADR](adr/0003-retail-native-foundation.md) 和 [学习笔记](learning/02-retail-native-snapshot.md)。

| 验证 | 实际结果 |
| --- | --- |
| `uv sync --locked --offline --cache-dir /private/tmp/commercepilot-uv --python 3.12` | 退出 0，使用现有 Python 3.12 依赖锁 |
| `sh scripts/retail-db.sh start` | 退出 0，原生进程启动成功，监听私有 Unix socket |
| `python -m commercepilot migrate`、`seed`（两次）、`health`、`snapshot` | 均退出 0，两次 seed 的 SHA256 均为 `1d938affdc237d1aa322ab6b8a82f60d763f9c8ff401af74285267791d101189`；第二次 `inserted=false` |
| 配置隔离库 `COMMERCEPILOT_RETAIL_TEST_*_DSN` 后运行 `pytest -q` | 退出 0，21 项通过，包括原生数据库、应用权限、API 和当时保留的旧版回归 |
| `ruff check src tests`、`sh -n scripts/retail-db.sh`、`git diff --check` | 退出 0 |

实际 HTTP 验收确认`/health` 与 `/snapshots/current` 返回 200，快照已记录 run_id。本机总内存 8 GiB，验收时 macOS 报告系统可用内存比例 36%，swap 已用约 7.1 GiB。这是全机单次观察，包含其他进程，未测得应用峰值。

## V4.1 后续里程碑

| 阶段 | 待验收 |
| --- | --- |
| M2 | 确定性决策引擎、无促销基线、三策略与三情景、穷举参考 |
| M3 | 真实 MCP、RAG、单 Agent 大促与复盘 |
| M4 | LangGraph 持久状态、记忆、动态修订和人工确认 |
| M5 | 无子 Agent 的 Deep Agents Harness、Promotion Planning Skill |
| M6 | 经营分析、市场研究和供应链三个按需子 Agent、同快照研究和冲突处理 |
| M7 | Data Hub、Eval Hub、受控架构比较、Bad Case 回归 |
| M8 | 干净环境复现、CLI/可选界面、开源交付 |
