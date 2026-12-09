# 仓库逐文件导览

本页以当前 Git 跟踪的项目文件为准。运行时生成的 `.venv`、`.commercepilot`、IDE 状态和缓存由本机保存。安装和使用步骤见[中文版 README](../README.zh-CN.md)。

## 沿业务路径读代码

- **直接试算大促。** CLI 的 `campaign` 命令由 [运营 CLI](../src/commercepilot/retail/__main__.py) 接收，[campaign.py](../src/commercepilot/retail/campaign.py) 在只读事务中加载活动快照，[decision.py](../src/commercepilot/retail/decision.py) 搜索候选，[simulation.py](../src/commercepilot/retail/simulation.py) 计算各情景的结果，[validation.py](../src/commercepilot/retail/validation.py) 复核选中提案。先用[四 SKU 手算案例](learning/04-campaign-decision.md)核对价格、数量和补贴。
- **追踪 Agent 取证。** `ask --agent multi` 由 [agent.py](../src/commercepilot/retail/agent.py) 解析意图，[harness.py](../src/commercepilot/retail/harness.py) 限制每个阶段的工具。[specialist.py](../src/commercepilot/retail/specialist.py) 执行按需研究，[MCP 服务](../src/commercepilot/retail/mcp_server.py) 提供经营事实和知识证据。活动金额和库存结果仍由同一个决策引擎计算。
- **追踪动态修订。** [FastAPI](../src/commercepilot/retail/api.py) 的会话消息接口进入 [workflow.py](../src/commercepilot/retail/workflow.py)。降低预算会产生新版本，旧草稿随版本作废。[workflow_reports.py](../src/commercepilot/retail/workflow_reports.py) 按依赖指纹复用有效报告。恢复会话和人工确认的步骤见[持久工作流笔记](learning/06-persistent-revision.md)。
- **追踪评测闭环。** [评测 CLI](../src/commercepilot/eval_hub/runner.py) 加载 JSONL 用例，[experiment.py](../src/commercepilot/eval_hub/experiment.py) 安排隔离试验，[worker.py](../src/commercepilot/eval_hub/worker.py) 执行业务场景，[evaluators.py](../src/commercepilot/eval_hub/evaluators.py) 独立核对预期结果。[评测笔记](learning/09-data-eval-hub.md)记录了真实失败的建案、修复和重跑。

## 按目录查文件

### 仓库根目录

目录 `./`。

| 文件 | 用途 |
| --- | --- |
| [`.env.example`](../.env.example) | 记录数据库、模型、向量检索和模型费用的环境变量模板。 |
| [`.gitignore`](../.gitignore) | 忽略凭据文件、IDE 状态、虚拟环境、缓存、本地数据库和生成报告。 |
| [`.python-version`](../.python-version) | 为 uv 等工具指定 Python 3.12。 |
| [`AGENTS.md`](../AGENTS.md) | 仓库协作约定、验收命令和模拟业务边界。 |
| [`LICENSE`](../LICENSE) | Apache 2.0 的完整许可证。 |
| [`PROJECT_SPEC.md`](../PROJECT_SPEC.md) | V4.1 产品需求、算法口径和规划阶段的目录。 |
| [`README.md`](../README.md) | 英文使用说明、启动步骤、Golden Demo 和验收入口。 |
| [`README.zh-CN.md`](../README.zh-CN.md) | 中文使用手册，含促销试算、预算修订、人工确认和评测命令。 |
| [`SECURITY.md`](../SECURITY.md) | 安全问题报告方式与本机演示的部署边界。 |
| [`pyproject.toml`](../pyproject.toml) | 项目元数据、依赖范围以及 pytest 和 Ruff 的配置。 |
| [`uv.lock`](../uv.lock) | 锁定项目与开发依赖的版本，供 uv sync --locked 安装。 |

### 应用包入口

目录 `src/commercepilot/`。

| 文件 | 用途 |
| --- | --- |
| [`__init__.py`](../src/commercepilot/__init__.py) | 声明 CommercePilot Python 包。 |
| [`__main__.py`](../src/commercepilot/__main__.py) | 把 python -m commercepilot 转发到运营 CLI 的 main()。 |

### 运营后端

目录 `src/commercepilot/retail/`。

