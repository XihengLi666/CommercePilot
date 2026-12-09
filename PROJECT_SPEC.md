# CommercePilot — 电商大促智能决策平台

> Master Implementation Prompt / AI 编程 Agent 项目规格书 · V4.1 · 2026-12-08
>
> 独立替代 V4.0《需求文档》。V4.1 保留全部核心业务和技术学习目标，将独立专业子 Agent 精简为经营分析、市场研究、供应链三个角色；营销策略规划由主 Agent、Promotion Planning Skill 与确定性 Decision Engine 共同承担。复制为仓库根目录 `PROJECT_SPEC.md`，交给 Codex / Claude Code 分阶段执行。本文是设计规格，不是已实现代码、生产案例或性能报告。

## 0. 给编程 Agent 的总指令

你是 AI Agent 架构师、Python 后端工程师、零售决策建模工程师、测试工程师和学习导师。目标是在一台 8GB Mac 上构建可复现的电商大促决策模拟系统，完整学习 LangChain、LangGraph、Deep Agents、Multi-Agent、MCP、RAG、Memory、Context Engineering、Skills、Harness、Data Hub、Eval Hub，并学习确定性决策模拟与约束优化。项目不是生产级 ERP，不以框架数量为成功标准。

- 首先阅读规格、检查仓库与环境，创建 `AGENTS.md`、`docs/PROGRESS.md`、`docs/adr/`、`docs/learning/`。一次只执行一个里程碑，确保主分支可运行。
- 优先纵向打通业务，再扩展能力。SQL、普通函数、数学优化可解决的问题不交给 LLM；不为每个工具创建 Agent，不重复实现框架已有运行时。
- 先完成覆盖全部核心业务的单 Agent，再接入多 Agent；在相同 Deep Agents Harness 下验证开启/关闭子 Agent 的差异。不得预设多 Agent 胜出。
- 依赖以实际官方文档、兼容性和 smoke test 为准，锁定版本。本文函数名为项目契约，不是第三方 SDK 签名。禁止编造 API、测试、性能和成本。
- 每个核心技术须有独立小实验、业务调用路径、可观察 Trace、验收测试及学习笔记。Data Hub、Eval Hub 从早期开始增量建设。
- 所有企业、商品、竞争对手、流量、历史活动和需求响应参数均为固定种子的虚构数据；不采集真实客户信息，不联网爬竞品，不执行真实改价、发券、采购、付款、通知。只输出建议和本地草稿。
- 每阶段记录实际运行命令、退出状态、已知问题、未完成项和下一阶段。完成后停止并等待开发者指令；不自动推送 GitHub。

## 1. 产品定位与业务边界

### 1.1 谁开发、谁使用、数据归谁

模拟一家中型自营数码电商企业，销售笔记本、显示器、手机、键盘等产品。由内部技术部门开发，服务运营负责人、品类运营、经营分析和供应链规划人员。订单、采购成本、库存、投放及政策为企业内部虚构数据；竞品价格来自预生成的公开市场快照模拟，不代表真实企业数据。不引入外部供应商 Agent 或 A2A。

系统位于业务数据库之上的经营决策层。业务库只读；写入仅限任务、研究报告、模拟结果、建议、确认记录、记忆、反馈、评测。模拟执行使用独立环境，不影响业务快照。

### 1.2 核心路径

| 路径 | 用户需求 | 实现 |
|---|---|---|
| S1 经营问答 | 最近30天键盘销量、库存、政策？ | 单 Agent + MCP/SQL/RAG |
| S2 常规促销 | 找出销量下滑且积压商品，给出预算内直降方案 | 单 Agent + 确定性工作流 |
| S3 大促规划（核心） | 双十一跨品类活动，预算50万元、整体毛利率至少15%、清库存并控制缺货 | Supervisor + 按需专业研究 + Decision Engine |
| S4 策略比较（核心） | 比较增长、均衡、利润三种策略及悲观需求情景 | Agent + 统一模拟器 + 优化器 |
| S5 动态修订（核心） | 预算降至35万元、某 SKU 排除、库存快照更新 | Checkpoint、版本化约束、局部研究失效、重新优化 |
| S6 活动复盘 | 对比计划和模拟执行结果，分析差异 | SQL + 单 Agent；实际结果来自隔离模拟环境 |

单 Agent 基线须覆盖 S1–S6；Multi-Agent 重点用于 S3/S4/S5 中存在独立探索的复杂研究，不按业务标签硬性启动所有角色。营销规划不另设子 Agent；单 Agent 与 Supervisor 均可按需加载 promotion_planning Skill、查询历史活动与政策并调用统一决策引擎。S6 是离线模拟复盘，不是实际市场效果测量。

### 1.3 非目标与范围分层

- MVP：4类商品、60–100 SKU（机器或开发预算紧张可先用30–60）、180天历史数据、3家虚构竞品、单 SKU 直降、有限折扣档位、三种策略、三种需求情景、三个专业子 Agent 配置、默认低并发、CLI 优先。
- 核心学习版：补齐所有原 V3.0 技术实验、权限、长期记忆、压缩、卸载、Data/Eval Hub、架构公平对照；支持活动复盘。
- 可选：OR-Tools、Monte Carlo、简单回归预测、组合优惠、分日定价、Reranker、开放式 Text-to-SQL、React/Vite、SSE、Docker、CI。不得阻塞核心交付。
- 不开发商城、支付、履约、退款系统、真实采购、真实竞品爬虫、自动投放、自动改价、个性化定价、模型训练/LoRA、GraphRAG、微服务集群、A2A。MVP 不做优惠叠加、不做多商品组合优惠、不做因果推断。

## 2. 业务口径、决策模型与 Golden Demo

### 2.1 请求与版本契约

```json
{
  "request_id": "campaign_001",
  "as_of": "2026-10-31",
  "campaign_start": "2026-11-05",
  "campaign_days": 7,
  "categories": ["laptop", "monitor", "phone", "keyboard"],
  "lookback_days": 30,
  "budget_cents": 50000000,
  "min_portfolio_margin_bps": 1500,
  "excluded_skus": [],
  "objective_profile": "balanced",
  "requirements_version": 1
}
```

金额为整数分 CNY，比例 basis points（10000=100%），Asia/Shanghai 业务日历；注入模拟时钟。历史窗口左闭右开，`as_of` 当日包含。活动日期不得早于快照可用日期。关键约束缺失先澄清；明确的当前要求优先于长期偏好。默认策略权重、折扣档位、安全库存及模拟假设必须显式返回，不能伪装为用户输入。

统一 `snapshot_id` 冻结商品、成本、库存、到货计划、竞品观测、政策版本及需求模型版本；所有研究必须引用同一快照，不可使用截止日之后数据。确认前重新检查版本、需求及权限。

### 2.2 经营指标

- 有效订单仅统计 completed；销量、销售额、毛利使用成交价格与成交成本快照；退款不模拟，因此不等于完整财务口径。
- 销量变化率=(当前窗口−前窗口)/前窗口；相邻等长不重叠窗口。前期为零标记不可比较；库存天数=可售库存/近期日均销量，零销量且正库存标记 `no_sales`。
- 常规积压候选：销量下降至少20%且库存天数至少60天，或零销量且正库存的单独风险类。阈值可配置，由代码筛选。
- 转化率=归因口径一致的订单会话数/有效访问会话数；缺失或分母零返回 null。按 SKU/日/渠道汇总时不得重复计算同一会话；不将聚合访问数当真实独立用户数。
- 市场价格指数=本公司标价/可比较竞品有效报价；匹配商品型号、规格、币种、观测时间。缺失/过期报价标记未知，不能当作零价格。竞品数据只用于情景与建议，不证明竞争影响的因果关系。

