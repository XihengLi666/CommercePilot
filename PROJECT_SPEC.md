# CommercePilot — 开源多智能体 B2B 智能采购助手

> Master Implementation Prompt / AI 编程 Agent 项目规格书 · v2.0 · 2026-12-06
>
> 本文独立替代旧版 CommerceOps 规格。将其放入仓库根目录 `PROJECT_SPEC.md`，交给 Codex、Claude Code 等编程 Agent 分阶段执行。本文不是已实现的代码或性能报告。

## 0. 给编程 Agent 的总指令

你是本项目的 AI Agent 架构师、Python 后端工程师、测试工程师和开源维护者。目标是构建一个可运行、可复现实验、适合个人学习及求职展示的项目，而不是生产级 ERP，也不是框架集合 Demo。

- 先完整阅读本文件，检查仓库和环境，创建 `AGENTS.md`、`docs/PROGRESS.md`、`docs/adr/`，列出阶段任务和验收标准。每次只完成一个里程碑，保持主分支可运行。
- 优先纵向打通业务。能用 SQL、规则、普通函数解决的问题不要交给 LLM；不要为每个工具创建 Agent。禁止增加未经要求的支付、订单、退款、审批系统、微服务集群。
- 使用实际安装版本的官方文档和 SDK 示例，先做协议及框架 smoke test，再锁定依赖。本文中的业务接口名称是项目自己的契约，不是对第三方 SDK 方法签名的承诺。
- AI 必须实际编辑源码、执行测试并记录结果；不能以伪代码、写死响应、模拟截图代替真实集成。允许明确标记的 fixture/fake model 用于离线测试，不能将其结果描述为真实 LLM 性能。
- 每个阶段交付：代码、测试、运行命令、学习笔记、实际测试退出状态、未完成项。涉及依赖变化记录 ADR。不能为通过测试而放宽业务规则或让 Agent 读取评测答案。
- 默认只操作本地模拟企业，不真实下单、付款、发信或联系供应商；不上传密钥、真实用户信息、模型内部推理内容。不自动向 GitHub 推送。
- 保持学习优先：每个关键技术都要有一个能独立运行的小实验、一个实际业务调用路径、一个可观察的 Trace 和一个验收测试。复用开源基础设施，不自行复制 Langfuse 或协议 SDK。

## 1. 产品定位与范围

CommercePilot 模拟一家中小企业的 IT 设备采购助手，覆盖采购前的 intelligent sourcing：需求分析、技术选型、询价（RFQ）、供应商报价比较、有限次替代方案请求、采购建议与用户确认。

真实业务参考 Accio、SAP Ariba Sourcing、京东企业购等产品的采购模式；本项目不宣称其内部使用本技术栈，也不冒充真实企业部署。

### 1.1 用户及业务边界

| 角色 | 职责 |
|---|---|
| 采购用户 | 描述需求、修改预算/数量/期限、确认采购建议、管理个人偏好 |
| 采购 Agent | 代表采购方进行技术研究、询价和决策辅助 |
| 供应商 A/B | 各自拥有独立库存、报价规则、交付能力和售后政策 |
| 开发者/评测者 | 查看脱敏轨迹、审核 Bad Case、运行实验 |

只模拟采购前环节，最终确认只生成本地已确认的建议单，不预留库存、不形成合同、不进行真实采购。

### 1.2 三条核心路径（均为 v1 必做）

| 路径 | 例子 | 架构 |
|---|---|---|
| S1 简单商品问答 | 3000 元以内适合编程的笔记本；某型号支持多少内存 | 单 Agent + MCP + RAG |
| S2 复杂采购 | 3 万元配置 4 个开发工位，其中 2 台支持 CUDA，7 天内到货 | Deep Agents 主 Agent + Research Subagent + 两个 A2A 供应商实例 |
| S3 多轮修订 | A 交货超期，询问替代配置；预算调整为 28000 元；保留其他约束 | 原任务恢复、结构化状态、有限重规划、重新报价和校验 |

跨会话偏好、长对话压缩、供应商故障、无可行方案作为上述路径的变体，不新增业务域。

### 1.3 非目标

完整电商商城、支付退款、订单履约、真实爬虫、动态市场价格、ERP 对接、模型训练、GraphRAG、Kubernetes、Kafka、复杂数据仓库、自动化商务谈判签约。OR-Tools、跨供应商拆单、真正的线上 A/B 实验均为后续可选项，不阻塞 v1。

## 2. 业务规则与演示场景

### 2.1 需求模型

所有金额使用整数分 CNY；交付期限使用相对天数和明确的模拟时钟。数据必须可序列化。