| 文件 | 用途 |
| --- | --- |
| [`__init__.py`](../src/commercepilot/retail/__init__.py) | 声明运营与促销应用包。 |
| [`__main__.py`](../src/commercepilot/retail/__main__.py) | 定义迁移、导入、经营查询、大促、MCP 自检和检索评测等 CLI 子命令。 |
| [`api.py`](../src/commercepilot/retail/api.py) | 组装 FastAPI、网页资源和运营接口，处理会话鉴权及业务异常转换。 |
| [`agent.py`](../src/commercepilot/retail/agent.py) | 解析中文意图，通过 LangChain 或 Deep Agents 调用工具，返回业务结果与轨迹。 |
| [`campaign.py`](../src/commercepilot/retail/campaign.py) | 在只读事务中加载活动快照、政策和需求参数，调用决策引擎并记录运行。 |
| [`database.py`](../src/commercepilot/retail/database.py) | 管理 PostgreSQL 连接、迁移、LangGraph 存储、样本导入和运行事件。 |
| [`decision.py`](../src/commercepilot/retail/decision.py) | 生成折扣和优惠额度候选，用确定性束搜索比较增长、均衡和利润策略。 |
| [`decision_models.py`](../src/commercepilot/retail/decision_models.py) | 定义活动请求、政策、商品快照、需求参数、优惠和提案的数据结构。 |
| [`delegation.py`](../src/commercepilot/retail/delegation.py) | 跟踪待分派、运行中和已返回的研究任务，管理并发槽位和研究范围。 |
| [`fixtures.py`](../src/commercepilot/retail/fixtures.py) | 用固定随机种子生成订单、商品和库存等模拟数据，读取样本文档并计算内容指纹。 |
| [`harness.py`](../src/commercepilot/retail/harness.py) | 构造 Deep Agents 运行环境，按阶段限制工具、虚拟文件、调用次数、token 和费用。 |
| [`harness_compare.py`](../src/commercepilot/retail/harness_compare.py) | 用同一组经营与大促用例对照三种 Agent 模式、决策数值和研究用量。 |
| [`knowledge.py`](../src/commercepilot/retail/knowledge.py) | 切分并索引文档，通过 pgvector 与全文检索取证，融合排名并检查政策冲突。 |
| [`mcp_client.py`](../src/commercepilot/retail/mcp_client.py) | 通过 stdio 启动 MCP 子进程、发现和调用工具、记录调用结果与错误。 |
| [`mcp_server.py`](../src/commercepilot/retail/mcp_server.py) | 按角色暴露受限的经营查询、检索、优化和复盘工具，以及资源和提示模板。 |
| [`metrics.py`](../src/commercepilot/retail/metrics.py) | 按上海业务日历查询成交、库存、流量与竞品，计算销量趋势、毛利和积压标记。 |
| [`model_usage.py`](../src/commercepilot/retail/model_usage.py) | 通过模型回调汇总当前进程收到的 token 回执，单独记录缺少用量的调用。 |
| [`operations.py`](../src/commercepilot/retail/operations.py) | 将经营指标与常规直降封装为 CLI/API 可调用的操作，并附运行轨迹。 |
| [`pricing.py`](../src/commercepilot/retail/pricing.py) | 用整数分和基点计算折后价、单件补贴以及统一的取整结果。 |
| [`promotions.py`](../src/commercepilot/retail/promotions.py) | 按活动期限、政策、毛利、安全库存和补贴限制为积压 SKU 分配直降额度。 |
| [`rag_eval.py`](../src/commercepilot/retail/rag_eval.py) | 对照密集向量与混合检索，计算召回率、排名、引用和无答案表现。 |
| [`reconciliation.py`](../src/commercepilot/retail/reconciliation.py) | 把决策引擎识别的跟价与缺货冲突关联到市场和供应链证据。 |
| [`research_contracts.py`](../src/commercepilot/retail/research_contracts.py) | 定义专业角色、允许使用的查询工具、委托条件和结构化研究报告。 |
| [`review.py`](../src/commercepilot/retail/review.py) | 用固定种子的逐日需求变化重放计划，比较预计和模拟实际经营数据。 |
| [`simulation.py`](../src/commercepilot/retail/simulation.py) | 逐日模拟原价和优惠需求、库存、成交、补贴和毛利，汇总三种情景。 |
| [`specialist.py`](../src/commercepilot/retail/specialist.py) | 构造经营、市场和供应链研究角色，处理查证、报告提交和超时降级。 |
| [`validation.py`](../src/commercepilot/retail/validation.py) | 核对提案版本、政策与额度，重跑情景检查预算、毛利、库存和缺货风险。 |
| [`workflow.py`](../src/commercepilot/retail/workflow.py) | 运行持久化 LangGraph 图，冻结会话快照、处理修订、调用 Agent 并等待人工确认。 |
| [`workflow_models.py`](../src/commercepilot/retail/workflow_models.py) | 定义会话消息、需求修订、确认请求、记忆偏好和反馈的接口结构。 |
| [`workflow_reports.py`](../src/commercepilot/retail/workflow_reports.py) | 计算研究依赖指纹，按会话匹配历史报告，记录复用或新快照关联。 |
| [`workflow_storage.py`](../src/commercepilot/retail/workflow_storage.py) | 读写会话、运行、产物和反馈，管理 owner 权限、会话锁与长期偏好。 |