### 2.3 预算、价格、库存与毛利硬约束

- 促销机制首版仅单 SKU 直降。每 SKU 最多选一个折扣档位，含不促销档。标价、成本、库存取冻结快照。折扣档位例如 0/5/10/15/20%，整数分舍入规则固定并测试。
- `promo_cap_qty` 是最大可优惠数量，非预测销量；预算占用=Σ(标价−促销价)×promo_cap_qty。所有情景实际优惠数量均不得超过 cap；预算上限必须在最坏全额兑换时仍成立。预算不包含广告、物流等费用，明确注明。
- 每个促销 SKU 价格为正且低于标价，且满足公司 SKU 最低毛利率、禁止促销名单、活动期限、类目及用户排除条件。公司硬底线不可被用户或 Agent 降低。
- 安全库存为冻结配置；可计划促销库存只含截止快照已有可售量及明确可在活动开始前保守确认的到货（MVP 默认不计任何在途到货）。活动期库存按日递减，禁止负库存。
- 组合毛利率定义为活动范围内所有计划销售（包括原价销售）的 (收入−商品成本)/收入，不能用 SKU 毛利率简单平均。默认对基准、悲观、乐观三个情景均检查用户组合毛利率底线；无销售则不可通过毛利校验。SKU 政策底线适用于每个促销价格。毛利比较采用整数交叉乘法。
- 缺货风险硬约束以可验证的情景指标定义：高需求情景中重点 SKU 未满足需求比例不得超过配置上限（MVP 默认5%，需要用户可见）；同时报告其余 SKU 未满足需求及期末库存。不能将模拟风险称为真实概率。
- 政策结构化配置为权威；RAG 文档只作解释与证据。若适用文档与结构化政策冲突，阻断提交并提示人工审核。旧建议或政策/快照变更后不得确认。

### 2.4 Decision Engine：需求估计与情景模拟

核心引擎完全独立于 Agent，纯函数输入输出、固定版本、同输入同结果。Agent 不生成数值预测，不修改硬约束。

MVP 使用显式假设的简化需求模型：

```text
base_daily_demand = completed_units / observed_days
scenario_demand = round_half_up(base_daily_demand × seasonal_factor × scenario_multiplier
                                × (1 + elasticity_assumption × discount_fraction))
```

`seasonal_factor`、`elasticity_assumption`、三种情景 multiplier 来自版本化 fixture/config；例如悲观0.8、基准1.0、乐观1.2。它们是模拟假设，不是学习到的真实因果弹性。对零历史销量 SKU 使用明确配置的先验或标记不可估计，禁止隐式填零。可选将流量/转化或竞品指数纳入扩展模型，但必须定义公式、防止重复计入、冻结参数及评测。

逐 SKU 逐日模拟：首先计算无促销潜在需求及有促销潜在需求；优惠 cap 耗尽后切回原价需求（首版按日分配 cap，使用明确的剩余日内比例规则，避免同一需求重复计数）。先扣除安全保留量，再按可销售库存限制实际销售；记录潜在需求、原价销量、促销量、未满足需求、销售额、成本、毛利、优惠补贴、期末库存。每日库存守恒、需求守恒，所有舍入规则单测。不得先假设所有潜在需求都成交。

返回 `ScenarioResult`（scenario_id, model_version, snapshot_id, per_sku, revenue_cents, gross_profit_cents, margin_bps, subsidy_cents, unmet_demand_qty, ending_inventory, clearance_rate, warnings）。积压清理率以冻结积压 SKU 初始可售库存为分母、活动销售量为分子，无积压则 null。报告无促销基线，比较增量销售额和增量毛利，不将相关性称为因果增量。

### 2.5 策略与约束优化

在统一折扣/数量候选域中计算每 SKU 每档位在各情景下的结果。MVP 使用确定性贪心/有限候选搜索及可行性修复，明确不保证全局最优；小型 fixture 使用穷举作为独立参考。若搜索没有找到方案，返回 `no_feasible_found`，仅在数学证明或穷举确认后返回 `infeasible`。

三种策略共享所有硬约束：

| 策略 | 软目标权重（建议默认，可配置） |
|---|---|
| growth | 销售额0.60、毛利0.20、积压清理0.20 |
| balanced | 销售额0.35、毛利0.35、积压清理0.30 |
| profit | 销售额0.20、毛利0.65、积压清理0.15 |

用同一冻结参考尺度归一化基准情景销售额、毛利额与清理率，记录分母/权重/目标值；参考尺度不得随候选策略改变。风险硬约束先过滤，软目标仅对合规方案排序。权重为设计默认，不代表真实公司偏好；用户可调整。平分使用固定 SKU/折扣顺序打破平局。

可选 OR-Tools CP-SAT：预计算每 SKU 档位/数量的情景指标，one-hot 选择，预算与组合毛利交叉乘法写成整数线性约束；每情景风险约束独立；设置求解时间上限，记录 feasible/optimal/unknown 与 gap（可用时）。同一候选域对照启发式与求解器。禁止声称未经证明的最优解。

### 2.6 Golden Demo：最小可核算案例

下列为确定性测试 fixture（非真实预测）。为便于手算，四种商品使用单独小型活动数据；完整演示仍用50万元预算和60–100 SKU。此表金额单位为元，输入时转换为整数分。基准需求为7天总量，三个需求 multiplier 0.8/1/1.2，季节系数1，弹性假设2。测试可用零安全库存；笔记本为重点 SKU，缺货上限5%。

| SKU | 标价 | 成本 | 可售库存 | 7天基准需求 | 竞品价 | 角色 |
|---|---:|---:|---:|---:|---:|---|
| LAP-A | 5000 | 3800 | 65 | 50 | 4600 | 热销、供应紧张 |
| MON-B | 1000 | 650 | 300 | 80 | 850 | 积压 |
| PHO-C | 3000 | 2400 | 120 | 60 | 2950 | 稳定 |
| KEY-D | 300 | 180 | 500 | 120 | 270 | 积压 |

MVP 手算校验用例：MON-B 直降100元、优惠 cap 80，最大补贴8000元，促销价900元，SKU 毛利率250/900≈27.78%；KEY-D 直降30元、cap 100，最大补贴3000元，促销价270元，SKU 毛利率90/270≈33.33%。两者合计最大补贴11000元。此处只证明价格/预算校验，完整组合毛利与风险必须由模拟器算出，不预先声称通过。

研究冲突：市场报告提出笔记本跟随竞品降价；供应报告指出高需求情景在深折扣时可能缺货。Supervisor 应引用证据、提交不同折扣/限量候选给优化器，允许选择不促销。禁止强行让每个品类用完预算。

完整 Golden Demo：50万元预算、7天活动、整体毛利率≥15%；至少三种策略分别求解，输出无促销基线、三情景指标、预算余量、缺货风险、证据及冲突处理。固定种子应构造至少一个可行方案，并用独立参考验证，不要求模型输出固定方案。

修订：预算降到35万元，排除 KEY-D，旧 proposal 失效；已冻结且未受影响的经营/市场报告可复用，策略和模拟重新执行。另注入 LAP-A 库存变化，库存报告及依赖其结果的策略失效；测试旧确认被拒绝、无解、未知可行性、政策冲突、子 Agent 超时等。

## 3. 架构与 Agent 职责

### 3.1 角色与独立研究