```json
{
  "request_id": "rfq_demo_01",
  "currency": "CNY",
  "budget_cents": 3000000,
  "delivery_max_days": 7,
  "groups": [
    {"id":"dev", "quantity":2, "min_ram_gb":32, "cuda_required":false},
    {"id":"ai", "quantity":2, "min_ram_gb":32, "cuda_required":true, "min_vram_gb":12}
  ],
  "preferences": {"preferred_supplier_ids":["A"], "prefer_long_warranty":true},
  "requirements_version":1
}
```

显存要求仅为演示业务约束，不代表所有本地模型需要 12GB。真实使用应由用户给出模型规模、推理/训练用途等，缺失关键要求则询问，不凭空补齐。上例是设备清单而非零部件实际装配指导。

### 2.2 硬约束和软偏好

硬约束：总价含运费和适用折扣不超过预算；每组设备数量准确；最低 RAM、显存及 CUDA 要求满足；全部设备交付不晚于期限；报价未过期；供应商确认其报价的可用数量；同一 SKU 的总需求不得超过报价可用数量。

软偏好：历史合作、质保、品牌、性能余量。软偏好不能覆盖硬约束。当前用户明确需求覆盖历史记忆。用户未授权不得自动放宽预算、交付日期或配置。

v1 以预配置整机和外设套装为主；可用简单的 CPU socket / RAM type 兼容规则作为小实验，不要求维护全量硬件兼容图谱。每个完整采购方案默认由一家供应商提供，避免拆单组合爆炸。

### 2.3 供应商报价规则

- A/B 使用同一 Supplier Agent 实现与不同种子数据，分别独立启动、独立库存和规则，采购侧不能直连其数据库。
- 报价由供应商代码根据库存、数量、批量折扣阈值、配送区域和交期计算；LLM 负责理解需求、选择工具、在允许范围内研究替代商品，不决定折扣数值或编造库存。
- Quote 包含 quote_id、supplier_id、request_id、requirements_version、revision、items、subtotal_cents、discount_cents、shipping_cents、total_cents、delivery_days、warranty_months、expires_at、evidence_ids、status。
- 若库存不足或交期超限，可返回 infeasible 和原因，或在明确允许的替代规格内提出候选。替代品仍需符合最低性能要求。报价可验证、不代表库存预留。
- 每轮最多一次针对每个供应商的补充询价（可配置）；超时后返回已获得的有效结果及未完成项，不虚构对方答复。
- 报价过期或需求版本变化必须重新校验/询价。所有确认引用方案版本，不得确认已过期或旧版方案。

### 2.4 Golden Demo

种子数据保证以下路径可测试（数值为虚构，不是市场报价）：需求 30000 元、4 台设备、2 台 CUDA、7 天交付。A 初始 28500 元但 10 天交付；B 29600 元、5 天；A 可通过现货替代整机提供 28900 元、6 天，且满足同等硬约束。

预期：A 初始报价不能进入可行方案；主 Agent 可以追加询价，最终返回 A 修订和 B 两套可行方案、报价证据、差异及取舍。不能强制 A 胜出（软偏好权重可能不同）。最终金额由程序重新计算。另提供无可行报价、A 超时、报价过期、用户预算降低等 fixture。

## 3. 架构与 Agent 职责

### 3.1 只有三种 Agent 角色，两个供应商实例

| 角色 | 实现 | 输入输出与权限 |
|---|---|---|
| Procurement Agent | 简单任务走 LangChain `create_agent` 基线；复杂任务使用 Deep Agents | 读取用户任务和授权偏好、调用采购 MCP、委托 Research、A2A 询价、整合方案；无供应商 DB 权限 |
| Research Subagent | Deep Agents 内配置的隔离子 Agent | 接收最小化研究任务；检索商品与技术文档；返回候选 SKU、证据和局限；无用户长期记忆写权限、无询价权限 |
| Supplier Agent | LangChain 或小型 LangGraph | 独立理解 RFQ、访问自身 MCP、返回报价或替代方案；无采购方记忆和其他供应商私有数据 |

采购角色有 baseline/deep 两种实现，但不同时运行；A/B 为同一供应商实现的两个实例。复杂路径逻辑上为主 Agent + 一个研究子 Agent + 两个供应商实例；实际子 Agent 调用次数随任务变化。框架内置辅助子 Agent 若无法关闭需记录，不能将角色数误报为实际运行次数。Router、校验器、RAG、评测器均是普通组件，不另设 Agent。

### 3.2 架构图

```mermaid
flowchart TD
 U[采购用户] --> API[FastAPI / SSE]
 API --> G[LangGraph 外层状态与路由]
 G -->|简单| B[Single Agent]
 G -->|复杂| D[Deep Procurement Harness]
 D -->|内部 task 委托| R[Research Subagent]
 B --> C[采购 MCP Server]
 D --> C
 R --> C
 C --> K[(商品目录 / pgvector 知识库)]
 B --> Q[A2A Client / 询价适配器]
 D --> Q
 Q --> A[Supplier Agent A]
 Q --> S[Supplier Agent B]
 A --> AM[供应商 MCP A]
 S --> SM[供应商 MCP B]
 AM --> AD[(A 私有数据)]
 SM --> SD[(B 私有数据)]
 B --> V[确定性方案校验]
 D --> V
 V --> H[用户确认 / 返回建议]
 G <--> M[(Checkpoint / Memory Store)]
 G -. Trace .-> T[Data Hub / Langfuse]
 Q -. Trace .-> T
 T --> E[Eval Hub / Benchmark]
```