### 研究与促销技能

目录 `src/commercepilot/retail/skills/`。

| 文件 | 用途 |
| --- | --- |
| [`market-research/SKILL.md`](../src/commercepilot/retail/skills/market-research/SKILL.md) | 市场角色的取证规则，说明竞品可比性、时效和跟价建议的证据要求。 |
| [`promotion-planning/SKILL.md`](../src/commercepilot/retail/skills/promotion-planning/SKILL.md) | 主 Agent 的大促规划技能，规定活动历史、政策取证和方案解释流程。 |
| [`sales-analysis/SKILL.md`](../src/commercepilot/retail/skills/sales-analysis/SKILL.md) | 经营角色使用的销售窗口、成交量、收入和毛利分析指南。 |
| [`supply-analysis/SKILL.md`](../src/commercepilot/retail/skills/supply-analysis/SKILL.md) | 供应角色使用的库存、在途、安全库存和缺货风险指南。 |

### 运营工作台

目录 `src/commercepilot/retail/web/`。

| 文件 | 用途 |
| --- | --- |
| [`index.html`](../src/commercepilot/retail/web/index.html) | 组织经营总览、运营问答和直降试算三个页面区域。 |
| [`operations.css`](../src/commercepilot/retail/web/operations.css) | 定义工作台视觉样式、状态反馈和窄屏布局。 |
| [`operations.js`](../src/commercepilot/retail/web/operations.js) | 调用运营 API，处理筛选、问答、表单和图表渲染。 |
| [`quality.js`](../src/commercepilot/retail/web/quality.js) | 呈现运行筛选、反馈、评测报告、逐题对照、Trace 与 Bad Case 跳转。 |

### 评测与失败回归

目录 `src/commercepilot/eval_hub/`。

| 文件 | 用途 |
| --- | --- |
| [`__init__.py`](../src/commercepilot/eval_hub/__init__.py) | 声明独立评测工具包。 |
| [`dataset.py`](../src/commercepilot/eval_hub/dataset.py) | 定义 JSONL 用例格式，校验导入内容和跨集合重复，冻结版本及哈希。 |
| [`evaluators.py`](../src/commercepilot/eval_hub/evaluators.py) | 用独立 SQL 和规则检查销量、金额、约束、情景、证据与研究质量。 |
| [`experiment.py`](../src/commercepilot/eval_hub/experiment.py) | 建立隔离评测环境，控制预算、超时和子进程，保存逐次结果并对照报告。 |
| [`repository.py`](../src/commercepilot/eval_hub/repository.py) | 持久化 Bad Case 审核状态，读取评测报告和跨组件运行事件。 |
| [`review.py`](../src/commercepilot/eval_hub/review.py) | 检查独立评测库的只读身份，查询评测摘要、用例输入、回归记录和关联 Trace。 |
| [`runner.py`](../src/commercepilot/eval_hub/runner.py) | 提供评测 CLI，支持导入、运行、指定用例重跑、报告导出和 Bad Case 审核。 |
| [`worker.py`](../src/commercepilot/eval_hub/worker.py) | 执行单次评测，创建独立会话并收集工作流、检索或权限检查的结果。 |

### 原生数据库脚本

目录 `scripts/`。

| 文件 | 用途 |
| --- | --- |
| [`retail-db.sh`](../scripts/retail-db.sh) | 创建、启动、查看或停止仓库专用的 PostgreSQL 实例，使用私有 Unix socket。 |

### 数据库迁移

目录 `migrations/retail/`。

| 文件 | 用途 |
| --- | --- |
| [`001_bootstrap.sql`](../migrations/retail/001_bootstrap.sql) | 启用 pgvector，创建业务、应用、轨迹和隔离评测 schema，配置应用数据库角色。 |
| [`002_knowledge_index.sql`](../migrations/retail/002_knowledge_index.sql) | 创建知识分块、向量和全文索引的存储表及读取权限。 |
| [`003_workflow.sql`](../migrations/retail/003_workflow.sql) | 创建本地会话、工作流线程、运行产物、研究报告和提案表。 |
| [`004_data_eval_hub.sql`](../migrations/retail/004_data_eval_hub.sql) | 为轨迹补充关联字段，新增反馈、版本化数据集、评测结果及 Bad Case 表。 |
| [`005_quality_workbench.sql`](../migrations/retail/005_quality_workbench.sql) | 开放会话反馈读取，引入独立评测审核角色和只读视图。 |