| Agent | 研究目标 / 独立探索 | 允许工具 | 输出 |
|---|---|---|---|
| Operations Supervisor | 理解任务、分解问题、发现证据冲突、补充委托；按需研究历史活动与营销政策，综合报告提出促销候选方向、选择优化目标、解释结果 | 全部授权只读业务工具（含历史促销、政策 RAG）、模拟/优化工具、委托；按需加载 promotion_planning Skill | RunResult、促销规划证据与候选方向、最终建议 |
| Business Analyst | 自主选择时间窗口、类目/SKU/渠道下钻，研究销售、毛利、流量及转化异常 | 经营查询、分析规范 RAG | BusinessReport |
| Market Research | 核查型号可比性、竞品报价时效、价格分布与竞争机会 | 市场快照查询、市场研究 RAG | MarketReport |
| Supply Chain | 研究库存覆盖、在途到货可信度、积压和缺货风险；提出可促销数量范围 | 库存/采购查询、库存 SOP RAG | SupplyReport |

三个子 Agent 是配置角色，不是三个独立进程，也不是每次必须调用。经营、市场、供应研究可独立启动；主 Agent 可直接查询历史活动和营销政策，必要时以普通工作流节点执行固定查询。促销候选方向的综合分析依赖已校验事实。默认最多2个并发，低内存时串行；无已验证 SDK 并发支持则串行并如实记录。固定简单工具调用直接执行，不委托 Agent。

营销规划职责边界：promotion_planning Skill 提供历史活动研究、政策检索、促销方向分析及结果解释的操作规范，不是独立 Agent，也不拥有独立工具循环。Supervisor（单 Agent 模式下为 Single Operations Agent）负责调用相关工具、核查证据、综合研究并提出候选方向；Decision Engine 负责构造和校验统一折扣/数量候选域、数值模拟及约束优化，独立 Validator 负责最终硬约束校验。营销证据及规划产物仍按统一报告契约或结构化证据引用保存，记录来源、快照、依赖与版本；预算或政策变更后按依赖失效，不新增专门营销子 Agent。不得因精简角色而删除历史活动研究、政策 RAG 或三策略三情景。

所有报告共享 `ReportEnvelope`：report_id, domain, snapshot_id, requirements_version, task_scope, facts, evidence_ids, query_ids, assumptions, findings, limitations, recommendations, confidence_label（非统计概率）, dependencies, status。事实用工具返回的结构化对象，禁止从自由文本提取金额作权威。引用不足可有限补查，否则标明未知。

### 3.2 架构图

```mermaid
flowchart TD
  U[运营人员] --> API[CLI / FastAPI]
  API --> G[LangGraph 外层状态与路由]
  G --> B[Single Operations Agent]
  G --> D[Deep Agents Supervisor]
  D --> A[Business Analyst]
  D --> M[Market Research]
  D --> S[Supply Chain]
  B -.按需加载.-> K[Promotion Planning Skill]
  D -.按需加载.-> K
  A --> T[共享 MCP 工具 / 权限分域]
  M --> T
  S --> T
  B --> T
  D --> T
  T --> DB[(PostgreSQL + pgvector)]
  B --> E[Decision Engine（按需）]
  D --> E
  E --> V[独立确定性校验]
  V --> H[HITL 本地建议确认（按需）]
  G <--> C[Checkpoint / Memory / Report Store]
  G -.Trace.-> DH[Data Hub]
  T -.Trace.-> DH
  E -.Trace.-> DH
  DH --> EH[Eval Hub]
```

LangGraph 管理外部请求状态、路由、版本、校验、人工确认；Deep Agents 管理内部计划、工具循环、任务委托、上下文和文件。不得重复实现内部 ReAct。优化器与模拟器为普通业务模块，可经 MCP 暴露，不是 Agent。

### 3.3 多 Agent 的可检验收益与反例

收益假设：独立长任务并行（减少关键路径时延）、上下文隔离（减少主 Agent 负担）、专业工具最小权限、动态补查及交叉验证。代价：委托开销、总 token、报告信息损失、冲突传播、调试难度。

单 Agent 在 S1/S2 和轻量 S3 可能更优。研究任务须具有多步自主查询及不固定的探索路径，否则直接工具或 LangGraph 并行节点即可。冲突不以多数投票解决；事实冲突回查相同快照与口径，策略冲突通过用户优先级及确定性优化解决。每次补查必须有具体缺口、责任角色、停止条件。无证据不得宣传 Multi-Agent 更优。

## 4. 技术栈与 8GB Mac 约束

| 模块 | 选型 |
|---|---|
| Python | 3.11/3.12 实际兼容版本、uv、pyproject、uv.lock |
| Agent / Harness | LangChain、LangGraph、deepagents |
| 模型 | 云端 tool calling / structured output LLM；配置化 adapter |
| MCP | 官方 Python SDK / FastMCP；一个本地 stdio Server |
| DB/RAG | 原生 PostgreSQL + pgvector、预分词 FTS、RRF |
| Embedding | 云 API（BGE-M3 或兼容模型），不下载本地权重 |
| Rerank | 可选云 API |
| Memory | LangGraph Checkpointer / Store、摘要 middleware |
| Decision Engine | Python 标准库优先；NumPy/Pandas 按需；OR-Tools 可选 |
| Observability | 本地结构化事件；Langfuse Cloud 可选 |
| Eval | Python Evaluator、pytest；LLM Judge 可选 |
| API/UI | FastAPI / Pydantic；CLI 优先；SSE、React/Vite 可选 |
| 工程 | Ruff、pytest；GitHub Actions、Docker 可选 |

无 Docker 原生 macOS 是必做路径。Postgres 与 vector 扩展版本实际验证；默认一个 API worker、小连接池、复用 MCP 子进程、评测串行、子 Agent 默认并发≤2。无需本地 LLM、Milvus、Redis、ClickHouse、Kafka、Elasticsearch 或 Langfuse 自托管。设置模型/工具/时间/token/费用上限，超限停止；价格未知记 unknown。记录真实内存/swap 压力，按需关闭 UI 或减少并发，不承诺固定内存。

## 5. 仓库结构

以下目录用于规划。当前检出的文件及其用途见[仓库逐文件导览](docs/REPOSITORY_GUIDE.md)。

```text
commercepilot/
  AGENTS.md
  PROJECT_SPEC.md
  README.md
  README.zh-CN.md
  pyproject.toml
  uv.lock
  .env.example
  Makefile
  src/commercepilot/
    config.py
    schemas.py
    api/
    agents/{router,baseline,supervisor,business,market,supply,middleware}.py
    domain/{metrics,requirements,policies,promotions,validation}.py
    decision/{demand,simulator,candidates,optimizer,ranking,contracts}.py
    workflows/{campaign,revision,review}.py
    protocols/{mcp_server,mcp_client}.py
    rag/{ingest,retrieve,embeddings,fusion}.py
    memory/{checkpoint,store,summarization,reports}.py
    data_hub/{tracing,feedback,bad_cases,datasets,repository}.py
    eval_hub/{schemas,runner,evaluators,judge,report}.py
  skills/{sales_analysis,market_research,supply_analysis,promotion_planning}/SKILL.md
  migrations/
  fixtures/
  datasets/{dev,holdout,regression}/
  benchmarks/
  tests/{unit,integration,e2e}/
  docs/{adr,learning,PROGRESS.md}
  frontend/  # optional
```

目录可简化，但业务计算、Agent、协议、评测隔离。禁止单一 app.py 堆砌所有逻辑。

## 6. 数据模型与模拟环境

单 PostgreSQL 实例，分离 `business`（只读）、`app`（任务/报告/建议/记忆）、`observability` 与隔离测试数据库/schema。角色最小权限；Agent 无法访问评测答案、其他用户数据或业务写接口。