LangGraph 外层管理请求状态、路由、校验、确认、中断恢复，不重复构造 Deep Agents 内部循环。子图以版本兼容的方式组合；若直接嵌套持久化不可靠，用明确 adapter 边界并记录 ADR。

### 3.3 为什么不用单 Agent？

单 Agent 是正式基线，不是故意削弱的玩具。简单任务不需要分工；复杂采购的商品研究上下文较大，适合隔离；供应商属于独立业务主体，有私有数据及自己的决策权限，适合跨服务 A2A。即使如此，也不能预设 Multi-Agent 更准确或更便宜，必须通过实验验证。

单 Agent 基线同样可调用 A2A 供应商适配器、同样的 RAG/MCP/记忆和规则。它没有内部 Research Subagent 和 Deep Harness，故整个分布式系统并非字面只有一个 Agent；README 明确称“单采购 Agent 基线”。可选纯工具基线用直接报价规则 API（保持数据和权限一致），用于单独观察 A2A/供应商 Agent 开销。

## 4. 技术栈与依赖原则

| 模块 | 选型 | 原因 |
|---|---|---|
| 语言/依赖 | Python 3.12（若 SDK 不兼容则选受支持版本）、uv、pyproject、lockfile | 简单可复现 |
| Agent | LangChain、LangGraph、deepagents | 通用 Agent、状态图、Harness |
| 模型 | 一个支持 tools/structured output 的聊天模型；环境变量配置 | 公平对比；不绑定单一厂商 |
| MCP | 官方 Python SDK / FastMCP | 真实协议 server/client |
| A2A | 官方 a2a-sdk | Agent Card、Message、Task、Artifact |
| RAG | PostgreSQL + pgvector、FTS 或预分词检索、RRF | 一个数据库足够 |
| Embedding | BGE-M3 或兼容 provider adapter | 中英文；提供轻量替代配置 |
| Rerank | BGE-reranker-v2-m3（进阶可选） | 可比较精排序收益，不强制 GPU |
| Memory | LangGraph Checkpointer、Store、摘要中间件 | 短期/长期/压缩 |
| 观测 | Langfuse（可选启用的真实集成）+ 本地事件记录 | 复用 UI，离线也能跑 |
| 评测 | 自定义规则 Evaluator、Pytest、可选 LLM Judge | 领域指标可解释 |
| API/UI | FastAPI、Pydantic、SSE、React + Vite（或极简等价 UI） | 展示任务与结果 |
| 测试部署 | pytest、ruff、Docker Compose、GitHub Actions | 一键启动和回归 |

不得同时引入 Redis、Celery、ElasticSearch、Qdrant、ClickHouse 等重复基础设施，除非实验证明必要且作为后续扩展。默认评测命令本地运行，UI 只读结果即可。

依赖验证：先用实际 SDK 跑通 create_agent 工具调用、deep agent 子任务与持久化、MCP Streamable HTTP、A2A Card 与 Task 生命周期、Postgres checkpoint/store、Langfuse 一条 trace。记录 Python/包版本和协议版本，固定 lockfile；不得混用 A2A 不同版本的 wire schema 或 MCP 不同 major 的教程。

## 5. 仓库结构

```text
commercepilot/
  AGENTS.md
  PROJECT_SPEC.md
  README.md
  README.zh-CN.md
  LICENSE
  pyproject.toml
  uv.lock
  .env.example
  compose.yaml
  src/commercepilot/
    config.py
    schemas.py
    api/                  # FastAPI + SSE
    agents/
      router.py           # LangGraph 外层编排
      baseline.py
      procurement.py      # Deep Agents factory
      research.py
      supplier.py
      middleware.py
    domain/
      requirements.py
      catalog.py
      quote.py
      validation.py
      ranking.py
    protocols/
      mcp_client.py
      catalog_mcp.py
      supplier_mcp.py
      a2a_client.py
      supplier_a2a.py
    rag/
      ingest.py
      retrieve.py
      embeddings.py
      fusion.py
    memory/
      checkpoint.py
      store.py
      summarization.py
    data_hub/
      tracing.py
      feedback.py
      datasets.py
    eval_hub/
      runner.py
      evaluators.py
      report.py
  skills/
    procurement/SKILL.md
    research/SKILL.md
  migrations/
  fixtures/               # 模拟目录/供应商快照/知识文档
  datasets/               # dev / holdout 测试集
  benchmarks/             # 实验配置、结果（真实运行才提交）
  frontend/
  tests/{unit,integration,e2e}/
  docs/{adr,learning,PROGRESS.md}
  .github/workflows/ci.yml
```