### 模拟数据样本

目录 `fixtures/retail/`。

| 文件 | 用途 |
| --- | --- |
| [`golden_small.json`](../fixtures/retail/golden_small.json) | 四 SKU 手算样本，供模拟和决策引擎测试对照。 |

### 知识库原文

目录 `fixtures/retail/knowledge/`。

| 文件 | 用途 |
| --- | --- |
| [`business__comparison.md`](../fixtures/retail/knowledge/business__comparison.md) | 销售对比使用的两个等长历史窗口。 |
| [`business__completed.md`](../fixtures/retail/knowledge/business__completed.md) | 只统计已完成订单的成交口径。 |
| [`business__conversion.md`](../fixtures/retail/knowledge/business__conversion.md) | 流量与成交的渠道转化率口径。 |
| [`business__metric-evidence.md`](../fixtures/retail/knowledge/business__metric-evidence.md) | 经营指标回答所需的查询证据。 |
| [`business__replay.md`](../fixtures/retail/knowledge/business__replay.md) | 模拟复盘的计划值、执行值和增量解释。 |
| [`market__comparability.md`](../fixtures/retail/knowledge/market__comparability.md) | 按型号、规格和时效判断竞品报价是否可比。 |
| [`market__data-source.md`](../fixtures/retail/knowledge/market__data-source.md) | 合成市场快照的来源与用途。 |
| [`market__price-index.md`](../fixtures/retail/knowledge/market__price-index.md) | 计算与解读相对竞品的价格指数。 |
| [`market__uncertainty.md`](../fixtures/retail/knowledge/market__uncertainty.md) | 说明价格跟随的风险和证据限制。 |
| [`marketing__past-campaign.md`](../fixtures/retail/knowledge/marketing__past-campaign.md) | 读取和解释历史活动结果。 |
| [`marketing__policies.md`](../fixtures/retail/knowledge/marketing__policies.md) | 说明营销政策来源、版本和权威规则。 |
| [`marketing__portfolio-margin.md`](../fixtures/retail/knowledge/marketing__portfolio-margin.md) | 计算纳入原价和优惠成交的组合毛利率。 |
| [`marketing__single-sku.md`](../fixtures/retail/knowledge/marketing__single-sku.md) | 说明单品直降和名额边界。 |
| [`marketing__subsidy.md`](../fixtures/retail/knowledge/marketing__subsidy.md) | 解释满额兑换时的促销补贴预算。 |
| [`marketing__window.md`](../fixtures/retail/knowledge/marketing__window.md) | 定义活动起止日期及适用期限。 |
| [`supply__inbound.md`](../fixtures/retail/knowledge/supply__inbound.md) | 说明在途到货在促销规划中的处理。 |
| [`supply__inventory-days.md`](../fixtures/retail/knowledge/supply__inventory-days.md) | 计算库存覆盖天数及零销量情形。 |
| [`supply__safety-stock.md`](../fixtures/retail/knowledge/supply__safety-stock.md) | 解释预留安全库存与可促销数量。 |
| [`supply__stagnation.md`](../fixtures/retail/knowledge/supply__stagnation.md) | 描述销量下降、库存覆盖与积压候选的判定。 |
| [`supply__stockout.md`](../fixtures/retail/knowledge/supply__stockout.md) | 解释高需求情景和重点商品缺货限制。 |

### 评测数据集

目录 `datasets/`。

| 文件 | 用途 |
| --- | --- |
| [`dev/rag-v1.json`](../datasets/dev/rag-v1.json) | 早期检索专项评测，标注查询所需的文档与无答案示例。 |
| [`dev/v1.jsonl`](../datasets/dev/v1.jsonl) | 20 条开发用例，用于快速验证经营、促销、修订、检索和权限。 |
| [`holdout/v1.jsonl`](../datasets/holdout/v1.jsonl) | 40 条冻结留出用例，用于评估开发集之外的案例。 |
| [`regression/v1.jsonl`](../datasets/regression/v1.jsonl) | 已审核的回归用例，覆盖千分位预算修订的历史失败。 |

### 测试

目录 `tests/`。