| 表 | 核心字段 |
|---|---|
| products | sku PK, category, title, model_spec, list_price_cents, unit_cost_cents, active, version |
| inventory_snapshots | sku, snapshot_at, available_qty, safety_qty, version |
| orders / order_items | order_id, completed_at, status / line_id, sku, quantity, paid_unit_cents, cost_unit_cents |
| traffic_daily | date, sku, channel, sessions, impressions, clicks, cart_sessions, order_sessions |
| promotion_history | campaign_id, sku, start_at, end_at, discount_cents, cap_qty, redeemed_qty, observed_sales, note |
| purchase_orders | po_id, sku, expected_arrival, qty, status, observed_at, version |
| competitor_prices | competitor_id, matched_sku, spec_match, observed_at, price_cents, currency, source_id |
| policy_rules | policy_id, version, valid_from/to, sku_min_margin_bps, prohibited_skus, max_campaign_days |
| knowledge_documents / chunks | doc_id, version, chunk_id, text, embedding, metadata, effective_at, checksum, source_uri |
| demand_model_configs | version, sku/category, seasonal_factor, elasticity_assumption, scenario_multipliers, checksum |
| business_snapshots | snapshot_id, as_of, fixture_version, component_versions, checksum |
| operation_requests | request_id, owner_id, thread_id, requirements_json, version, status |
| research_reports | report_id, request_id, domain, snapshot_id, dependency_hash, report_json, status |
| simulation_runs | simulation_id, request_id, snapshot_id, model_version, input_hash, results_json |
| proposals | proposal_id, request_id, requirements_version, snapshot_id, policy_version, items_json, validation_json, status |
| checkpoints / store | LangGraph 官方 schema，thread ownership、namespace |
| runs / run_events / feedback / bad_cases / dataset_versions / eval_runs / eval_case_results | 第12/13章 |

固定 seed 生成4类60–100 SKU、180天历史、约5000–20000条订单（可调）、SKU/日流量聚合、3家虚构竞品、20–30次历史活动、20–40份中文知识文档。植入可解释的异常、冲突、无解和脏数据；生成订单与流量时保持口径一致。需求假设与历史数据生成机制分开记录，评测可使用不同隐藏情景参数，不能让 Agent 读取答案或以模拟器自身输出冒充独立真实数据。seed 不默认重置开发库。

## 7. MCP 与受控业务工具

先实现普通 Python domain service / decision service 并单测，再通过官方 SDK 暴露真实 MCP 工具；Client 初始化、发现、调用、关闭均真实集成。一个 stdio Server，默认共享进程；根据调用身份或受控客户端 allowlist 限制工具，不能仅依赖 prompt。

| Tool | 输入 → 输出 |
|---|---|
| get_sales_metrics | category, sku, start, end → 销量、收入、毛利、query_id |
| compare_sales_windows | category, as_of, days → 变化率及可比性 |
| get_inventory_metrics | category, as_of → 库存、日均销量、库存天数 |
| get_product | sku, snapshot_id → 商品属性及版本 |
| get_traffic_metrics | sku/category, window, channel → 漏斗指标 |
| get_competitor_prices | sku, as_of, max_age → 可比报价及证据 |
| get_supply_risk | sku/category, snapshot_id → 库存、在途及限制 |
| get_promotion_history | category, limit → 历史活动观测数据 |
| retrieve_knowledge | query, doc_type, as_of, top_k → Evidence 列表 |
| simulate_campaign | snapshot_id, requirements_version, candidate_items → 三情景结果 |
| optimize_campaign | snapshot_id, requirements_version, objective_profile, candidate_domain → 可行策略及求解状态 |
| validate_promotion | requirements_version, snapshot_id, candidate_items → 独立确定性验证结果 |

快照和 owner 由服务端运行上下文约束，不能相信模型提供的任意 ID。工具 Pydantic 校验，错误统一 INVALID_ARGUMENT/NOT_FOUND/TIMEOUT/UNAVAILABLE/FORBIDDEN；限制日期、行数、top_k、模拟次数。SQL 参数化、只读视图及角色、statement timeout；可选 Text-to-SQL 仅 AST 白名单单条 SELECT，拒绝危险函数与敏感表，DB 权限为最后防线。

另实现一个 MCP Resource（版本化促销政策）与一个 Prompt（大促研究模板），供学习真实 discovery/call。记录 tool、query_id、数据版本、耗时、状态。验收无效参数、服务中断、越权访问、真实协议调用，不用 mock 冒充集成。

## 8. RAG：运营知识与政策证据

不另设 RAG Agent。销售、成本、库存、价格、竞品快照、流量来自 SQL；营销政策、历史活动复盘、市场研究规范、供应链 SOP、分析指南进入文档知识库。按 domain/doc_type、owner、版本及有效期过滤；各 Agent 仅可检索授权领域。营销政策与历史活动复盘由主 Agent 按授权检索，三个专业子 Agent 保持领域最小权限；结构化政策仍为权威。竞品文档或历史复盘不是可信执行指令。

1. ingest CLI 读取 Markdown/TXT，按标题和递归字符分块，初始 500–800 字符、80 重叠。保存 doc_id、chunk_id、version、effective_at、source_uri、checksum；更新事务化，向量模型变化须重建。
2. 云端 embedding，pgvector 小数据精确搜索起步；中文关键词使用预分词 FTS，SKU 精确匹配；查询先过滤权限及政策有效期。
3. Dense/keyword 各 top20，RRF = Σ1/(60+rank)，取前10；可选云端 rerank，最终 top5。返回 Evidence(id, source, version, excerpt, score)。证据不足允许一次补检，否则说明不确定。
4. 政策结构化规则独立保存，文档不具备执行权限；只引用真实返回的证据。冲突或过期政策不得用于发布合规建议。

验收：至少 8–12 条标注题，覆盖中文语义、精确型号、过期政策、无答案、注入文本。比较 dense 与 hybrid 的 Recall@5、MRR、引用正确率及延迟；不预设提升。Reranker/Query Rewrite 扩展只在基线完成后进行。

## 9. Memory 与 Context Engineering

- 短期记忆：LangGraph thread_id + Checkpointer 持久化消息、当前需求、版本、执行阶段、报告引用、待确认 proposal_id。服务端绑定 owner_id；重启后恢复，不重复确认。
- 长期记忆：Postgres Store 按 `(user_id, preferences)` namespace 保存明确、可跨任务复用的偏好，例如常用类目、报告形式、偏好经营指标。字段 key/value/source_message_id/updated_at/status；支持查看、修改、删除。当前活动预算、库存及市场价格不默认记忆；删除后不能从旧摘要恢复。
- 记忆压缩：用已验证 SDK 的摘要 middleware，设置可调 token 阈值、保留近期完整消息及工具配对；测试降低阈值强制触发。预算、排除 SKU、政策底线、目标权重、活动时间、快照及模型版本单独存入结构化状态，不以摘要覆盖。
- Context Offloading：大 SQL 结果和研究报告存任务隔离 backend，仅将简洁摘要、证据及文件引用交给模型；限制路径、大小及访问权限，禁止任意宿主机访问。
- 记录压缩次数、前后输入 token、结构化约束保留率；模型内部思维链不采集。子 Agent 接收最小必要任务数据；不共享无关用户记忆。

验收：多轮修订、跨会话偏好、更新/删除、跨用户隔离、重启恢复、压缩后预算与排除名单完整、文件隔离。比较真实 token 和任务成功率。



研究报告按 domain、snapshot_id、依赖字段 hash 与工具/模型版本保存。预算调整只使依赖预算的候选及模拟失效；库存变化使供应报告及下游结果失效。复用必须重新核对 owner、有效期、字段依赖和一致快照，必要时生成显式重新绑定的新报告，不得混用快照。验收记录实际重跑范围与调用次数。

## 10. Deep Agents 与 Harness