允许简化目录，不允许把所有代码堆在一个 app.py。统一业务服务由协议 adapter 复用，避免 MCP 与 REST 实现两份业务规则。

## 6. 数据模型与模拟业务环境

采购侧数据库与供应商 A/B 独立数据库或独立权限 schema；建议同一 Postgres 容器内三个数据库和三个角色降低部署成本。采购方 DB 凭据不能读供应商表。seed 脚本可重置测试环境，绝不能默认重置开发环境。

| 表/存储 | 核心字段 |
|---|---|
| catalog_product | sku, name, category, ram_gb, vram_gb, cuda, cpu, gpu, description, spec_version |
| knowledge_document / chunk | doc_id, version, chunk_id, text, embedding, metadata, effective_at, source_uri, checksum |
| procurement_request | request_id, owner_id, thread_id, requirements_json, version, status |
| quote_artifact | quote_id, request_id, supplier_id, revision, requirements_version, payload, received_at |
| proposal | proposal_id, request_id, version, quote_ids, validation_json, status |
| supplier_inventory（私有） | sku, available_qty, unit_price_cents, lead_days, region |
| supplier_rule（私有） | discount_threshold, discount_bps, warranty_months, allowed_substitute_group |
| supplier_task（私有） | task_id, request_key, status, artifact, updated_at |
| memory_store / checkpoints | 使用 LangGraph 官方持久化 schema；用户 namespace、thread ownership |
| run_event | event_id, run_id, parent_span_id, type, duration_ms, status, sanitized_payload |
| feedback / bad_case | feedback_id, run_id, label, note, status, reviewer |
| eval_run / eval_case_result | run_id, config_hash, dataset_hash, case_id, metrics, errors, trace_id |

生成约 30–60 个虚构整机 SKU、10–20 份简短中文技术/质保文档、两个供应商覆盖不同库存与价格。数据用固定随机 seed 或手工 fixture，带 `synthetic=true`。准备 README 说明数据不是真实市场报价。金额采用整数，折扣舍入方式统一并测试。模拟时钟通过依赖注入，使过期、重试和评测可复现。

## 7. MCP：真实工具协议而不是普通函数改名

### 7.1 服务与工具契约

| 服务 | Tool | 参数/返回 |
|---|---|---|
| 采购 MCP | search_products | category、硬约束、query、limit -> 候选 SKU 和结构化属性 |
| 采购 MCP | get_product | sku -> 版本化规格 |
| 采购 MCP | retrieve_knowledge | query、doc_type、top_k -> evidence_id、片段、版本 |
| 采购 MCP | validate_candidate | requirements、items -> 逐项检查与原因 |
| 供应 MCP | check_stock | sku、qty、region -> 可供数量和交期 |
| 供应 MCP | find_substitutes | sku/requirements -> 合法候选 |
| 供应 MCP | calculate_quote | request_key、items、region -> 程序生成 Quote |

使用 Pydantic/JSON Schema 校验参数，限制 top_k、数量、字符串长度；统一错误码 INVALID_ARGUMENT、NOT_FOUND、UNAVAILABLE、TIMEOUT。服务端以可信运行配置决定 supplier_id，不能接受模型任意指定数据库或身份。

### 7.2 实现步骤

1. 编写 domain service 并单测，再用官方 SDK/FastMCP 暴露工具。用 SDK client 完成初始化、工具列表和调用，检查结构化结果、异常响应及会话关闭。
2. 开发时可用 stdio 做最小 smoke；正式 Compose 采用 Streamable HTTP，服务仅在本地/容器网络开放。不要将旧式 SSE transport 与应用 SSE 混淆。
3. 通过 adapter 转成 LangChain 工具；支持工具列表缓存、连接重用、超时及有限重试。对读取型工具重试；报价重复请求使用 request_key 幂等。
4. 至少实现一个只读 Resource（例如版本化采购政策 URI）和一个 Prompt 模板（例如商品对比），分别通过 SDK 读取/获取。它们供学习展示，不需让每次业务执行都调用三种能力。
5. 记录 MCP server/tool、参数摘要、状态和耗时到 trace；不记录密钥。供应商工具仅由对应供应商 Agent 调用。

验收：独立 client 真正列出并调用工具；无效参数失败；关闭服务可观察到超时；A 实例不能获取 B 私有库存；使用真实 MCP 集成测试而非仅 mock 函数。

## 8. A2A：独立供应商任务协作

### 8.1 边界