| 文件 | 用途 |
| --- | --- |
| [`test_decision.py`](../tests/test_decision.py) | 验证金额取整、逐日模拟、硬约束及与小样本穷举的结果对照。 |
| [`test_harness.py`](../tests/test_harness.py) | 验证模型和工具预算、计划步骤及虚拟文件访问限制。 |
| [`test_operations_rules.py`](../tests/test_operations_rules.py) | 验证经营口径、直降规则与自然语言参数解析。 |
| [`test_retail_fixtures.py`](../tests/test_retail_fixtures.py) | 验证固定种子生成的数据及输入指纹。 |
| [`integration/test_retail_postgres.py`](../tests/integration/test_retail_postgres.py) | 在独立原生 PostgreSQL 上验证真实 SQL、API、MCP、修订、角色委托和评测闭环。 |

### 交付文档

目录 `docs/`。

| 文件 | 用途 |
| --- | --- |
| [`PROGRESS.md`](../docs/PROGRESS.md) | 记录里程碑与维护变更的实际命令、退出状态、实测结果和剩余事项。 |
| [`REPOSITORY_GUIDE.md`](../docs/REPOSITORY_GUIDE.md) | 本页，按当前项目路径说明每个仓库文件，并提供源码阅读路线。 |

### 架构决策记录

目录 `docs/adr/`。

| 文件 | 用途 |
| --- | --- |
| [`0003-retail-native-foundation.md`](../docs/adr/0003-retail-native-foundation.md) | 记录原生 PostgreSQL、固定种子和版本化快照的选型。 |
| [`0004-operating-metrics-and-discounts.md`](../docs/adr/0004-operating-metrics-and-discounts.md) | 记录经营指标、直降规则和工作台的设计。 |
| [`0005-campaign-decision-engine.md`](../docs/adr/0005-campaign-decision-engine.md) | 记录确定性大促模拟、约束检查和搜索方法。 |
| [`0006-mcp-rag-agent.md`](../docs/adr/0006-mcp-rag-agent.md) | 记录 stdio MCP、混合检索和单 Agent 的接入设计。 |
| [`0007-durable-retail-workflow.md`](../docs/adr/0007-durable-retail-workflow.md) | 记录工作流持久化、报告依赖复用与人工确认。 |
| [`0008-deep-single-harness.md`](../docs/adr/0008-deep-single-harness.md) | 记录 Deep Agents 单 Agent 的运行与限制设计。 |
| [`0009-native-specialist-delegation.md`](../docs/adr/0009-native-specialist-delegation.md) | 记录原生多 Agent 委托、角色权限和研究取舍。 |
| [`0010-isolated-data-eval-hub.md`](../docs/adr/0010-isolated-data-eval-hub.md) | 记录评测隔离、规则复核与失败回归的设计。 |
| [`0011-deepseek-model-usage.md`](../docs/adr/0011-deepseek-model-usage.md) | 说明 DeepSeek 工具调用兼容方式和工作台模型用量的采集范围。 |

### 学习与验收笔记

目录 `docs/learning/`。

| 文件 | 用途 |
| --- | --- |
| [`02-retail-native-snapshot.md`](../docs/learning/02-retail-native-snapshot.md) | 复现原生数据库搭建、样本导入和版本化快照读取。 |
| [`03-revenue-and-discount.md`](../docs/learning/03-revenue-and-discount.md) | 核对经营指标、直降补贴和参数解析边界。 |
| [`04-campaign-decision.md`](../docs/learning/04-campaign-decision.md) | 逐项手算四 SKU 方案，并对照三策略搜索结果。 |
| [`05-mcp-rag-baseline.md`](../docs/learning/05-mcp-rag-baseline.md) | 验证 MCP 资源和工具、混合检索与单 Agent 复盘。 |
| [`06-persistent-revision.md`](../docs/learning/06-persistent-revision.md) | 演示降低预算、排除 SKU、报告复用和重启后继续确认。 |
| [`07-deep-single-harness.md`](../docs/learning/07-deep-single-harness.md) | 检查 Deep Agents 单 Agent 的计划、技能、文件和调用限制。 |
| [`08-specialist-delegation.md`](../docs/learning/08-specialist-delegation.md) | 演示专业研究、最小权限、降级和证据复用。 |
| [`09-data-eval-hub.md`](../docs/learning/09-data-eval-hub.md) | 复现千分位预算修订的真实失败、修复和评测对照。 |
| [`10-clean-checkout-release.md`](../docs/learning/10-clean-checkout-release.md) | 记录干净检出、原生启动问题、硬件观察和开源交付验收。 |