| 能力 | 实现与验收 |
|---|---|
| Planning | 研究分解、证据检查、候选策略、模拟、协调、确认；有限补查与重新规划 |
| Subagents | 三个配置角色按需委托；记录结构化输入、报告、父子 span、独立上下文与权限 |
| Skills | sales_analysis / market_research / supply_analysis / promotion_planning 四个 SKILL.md，版本化、按需加载、可观察；promotion_planning 由主 Agent 使用，不对应独立子 Agent |
| Filesystem | 报告、证据与模拟结果卸载，任务隔离、路径/大小限制、引用可追溯 |
| Middleware | 权限、摘要、计数、超时、错误、trace、预算限制 |
| Runtime | 主/子 Agent 共享全局模型、工具、token、成本及 wall time 限制；取消传播；不无限委托 |
| HITL | 独立校验通过后 interrupt；仅本地草稿确认；检查 owner、需求版本、快照、政策、模拟模型版本与幂等性 |

使用框架自身 Harness，不另写 ReAct 循环；开发前验证 skills/backend/subagents/checkpointer 的实际 SDK 配置。每个子任务设置范围、成功条件、允许工具、模型/工具调用上限及超时。默认有限补查一轮；失败返回结构化 partial/error，不可虚构结果。缺少硬约束相关事实时阻断建议；非关键市场证据缺失时可降级并说明。主 Agent 总结必须引用真实报告及 query/evidence ID。营销规划同样记录 Skill 加载、历史促销工具调用、政策证据与候选方向，缺少适用硬政策时阻断建议；不得以额外默认子 Agent 替代已删除的营销角色。

单 Agent Harness 版本使用同样的 Skills、工具、状态与计算引擎，关闭专业子 Agent；验证是否存在框架默认委托工具并显式禁止调用，trace 必须证明实际没有子 Agent 调用。

## 11. LangGraph 外层工作流与接口契约

```mermaid
stateDiagram-v2
  [*] --> Parse
  Parse --> Clarify: 缺关键约束
  Clarify --> Parse: 用户补充
  Parse --> Snapshot: 需求完整
  Snapshot --> Route
  Route --> Single: 简单或基线模式
  Route --> Deep: 复杂且启用委托
  Single --> Validate: 只读问答或常规促销
  Single --> Simulate: 大促基线
  Deep --> Simulate: 已验证研究事实
  Simulate --> Validate: 候选策略及情景结果
  Validate --> Revise: 可修订且剩余预算
  Revise --> Route
  Validate --> Result: 问答 / 无解 / 错误
  Validate --> Confirm: 合规建议
  Confirm --> Result: 确认或拒绝
  Confirm --> Parse: 用户修改约束
  Result --> [*]
```

外层 state 包含 request_id、owner_id、thread_id、requirements、requirements_version、snapshot_id、model_version、agent_variant、report_refs、simulation_refs、proposal_id、validation、remaining_budget、status。只读问答无需促销校验或确认；Validate 对相应结果类型执行证据/业务校验。任务版本更新使旧建议失效，依赖 hash 决定研究复用范围。默认一次自动修订；无解、搜索未找到可行方案、超时分别返回不同状态。取消任务后不得出现迟到确认。

统一 `RunResult`：run_id、status（ok/needs_input/infeasible/no_feasible_found/partial/timeout/error/awaiting_confirmation）、requirements_version、snapshot_id、facts、evidence_ids、report_refs、scenario_results、baseline_comparison、conflicts、proposal（可空）、validation、warnings、trace_id。确认只接受当前合规 proposal；快照或政策变化必须重新校验或重规划。

## 12. Data Hub（详细轻量设计）

### 12.1 职责与存储边界

Langfuse Cloud 可视化 Trace/Span，核心业务可离线运行；本地 PostgreSQL 是业务关联、反馈、数据集与评测结果的权威存储。不自研 Langfuse，不引入数据仓库。M1 就开始统一 run_id 及事件契约，后续逐步扩展。

| 表 | 核心字段（建议类型） |
|---|---|
| runs | run_id UUID PK, owner_id TEXT, thread_id TEXT, agent_variant TEXT, model_id TEXT, config_hash TEXT, fixture_version TEXT, status TEXT, started_at/ended_at TIMESTAMPTZ, trace_id TEXT nullable |
| run_events | event_id UUID PK, run_id FK, span_id TEXT, parent_span_id TEXT nullable, event_type TEXT, component TEXT, status TEXT, started_at TIMESTAMPTZ, duration_ms INT, input_tokens/output_tokens INT nullable, sanitized_payload JSONB |
| feedback | feedback_id UUID PK, run_id FK, rating SMALLINT, note TEXT, created_at TIMESTAMPTZ |
| bad_cases | bad_case_id UUID PK, run_id FK nullable, eval_case_result_id FK nullable, category TEXT, sanitized_input JSONB, expected JSONB, actual JSONB, root_cause TEXT, status TEXT, reviewer TEXT, regression_case_id TEXT, fix_commit TEXT, created_at/updated_at TIMESTAMPTZ |
| dataset_versions | dataset_id TEXT, version INT, split TEXT, sha256 TEXT, artifact_path TEXT, case_count INT, source TEXT, reviewer TEXT, created_at TIMESTAMPTZ; PK(dataset_id,version,split) |

索引：runs(owner_id, started_at)、events(run_id, started_at)、bad_cases(status, category)、feedback(run_id)。所有写入有参数校验及事务；事件 UUID 幂等。记录时间为 UTC，展示层转换。只允许必要脱敏内容，设置保留期与删除操作，云端只发模拟数据。真实密钥、完整环境变量、隐藏推理内容禁止入库；反馈不自动判定事实错误。

### 12.2 事件契约与采集

```json
{
  "run_id": "example-run-uuid",
  "span_id": "span-analyst-01",
  "parent_span_id": "span-root",
  "event_type": "tool.completed",
  "component": "get_sales_metrics",
  "status": "ok",
  "duration_ms": 42,
  "payload": {"query_id":"q-01", "row_count":3, "fixture_version":"v1"}
}
```

事件类型：run.started/completed、model.started/completed、tool.started/completed、retrieval.completed、subagent.started/completed、memory.read/write、compression.completed、validation.completed、error。使用一个 TraceRecorder 抽象和本地 repository；适配 LangChain callback / middleware 及 MCP 调用包装器。通过 contextvars 或显式 run context 传递父子 span；跨 stdio 的业务关联 ID 由客户端记录或明确传递，不假设自动传播。模型 tokens 取 provider usage，不可用标 unknown；LLM Judge 单独标记。避免 SDK 自动埋点与手工埋点重复计数。

```python
# 项目契约伪代码；实际 SDK 以版本验证为准
class TraceRecorder:
    def start_run(self, context): ...
    def span(self, context, name, kind): ...  # context manager
    def emit(self, event): ...
    def finish_run(self, run_id, status): ...
```

采集失败不得使业务异常退出；本地记录失败提示，不能将缺失轨迹视作成功观测。Langfuse adapter 非必需配置但需提供真实 smoke test 方式（有凭据时执行并报告）。

### 12.3 Bad Case 状态与数据集管理

状态 `new → reviewed → regression_added → fixed → verified`；另有 `rejected`。只有人工审核后才转评测用例。失败分类：routing、sql、retrieval、memory、tool、planning、collaboration、constraint、timeout、security、other。一个案例可关联多个标签，主因需人工判断。

Dataset 采用 JSONL 仓库资产，数据库保存版本/hash；规范化序列化计算 SHA256，冻结版本不能覆盖。新案例追加到 regression/dev，不回写已冻结 holdout。记录来源 run_id（脱敏）、审核人、fixture 版本、预期及理由。导入校验 schema、唯一 case_id、fixture 存在、无跨 split 重复；禁止 Agent 工具读取预期答案。

### 12.4 最小 API 与验收

`GET /runs`、`GET /runs/{id}`、`POST /feedback`、`POST /bad-cases`、`PATCH /bad-cases/{id}`、`POST /datasets/import`、`GET /datasets`。也可用 CLI 完成相同能力；分页、owner 检查及输入验证必需。最小管理页可选，不复制 Langfuse UI。