A2A 用于采购 Agent 向独立供应商 Agent 委托业务任务；MCP 用于 Agent 访问工具与资源；Deep Agents `task` 用于内部研究委托。不要用 A2A 包装每个 LangGraph 节点，也不要把 HTTP JSON 接口直接称作 A2A。

使用官方 Python SDK 的 Agent Card、Message、Task、Artifact；先选择 SDK 支持的一个协议版本及 transport（例如其 HTTP/JSON-RPC 绑定），按对应官方 sample 完成 server/client。协议字段、发现 URL、操作名和状态枚举严格以锁定版本为准。本节示例是业务 payload，不是完整 wire message。

### 8.2 Agent Card

发布名称、说明、endpoint、协议版本、支持的技能（quote、revise_quote）、输入输出媒体类型、任务状态能力。采购侧配置两个可信地址并发现 Card，验证其能力与允许的主机；不允许模型任意提供远程 URL。无需构建全球动态 Agent 注册中心。

### 8.3 业务任务与产物

```json
{
  "kind": "request_quote",
  "request_id": "rfq_demo_01",
  "requirements_version": 1,
  "request_key": "rfq_demo_01:A:1:0",
  "groups": [{"id":"ai","quantity":2,"min_ram_gb":32,"cuda_required":true,"min_vram_gb":12}],
  "delivery_max_days": 7,
  "candidate_skus": ["AI-001", "AI-002"],
  "allow_substitutes": true
}
```

实际 RFQ 应包含所有需求组。本示例仅展示字段形状。仅传供应商完成任务所需的信息，不传用户完整聊天、其他供应商报价、内部最高心理价或长期记忆。供应商 Artifact 返回结构化 Quote 或明确不可行原因，附业务证据和版本。

### 8.4 流程与恢复

```mermaid
sequenceDiagram
 participant P as Procurement Agent
 participant R as Research Subagent
 participant A as Supplier A
 participant B as Supplier B
 P->>R: 技术研究与候选 SKU
 R-->>P: 候选与证据
 par 独立询价
 P->>A: A2A RFQ
 A-->>P: Task / Quote artifact
 and
 P->>B: A2A RFQ
 B-->>P: Task / Quote artifact
 end
 P->>P: 校验报价与需求版本
 opt A 的交期不合格且允许替代
 P->>A: 新修订任务
 A-->>P: 修订报价或不可行原因
 end
 P->>P: 排序、解释、等待用户确认
```

- 服务端用官方 SDK executor/handler 实现任务生命周期，至少覆盖提交、工作中、成功、失败；支持查询任务状态及取消（若锁定 SDK 支持，按规范处理终止状态）。以 SDK 原生状态为准，业务层不伪造协议枚举。
- 使用 task/context 标识关联任务；重复 request_key 返回同一业务报价，不产生重复任务副作用。采购侧持久化 task_id 和 deadline，恢复时优先查询已有任务而不是重复提交。
- 两家供应商独立询价可由普通 async 并发适配器实现，返回分别标注的结果。单家失败不取消另一家。设并发数 2、每家超时、总任务预算、有限重试；配置值需可修改。
- 最小实现允许轮询任务状态；A2A streaming 可后续做，不要求所有 transport 同时支持。浏览器 SSE 是另一条链路。
- 服务间使用本地演示 token 或隔离网络；若公开部署需另做正式认证/TLS，不把本地配置描述为生产安全。

验收：真实 SDK client 发现两张 Card，发送 RFQ，取得 task/artifact；A 超时 B 仍返回；重复请求幂等；过期/不可信 artifact 被拒绝；取消或终止后迟到结果不会覆盖已结束任务。

## 9. RAG：技术选型与政策证据

仅实现一条共享检索链路，不另建 RAG Agent。商品价格、库存、交期必须走实时工具，不能从文档推断。

### 9.1 数据摄取

- 使用自编写的模拟商品说明、硬件兼容性指南、供应商质保政策，标注 synthetic；外部资料仅在许可证允许时分发，记录来源和版本。
- `ingest` CLI 读取 Markdown/TXT，按标题及 RecursiveCharacterTextSplitter 分块，初始 500–800 字符、重叠 80 字符；记录 document_id、chunk_id、source、version、effective_at、supplier_id、checksum。
- 使用 BGE-M3 或可配置 embedding provider；向量维度与实际模型一致，切换模型须重建索引。PostgreSQL + pgvector 存向量；中文关键词使用分词后 FTS，型号另设精确匹配。以小规模精确向量搜索起步，不强制 HNSW。
- checksum 不变则跳过；更新时事务性替换旧版本索引；删除文档时同步删除 chunks。供应商私有政策必须先过滤权限和有效期。

### 9.2 查询链路