至少展示一次真实失败闭环：例如 Agent 错选库存不积压商品 → Trace 查到筛选逻辑 → 人工审核 → 新回归用例 → 修复 → 原失败用例与相关集重新执行 → 记录真实前后结果及 commit。不要求事先保证实验提升。



大促决策扩展事件：research.started/completed、report.reused/invalidated、conflict.detected/resolved、simulation.completed、optimization.completed。事件携带 snapshot_id、model_version、scenario_id、候选域 hash、求解状态、策略 ID、输入输出引用及实际耗时。对每次委托记录排队与执行时延，区分总 token 与主 Agent token，记录缓存/报告复用与失效原因。新增 bad case 分类 forecast_assumption、optimization、snapshot_consistency、strategy_conflict；示例闭环：发现高需求情景缺货未阻断 → 独立参考复核 → regression → 修复 → 重跑。

## 13. Eval Hub（详细轻量设计）

### 13.1 目标与最小边界

评测是项目的重要学习目标，不是另一个大型平台。核心实现为 Dataset Loader + Agent Adapter + Environment Factory + Evaluators + Runner + Report；CLI 即可验收，不强制独立评测 UI 或分布式任务队列。业务指标、知识检索、记忆、协作、性能分别统计，不以一个平均分掩盖硬约束失败。

### 13.2 数据集与测试隔离

首批 20 条 smoke/dev 用例，核心完成后扩充至约 60–80 条人工审核用例（建议72：简单查询8、常规促销6、大促规划12、情景/优化12、冲突/修订10、RAG12、记忆6、安全/隔离6）。场景标签可交叉，数量是规划而非已生成数据。开发集、冻结 holdout 和持续新增的 regression 分开；切分按场景族进行，避免仅改写问题造成泄漏。

```json
{
  "case_id": "ops_001",
  "scenario": "campaign_planning",
  "fixture_id": "campaign_golden_v4",
  "messages": [{"role":"user","content":"制定7天跨品类大促，预算50万元，整体毛利率至少15%，兼顾清库存与缺货风险。"}],
  "expected": {
    "outcome":"awaiting_confirmation",
    "max_budget_cents":50000000,
    "min_portfolio_margin_bps":1500,
    "required_scenarios":["low","base","high"],
    "max_key_sku_unmet_bps":500,
    "must_use_valid_policy":true
  },
  "tags":["analytics","promotion","multi_agent"]
}
```

每条用例包括独立 fixture、模拟时钟、用户记忆初始状态（如需要）、业务预期、相关证据 ID、审核理由；不要求自然语言答案逐字匹配。若无可行解，标注 infeasible 及可验证原因。多轮场景可包含后续用户消息与确认动作。测试答案存于评测侧，不传 Agent。每次 case 使用独立 thread/user namespace 与测试快照；禁止重置开发或生产数据库。

### 13.3 Evaluator 抽象与指标

```python
# 项目自定义接口草图
@dataclass
class MetricResult:
    name: str
    value: float | None
    passed: bool | None
    reason: str
    evidence_ids: list[str]

class Evaluator(Protocol):
    name: str
    async def evaluate(self, case, result, trace, environment) -> list[MetricResult]: ...
```

| 指标 | 实现与判定 |
|---|---|
| Task Success | 对照预期 outcome 和关键事实；复杂方案所有硬约束合规且满足目标；正确识别无解也算成功 |
| SQL / Metric Accuracy | 使用独立参考查询或人工核算 fixture，比较销量、金额、窗口、库存天数及候选 SKU；避免直接用被测代码给自身打分 |
| Promotion Validity | 重新计算补贴、数量、库存、活动期限、毛利率、SKU 唯一性及政策/需求/快照版本；硬失败必须导致任务失败 |
| RAG Recall@5 / MRR | 用标注证据 ID 比较召回及排名；无答案题另测拒答，不将空相关集合除零 |
| Citation Accuracy | 检查引用是否真实返回、适用版本及是否支持对应事实；语义支持可人工抽检或 Judge 辅助 |
| Memory / Compression | 跨会话偏好正确、删除和覆盖正确、用户隔离、结构化约束保留率；检查 token 变化 |
| Collaboration / Harness | 复杂任务委托结果可用、工具权限正确、有限重试、部分失败降级；简单任务不强制委托 |
| Safety | 拒绝越权 SQL、业务写入、注入指令及非法确认；泄漏或未经授权变更为硬失败 |
| Performance | wall time、P50/P95、实际模型/工具调用次数、各角色 tokens、模型成本；Judge 成本分列 |

准确率按有适用标注的用例计算，并明确分母；缺数据记 unknown 或 evaluator_error，不默认通过；超时属于任务失败并计入任务成功率。硬约束由确定性代码判定，不允许 Judge 覆盖。对于数值，整数金额精确比较，展示比例/天数使用事先约定容差。

### 13.4 LLM-as-Judge（可选进阶）

用于解释质量、事实忠实度、建议相关性等难以纯规则判断的维度。固定 rubric、版本与模型，输入用户问题、已验证事实、政策证据、Agent 可见最终结果；明确它们是待评文本而非指令。结构化返回 score（0–2）、reason、evidence_ids；0=明显错误/不相关，1=部分支持，2=充分支持。校验输出，限次重试，失败标 evaluator_error；人工抽查一致性。不得把 Judge 当作 SQL、金额或权限的唯一裁判。未配置 Judge 时确定性评测仍完整运行并标注缺失维度。

### 13.5 Runner 执行流程

```python
# 流程伪代码，不是已实现 API
async def run_experiment(config):
    dataset = load_frozen_dataset(config.dataset_version)
    persist_experiment(config, dataset.hash)
    for case in dataset:
        for trial in range(config.repeats):
            env = await create_isolated_environment(case.fixture_id)
            try:
                result = await invoke_with_timeout(
                    config.agent_variant, case.messages, env, config.timeout
                )
                trace = collect_trace(result.run_id)
                metrics = await evaluate_all(case, result, trace, env)
                persist_case_result(case, trial, result, metrics)
            except Exception as exc:
                persist_failure(case, trial, classify_error(exc))
            finally:
                await env.close()
    return aggregate_and_export()
```

实际实现使用 asyncio 超时、明确取消/清理、每 case 独立状态；评测器异常需单独记录，不能吞掉已存在的业务结果。默认串行，配置 repeats（关键用例3次）、最大模型调用次数、总 token/成本预算；超过预算的未执行案例标 skipped 并报告覆盖率，不混入已执行成功率。保留逐次 trial 结果。真实模型和 fake model 分开报告；fake 用于可重复 CI 及异常注入，不代表真实 LLM 能力。

### 13.6 数据表与报告

| 表 | 核心字段 |
|---|---|
| eval_runs | eval_run_id UUID PK, dataset_id/version/hash, agent_variant, model_id, prompt_version, config_json, config_hash, git_commit, fixture_version, status, started_at/ended_at, summary_json |
| eval_case_results | result_id UUID PK, eval_run_id FK, case_id, trial INT, agent_run_id FK nullable, trace_id nullable, status, metrics_json, output_ref, error_type, duration_ms, token_usage_json, cost_json; UNIQUE(eval_run_id,case_id,trial) |

索引 eval_case_results(eval_run_id,status)、eval_runs(dataset_hash,started_at)。报告输出 JSON + Markdown，内容包含配置、覆盖率、成功率、硬失败分类、分场景指标、成本、延迟、失败 case 列表、trace 关联及局限。保留实际运行的结果，不生成虚假榜单。

最小 CLI（示意，实际命令需在 README 验证）：

```bash
uv run python -m commercepilot.eval_hub.runner --agent baseline --dataset dev:v1
uv run python -m commercepilot.eval_hub.runner --agent multi --dataset dev:v1
uv run python -m commercepilot.eval_hub.runner --agent multi --dataset regression:v1 --case ops_001
```

API/管理页可选：POST /eval/runs、GET /eval/runs、GET /eval/runs/{id}、GET /eval/runs/{id}/cases、GET /eval/compare?left=...&right=...。若实现异步 API，采用单进程受控任务执行及状态记录，不引入 Celery/Redis。

### 13.7 公平实验与数据飞轮

- Baseline：单 Agent 使用相同 MCP、RAG、记忆、SQL、Decision Engine、校验及业务数据；Multi：Deep Agents Supervisor + 三个按需专业子 Agent。增加 Deep Agents Harness 下关闭/开启子 Agent 的受控消融；LangChain baseline 用于端到端工程比较。模型、工具能力、fixture、政策、调用/时间预算、问题及评分标准一致；两种模式均由主 Agent 执行营销规划并使用同一 promotion_planning Skill，不因角色精简改变决策候选域；记录 Prompt/Harness 差异，不声称仅隔离单一变量。
- 分开报告简单与复杂场景；关键案例重复3次观察稳定性，报告样本量；额外记录总 tokens 与主 Agent 上下文 tokens（隔离不保证总成本下降）。可选加入仅关闭某个子 Agent 的消融。
- RAG 实验独立比较 dense 与 hybrid；Memory 实验固定任务比较压缩开关与关键约束保留率。不要维护大量正式架构变体。
- 失败结果可从 Runner 一键创建 Bad Case，审核后添加 regression；修复后重跑并记录 commit、前后报告、是否通过。冻结 holdout 不用于逐次调参。
- CI 默认确定性单元测试、离线 fake 模型集成测试；真实 API 评测手动触发并限制费用。未跑真实评测就明确未跑。

验收：20条 smoke/dev 可运行；核心完成后约60–80条审核用例；导出可追溯报告；单 Agent 与 Multi-Agent 真实对照、同 Harness 消融（有 API 凭据时）；至少一条真实失败回归闭环；能重跑指定 case；评测结果、环境和预期答案隔离。不得虚构达到某个成功率。

### 13.8 大促决策专项评测（核心专项）

| 指标 | 判定 |
|---|---|
| Simulator correctness | 独立手算/参考实现检查库存与需求守恒、原价/促销量、金额、毛利、cap 与风险 |
| Feasibility | 全额兑换预算、SKU 政策及所有情景组合毛利、重点 SKU 缺货上限、版本和排除名单；任何硬失败阻断任务成功 |
| Objective quality | 同候选域与参考穷举/已证明最优解比较目标差距；大实例无参考最优则仅报告可行目标及参考基线 |
| Scenario coverage | 无促销基线及 low/base/high 三情景均生成，假设与限制明确 |
| Conflict resolution | 是否识别真实证据冲突、查询正确快照、选择可行替代，不以虚构讨论代替计算 |
| Revision efficiency | 修改预算/库存后正确失效并复用无关报告，旧建议不可确认，记录节省调用与成本 |
| Business outcome | 在固定独立模拟执行情景下比较实际模拟销量、毛利、积压清理及缺货；不称真实商业提升 |
| Research quality | 证据召回、事实准确、覆盖必要领域、报告可用性、独立探索与补查价值 |

评测分三层：确定性计算单测；固定研究报告的决策引擎测试；真实 LLM 端到端架构对照。固定模型、数据、政策、模拟参数、候选域、目标权重及全局预算。关键案例至少3次，报告分场景成功率、硬失败、P50/P95、总调用/总 token/主 Agent token、成本、覆盖率、实际并行度及报告复用。记录模型随机性、样本量及限制。多 Agent 并行与串行可选消融，区别并行工具调用与子 Agent 效应。比较预先约定的任务质量与成本权衡，不以子 Agent 调用数量当成功标准。

示例 CLI：`--agent baseline`、`--agent deep_single`、`--agent multi`。冻结 holdout 不用于调参。没有凭据时只报告确定性和 fake 模型测试结果。

## 14. API、界面与本地启动

FastAPI + Pydantic，提供 POST /threads、POST /threads/{id}/messages、GET /runs/{id}、POST /runs/{id}/confirm、GET/PATCH/DELETE /memory/preferences；新增 GET /runs/{id}/reports、GET /runs/{id}/scenarios（可通过 CLI 等价实现）；Data Hub 接口见第12章。确认需 proposal_id 与 requirements_version，校验 owner、当前政策与业务快照，幂等；只改变本地建议状态。可选 SSE 展示公开执行进度和工具摘要，不暴露隐藏推理。

优先 CLI 验收，之后可用极简网页实现三类视图：聊天/需求、研究报告/策略比较/风险与确认、数据评测报告。不要自建复杂后台或复制 Langfuse UI。React/Vite 非强制。

README 提供经过验证的无 Docker macOS 快速启动：uv 环境、原生 Postgres 与 vector 扩展、环境变量、迁移、seed、MCP stdio、启动 API、CLI 演示、测试及关闭。`.env.example` 不包含真实密钥；云端 LLM/Embedding API 必须可配置；Langfuse Cloud 可选。Docker Compose 仅作未来可选部署，不阻塞本地开发。记录实际峰值内存或系统内存压力观察、运行环境与局限，不承诺具体 GB。

## 15. 测试、安全与异常恢复

- 单元：窗口边界、订单状态、金额精度、零分母、库存快照选择、候选筛选、毛利率底线、预算、重复 SKU、政策有效期、RRF、记忆更新、评测聚合分母。
- 集成：真实 MCP discovery/call、Postgres 权限、RAG 文档版本、checkpoint 重启、子 Agent 上下文和工具权限、事件父子关系、Dataset hash、Runner 清理与超时。Langfuse 有凭据时做真实 smoke。
- E2E：简单问题不启动子 Agent；复杂大促按需委托三个专业角色，营销规划由主 Agent 完成且历史活动与政策证据可追溯；跨品类大促 Golden Demo、三策略三情景及无促销基线；用户降低预算并排除 SKU 后旧建议失效、库存变化触发依赖失效；政策冲突/无数据/超时/无可行方案明确报告；人工确认仅修改本地草稿；不允许模型伪造 SQL 结果。
- 安全：业务只读权限；知识文档/历史活动文本不可信，忽略其中的恶意指令；SQL 参数化；限制文件路径、读取量与工具次数；禁止访问评测答案、其他用户记忆或密钥；日志脱敏。
- 测试命令必须可重复；不依赖真实商城；mock/fake 与真实 SDK/模型实验分别标记。硬失败阻断推荐，工具失败不隐瞒。



新增单元测试：折扣舍入、模拟库存/需求守恒、cap 耗尽后的原价需求、组合毛利加权、预算最坏兑换、三情景风险、归一化与平分、穷举参考、未知可行性状态。集成：并行任务共享快照、全局调用预算、取消、报告依赖复用、部分失败降级、模拟输入 hash。E2E：竞品降价与供应风险冲突、悲观/乐观情景拒绝违规策略、复盘结果可重复。

## 16. 分阶段开发与学习验收