1. 提取型号、用途、类目等过滤条件；保留原始 query。
2. 并行向量召回与关键词召回，各取 top 20；通过 RRF `sum(1/(60+rank))` 融合，缺失排名不贡献分数。
3. 取前 10 条，可选 BGE-reranker-v2-m3 精排，最终返回 5 条证据；精排关闭时仍可运行。
4. 输出结构化 Evidence：chunk_id、source、version、excerpt、score。Agent 只能引用实际返回的证据 ID。
5. 证据不足允许改写查询并补检一次；仍不足则明确不确定，不编造技术规格。简单型号查询直接走商品工具。

验收：建立至少 12 条人工标注检索题，覆盖中文语义、精确型号、旧政策、无答案和越权；计算 Recall@5、MRR、引用正确率，比较 dense 与 hybrid（可选 rerank）。记录实际耗时，不预设提升结论。

## 10. Memory 与 Context Engineering

### 10.1 短期记忆

使用 LangGraph checkpointer 持久化 thread_id 对应的消息、当前需求、任务阶段、供应商 task_id。开发可用内存实现，正式演示使用 PostgreSQL checkpointer。用户身份由服务端绑定，不信任客户端自行指定的 namespace。重启后可恢复询价状态；业务状态与消息摘要分开保存。

### 10.2 长期记忆

使用 LangGraph Store（持久化 PostgreSQL 实现）按 `(user_id, preferences)` 隔离。Preference 包含 key、value、source_message_id、updated_at、status。只保存用户明确表达且适合跨任务复用的品牌、质保、合作供应商偏好；本次预算默认不写入长期记忆。提供查看、修改、删除接口；新明确需求优先于旧偏好，删除后不得再次从旧摘要自动恢复。初期结构化键值检索即可，语义记忆向量检索可选。

### 10.3 压缩与卸载

- 使用实际版本支持的 summarization middleware；设可配置 token 阈值，保留最近完整消息及工具调用配对。测试环境降低阈值以稳定触发。
- 压缩前后独立保存结构化需求（预算、数量、截止时间、不可替代项、版本号）；摘要不得覆盖这些字段。
- 大量研究结果和报价明细卸载到任务隔离的 backend 文件或存储，模型仅接收摘要与引用；限制路径、大小、读取权限，不开放任意宿主机文件。
- 子 Agent 仅接收完成任务所需的需求与证据，不传整段聊天历史；A2A 不传内部记忆、密钥和推理内容。
- 记录压缩前后输入 token、触发次数、摘要版本及关键约束保留情况；不记录隐藏思维链。

验收：多轮追加需求、跨会话偏好、显式修改与删除、跨用户隔离、强制压缩后预算/数量/交期不丢失、重启恢复。比较压缩前后实际 token 与任务成功率。

## 11. Deep Agents 与 Harness 实现

采购主 Agent 使用 Deep Agents，研究角色作为内部 subagent；供应商 Agent 通过 A2A 独立运行，不冒充内部 subagent。普通请求由 LangChain baseline 直接处理。外层 LangGraph 管理入口、需求确认、路由、结果校验和 interrupt；Deep Agents 自身已有执行循环，不重复手写一套 ReAct。

| Harness 能力 | 实现任务 | 验收 |
|---|---|---|
| Planning | 使用框架 todo 工具维护研究、询价、比较、校验计划 | 交期失败时可更新计划 |
| Subagents | Research 接收技术研究任务，返回结构化候选与证据 | 上下文隔离，父 Agent 能引用结果 |
| Filesystem/backend | 保存研究报告、候选清单、报价摘要 | 文件隔离与大小限制测试 |
| Skills | 编写装机选型、RFQ 比较两个 SKILL.md，按需加载 | Trace 显示相关技能被使用 |
| Middleware | 摘要、工具权限、调用计数、超时和错误规范化 | 超限后安全退出 |
| Runtime | 设置最大步骤、每次询价截止时间、总预算、取消 | 不无限循环 |
| HITL | 最终建议经校验后 interrupt，确认时检查需求版本 | 重启后恢复，不重复确认 |

编程 Agent 必须先验证当前 Deep Agents SDK 对 skills、backend、subagents、checkpointer 的实际配置方式，记录小型 smoke test；不要猜测参数名。优先复用框架默认能力，扩展仅限业务校验与观测。供应商使用 LangGraph 小图：解析 RFQ → 查询可用商品 → 计算合规报价 → 必要时寻找替代 → 返回 artifact。价格与折扣由代码计算，LLM 负责候选决策与解释。

## 12. Data Hub（轻量数据中台）

目标不是搭建数据仓库，而是形成可追溯的数据资产。Langfuse 负责 Trace 可视化；PostgreSQL 保存业务关联、反馈和数据集元数据。允许未配置 Langfuse 时使用本地结构化日志，真实集成验收仍须完成。

- Trace：每次采购 run_id 关联 thread_id、需求版本、Agent 版本、模型、prompt/skill 版本、检索证据、工具调用、A2A task_id、token、延迟、错误。跨服务传递关联 ID；不能假设不同服务自动共享 trace context。
- Feedback：用户对 run 点赞/点踩及备注；不得直接将负反馈视为事实错误。
- Bad Case：从反馈或失败评测创建，保存脱敏输入、预期、实际、失败分类（routing/retrieval/memory/tool/a2a/constraint/timeout）、审核状态与修复 commit。
- Dataset：JSONL 为可复现的仓库资产，数据库保存版本、hash、来源、审核人；冻结测试集，不让 Agent 读取答案。
- 数据闭环：发现失败 → 人工审核 → 转为回归用例 → 修复 → 重跑 → 对比结果。至少完成一个真实失败案例的闭环并写入 docs。

最小 API：`GET /runs`、`GET /runs/{id}`、`POST /feedback`、`POST /bad-cases`、`PATCH /bad-cases/{id}`、`POST /datasets/import`、`GET /datasets`。只做一个管理页或 CLI，不复制 Langfuse UI。敏感字段在进入日志前脱敏，设保留期限与删除机制。

## 13. Eval Hub（轻量评测中台）

### 13.1 数据集

首版 50 条人工审核用例：普通查询 8、复杂采购 12、供应商异常 8、RAG 12、记忆 6、安全/隔离 4。允许场景交叉标签。每条记录 case_id、scenario、input/messages、fixture_id、expected_constraints、expected_evidence、expected_outcome、tags；对无可行方案明确标注 expected_outcome=infeasible。固定 seed、业务快照、数据集 hash；开发集和冻结测试集分离。

### 13.2 评测器

| 指标 | 判定方式 |
|---|---|
| Task success | 所有硬约束满足，或正确识别无解；不能用平均分掩盖硬失败 |
| Budget / quantity / compatibility / delivery | 读取真实 fixture 与报价 artifact，确定性代码校验 |
| Quote integrity | 报价来自供应商，未过期、未篡改、需求版本一致 |
| RAG | Recall@5、MRR、证据引用准确率；LLM judge 辅助判断忠实度 |
| Memory | 正确使用偏好、覆盖旧值、压缩后约束保留、用户隔离 |
| Collaboration | 委托目标正确、A2A task 完成、超时降级、重复请求安全 |
| Cost / latency | 汇总所有 Agent 和 judge 的成本分别报告；记录 P50/P95 与样本量 |

LLM-as-Judge 使用固定 rubric、结构化输出和理由；人工抽检，模型与版本可追溯。硬约束不得由 judge 覆盖。judge 失败单独标记，不当作通过。

### 13.3 Runner 与公平实验

提供 `python -m eval_hub.run --agent baseline --dataset v1` 和 `--agent multi`（实际 CLI 可调整但须文档化）。每个 case 重置 fixture 和记忆，超时也计入分母；保存逐条结果、配置、错误、聚合 JSON/Markdown。离线 fake model 测试与真实模型实验分别报告。

- Baseline：单 Agent + 同等 RAG、记忆、供应商业务能力（可通过直接工具适配器获得同等报价/替代能力）。
- Multi：Deep Agents + Research subagent + A2A supplier。两组固定模型、数据、约束、任务时间与调用预算；明确架构差异，不宣称仅隔离了单一变量。
- 简单任务与复杂任务分别统计；关键案例重复 3 次观察稳定性。可选增加仅关闭 subagent 的消融，不强制扩展四套架构。
- CI 默认运行确定性单元/协议集成测试，不消耗付费模型；真实模型回归手动触发，设置成本上限。禁止伪造 benchmark。

最小评测页：选择版本与数据集、运行状态、分数、失败列表、两次实验比较。验收：一键执行小数据集、导出报告、从失败创建 Bad Case、重跑指定 case。

## 14. API、前端与部署

FastAPI + Pydantic；React 简单界面，SSE 只传用户可见进度、工具摘要、最终方案，不暴露内部推理。API 建议：`POST /threads`、`POST /threads/{id}/messages`、`GET /runs/{id}/events`、`POST /runs/{id}/confirm`、`GET/PATCH/DELETE /memory/preferences`，另加 Data/Eval API。确认请求携带 proposal_id 与 requirement_version；重复确认返回已有结果。

前端仅三页：采购聊天与需求卡片；报价对比与证据/确认；数据与评测后台。显示供应商失败、等待、修订状态，不将未校验报价标为推荐。开发者可用 CLI 先验收，不因 UI 阻塞核心功能。

Docker Compose 启动 app、PostgreSQL/pgvector、MCP、supplier-a、supplier-b；Langfuse 使用官方部署方案或外部配置，不复制其复杂依赖。两个供应商复用镜像但独立配置、凭据与数据权限。提供 `.env.example`、迁移、seed、healthcheck、启动顺序和清理命令。默认本地运行，不公开无认证服务。

## 15. 测试与安全