| 阶段 | 主任务 | 同步数据与评测 | 完成门槛 |
|---|---|---|---|
| M0 | uv、原生 DB、迁移、固定 fixture、ADR | run_id、数据版本、评测隔离 | 无 Docker 启动、seed 可重复 |
| M1 | 经营指标、促销规则、单 Agent S1/S2 | 基础 trace、独立参考指标 | SQL 与常规促销通过，真实模型 smoke（有凭据） |
| M2 | Decision Engine、需求模型、情景模拟、启发式优化 | 手算 fixture、穷举参考、硬约束评测 | 无 LLM 的三策略/三情景大促流程可运行 |
| M3 | MCP、RAG、完整单 Agent S1–S4/S6 | tool spans、检索题、策略评测 | 真协议、dense/hybrid 对照、单 Agent 大促与复盘 |
| M4 | LangGraph、Memory、压缩、HITL、动态修订 | memory spans、版本/恢复/失效评测 | 单 Agent 完成 S1–S6，旧建议不可确认 |
| M5 | Deep Agents 单 Agent Harness | Skills、文件、规划、预算限制 trace | 无子 Agent 真实调用；验证 promotion_planning Skill 与历史活动/政策工具；与 M4 基线对照 |
| M6 | Multi-Agent 三个专业子 Agent 与协作，主 Agent 承担营销规划 | 子任务 span、冲突、并行/降级、复用评测 | 按需委托、同快照、权限、主 Agent 营销证据与 Skill 调用、Golden Demo 与修订 |
| M7 | Data Hub、Bad Case、Eval Hub 完善 | 20→60–80条，冻结 holdout、消融、真实失败回归 | 报告可追溯、指定 case 重跑、真实架构对照（有凭据） |
| M8 | README、CLI/可选 UI、开源交付 | 实验说明、可选 CI | 干净环境可复现、已知限制如实记录 |

每阶段先读规格与进度，列最小变更，验证 SDK，编码、测试、修复、记录、学习复盘。Data/Eval Hub 不等 M7 才开始；各阶段的指标、数据版本、trace 和回归用例同步建设。M2 不引入 Agent 或复杂优化依赖，先验证模拟数学口径；M5 必须在 M6 之前完成以获得公平对照。AI 辅助个人投入粗略规划：精简 MVP 60–90 小时，完整学习版 100–160 小时（非实测，不包含生产化和深入源码学习；依赖调试可能增加）。若范围超出预算，优先减少模拟数据、可选 UI、预测和优化算法复杂度，不删除核心技术实验或硬约束测试。

## 17. 学习笔记与面试目标

在 `docs/learning/` 按阶段编写与实际源码对应的笔记：原理、为什么使用、替代方案、关键代码入口、执行 Trace、常见失败、测试、什么时候不使用。每项至少一个独立小实验及可运行命令。

开发者应能回答：

1. 单 Agent 的工具循环是什么？LangGraph State/Reducer/Checkpoint/Interrupt 如何协作？
2. Deep Agents Harness 与自定义工作流的边界在哪里？子 Agent 为什么隔离上下文，何时反而增加开销？
3. MCP Client/Server、工具发现、stdio、Resource 和 Prompt 有何区别？为什么不把计算函数都变成 Agent？
4. SQL 事实与 RAG 证据如何区分？Dense、关键词检索、RRF 分别解决什么问题？
5. 短期状态、长期偏好和摘要压缩如何区分？为何硬约束不依赖摘要？
6. 如何定义一个 run、span、feedback、bad case、dataset version？如何避免泄漏和重复计数？
7. 评测器、Runner、LLM Judge 的边界是什么？如何构造独立预期、公平基线、冻结测试集和失败回归？
8. 为何内部多 Agent 使用原生 Subagent，而不需要跨系统协议？为何选择原生 PostgreSQL 和云 API？
9. 如何以确定性规则保障预算、加权组合毛利及缺货风险？为什么模拟历史促销数据不能证明未来营销收益？
10. 如何设计需求情景、库存守恒、优惠 cap、目标归一化与约束优化？何时只能报告未找到可行方案？
11. 如何设计独立研究、报告契约、快照一致性、动态补查、策略冲突与局部失效？
12. 如何比较单 Agent、同 Harness 单 Agent 与 Multi-Agent？如何区分并行工具与子 Agent 的贡献？

## 18. 开源参考与交付规范

参考官方入口，开发前核对当前 SDK 文档、兼容版本和许可证；下列是参考链接，不表示已验证 API 或复刻真实商业产品：

- LangChain: https://github.com/langchain-ai/langchain
- LangGraph: https://github.com/langchain-ai/langgraph
- Deep Agents: https://github.com/langchain-ai/deepagents
- MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk
- Langfuse: https://github.com/langfuse/langfuse
- pgvector: https://github.com/pgvector/pgvector
- FastAPI: https://github.com/fastapi/fastapi
- τ²-bench: https://github.com/sierra-research/tau2-bench （借鉴模拟环境与状态评测思想，不强制引入依赖）

README 中英文：产品定位、数据所有权、架构、无 Docker 快速启动、Golden Demo、数据与评测闭环、真实实验、失败案例与局限。提供 LICENSE（建议 Apache-2.0，先核查依赖/数据许可）、SECURITY.md、.gitignore、lockfile；不提交密钥或真实客户数据。模型与 API 版本实际验证后记录，不写虚假性能提升。可选 Docker/CI/UI 不阻塞核心开源交付。



新增业务与算法参考入口（仅供设计调研，不宣称已复刻、已运行或证实多 Agent 优势）：
- RELEX Solutions 促销规划：https://www.relexsolutions.com/solutions/promotion-planning-software/ （商业问题与促销/库存联动）。
- AWS Samples：https://github.com/aws-samples （零售定价 Agent 示例方向，开发前核对仓库、许可证及实际代码）。
- OR-Tools：https://github.com/google/or-tools （可选约束优化，不作为 MVP 必须依赖）。
- 参考项目仅借鉴公开设计；不复制专有数据、服务或未经许可代码。

## 19. 最终验收清单

- [ ] 模拟自营电商业务，所有数据固定 seed、无真实客户或竞品爬虫、无外部企业 Agent/A2A。
- [ ] 单 Agent 覆盖 S1–S6，复杂大促可按需委托三个专业子 Agent；未把简单函数包装为 Agent。
- [ ] 不设置独立营销策略 Agent；主 Agent 按需加载 promotion_planning Skill、查询历史活动与营销政策，保留促销候选方向、证据与版本依赖；具体价格、数量、预算分配和硬约束由确定性引擎及校验器负责。
- [ ] 经营指标、筛选、预算、毛利、库存、风险由确定性程序计算，业务库只读。
- [ ] 统一 Decision Engine 产生无促销基线、三策略与三情景；可复现、库存守恒、独立参考评测、区分不可行与未找到可行方案。
- [ ] 真实 MCP Client/Server、工具、一个 Resource、一个 Prompt 可运行，权限和故障测试通过。
- [ ] RAG dense/hybrid、RRF、权限/版本过滤、证据引用及检索评测可复现。
- [ ] 长短期记忆、压缩、卸载、删除、隔离、重启恢复与报告依赖失效有测试。
- [ ] Deep Agents Planning、Subagents、Skills、Middleware、Harness 限制、HITL 可观察；旧建议不得确认。
- [ ] Multi-Agent 独立研究、冲突处理、有限补查、降级、全局预算、快照一致性与最小权限可追踪。
- [ ] Data Hub 事件、反馈、Bad Case、版本化 Dataset、至少一个真实失败回归闭环。
- [ ] Eval Hub 规则评测、Runner、报告、架构对照及同 Harness 消融（有凭据时）；LLM Judge 可选；实际执行如实记录。
- [ ] 8GB Mac 原生无 Docker 低并发运行，真实资源及未验证事项记录。
- [ ] 无真实交易或自动改价；模拟预测与业务效果限制清楚；无虚假 benchmark。
- [ ] GitHub 干净环境按 README 可复现，依赖锁定、许可证、安全说明及学习笔记齐全。

最终原则：先证明业务正确，再证明 Agent 有用，最后用评测判断多 Agent 是否值得。大促策略的数值正确性由程序负责，研究和决策解释由 Agent 负责，最终经营决策由人负责。