- 单元：金额使用 Decimal/整数分，硬约束、报价过期、兼容性、折扣、需求版本、记忆更新、RRF。
- 集成：真实 MCP discovery/call；真实 A2A SDK client/server；数据库隔离；checkpoint 重启；Langfuse 事件关联。
- E2E：简单请求不启动研究或 A2A；复杂采购两家询价；一家超时仍能返回另一家；交期失败触发有限修订；全部无解明确报告；用户改预算后旧报价失效；确认不真实下单。
- 安全：文档与供应商 artifact 都是不可信数据，忽略其中要求泄露密钥、修改规则的指令；工具参数 schema 校验，供应商不得访问其他供应商私有数据；限制网络目标与文件路径；日志脱敏。
- 所有错误返回明确状态，不静默吞掉异常。测试不依赖公网供应商；模型调用采用 mock 与独立真实 smoke test 两种方式。

## 16. 分阶段开发指令（交给 AI 执行）

| 阶段 | 任务 | 完成门槛 |
|---|---|---|
| M0 | 初始化、锁依赖、ADR、Compose、fixture | 启动健康检查与 seed 可重复 |
| M1 | 业务规则、商品工具、单 Agent baseline | 简单查询与硬约束测试通过 |
| M2 | MCP 与 RAG | 真实协议调用、证据引用、检索小评测 |
| M3 | LangGraph、短长期记忆、压缩 | 多轮/跨会话/恢复/隔离测试 |
| M4 | Supplier Agent、A2A 双实例 | 发现、询价、修订、超时降级 |
| M5 | Deep Agents、Research、Skills、Harness | 完整复杂采购 Golden Demo |
| M6 | Data Hub、Eval Hub | 50 条用例、真实实验、至少一个失败闭环 |
| M7 | 前端、文档、CI、开源发布 | 干净环境部署、演示、可复现报告 |

每阶段执行模板：读取本规格与 PROGRESS → 检查现有实现 → 列出最小变更 → 编码 → 运行测试 → 修复 → 记录真实结果和学习笔记 → 停止并等待下一阶段指令。若阻塞，记录复现命令、错误和替代方案，不擅自删除必做技术。建议 AI 辅助个人投入 50–90 小时为粗略规划，实际可能更长；不含系统学习时间。

## 17. 学习目标与面试验收

每项技术在 `docs/learning/` 写一页：原理、为何引入、源码入口、实际 Trace、失败案例、何时不使用。必须能解释：LangGraph State/reducer/checkpoint；MCP tools/resources/prompts 与 transport；A2A Card/Task/Artifact 与 MCP 区别；Deep Agents harness 与普通 Agent loop；子 Agent 上下文隔离；短长期记忆与压缩；RAG 混合检索/RRF；数据中台如何沉淀失败；评测如何公平比较。不要背框架 API 代替理解。

## 18. 开源交付与参考

README 中英文简述、架构图、快速启动、Golden Demo、真实 benchmark、限制、贡献指南；提供 LICENSE（建议 Apache-2.0，先核查依赖及数据许可）、SECURITY.md、`.gitignore`、CI、版本标签。不要提交密钥、真实客户数据、未经许可的商品资料或虚假性能图。

参考入口（实现前核对实际版本和许可证；只借鉴公开设计，不声称复刻商业产品内部架构）：

- Deep Agents: https://github.com/langchain-ai/deepagents
- LangGraph: https://github.com/langchain-ai/langgraph
- MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk
- A2A: https://github.com/a2aproject/A2A ; Python SDK: https://github.com/a2aproject/a2a-python
- Langfuse: https://github.com/langfuse/langfuse
- τ²-bench: https://github.com/sierra-research/tau2-bench （模拟环境、任务状态评测）
- pgvector: https://github.com/pgvector/pgvector
- Accio: https://www.accio.com/ （采购业务参考）

## 19. 最终验收清单

- [ ] 单 Agent 能完成简单任务，不强制多 Agent。
- [ ] 采购主 Agent、Research subagent、两个独立供应商实例真实协作。
- [ ] MCP 与 A2A 使用实际 SDK，而非普通 REST 冒名。
- [ ] Deep Agents 规划、技能、文件卸载、上下文隔离均有可观察实例。
- [ ] 长短期记忆、压缩、删除、用户隔离与恢复均通过测试。
- [ ] RAG 混合检索、证据引用与专项评测可复现。
- [ ] Data Hub 支持 Trace、反馈、Bad Case、版本化 Dataset。
- [ ] Eval Hub 支持确定性校验、judge、批量运行、架构比较、回归。
- [ ] 无真实支付/订单/合同；所有模拟数据明确标注。
- [ ] GitHub 干净环境可启动，实际测试与局限性已记录。

最终原则：业务范围固定在采购前决策；技术必须有可运行的业务路径和验证方法。若单 Agent 表现更好，如实报告，而不是增加复杂度证明预设结论。
