# CommercePilot 交付进度

## 维护 · 运营问答多对话 · 2026-12-10

- 网页使用持久工作流，支持新建、切换、刷新恢复、按页加载和删除对话。每轮记录提问时间、模型和实际用量，按对话汇总。显示屏归入显示器，库存追问沿用该线程上一次经营查询的实际范围。
- 删除使用线程锁，事务内同时隐藏会话并使待确认提案失效。旧独立问答按已有运行记录展示。审计数据留在本地 PostgreSQL。[学习笔记](learning/06-persistent-revision.md#网页多对话时间与用量)

| 实际命令 | 结果 |
| --- | --- |
| `uv sync --locked`、`uv run --locked ruff check src tests`、`node --check`（两个前端模块）、`git diff --check` | 退出 0。开发时修正 import 排序和一行 SQL 长度。 |
| `uv run --locked pytest -q --tb=short`（隔离 PostgreSQL 18 与 pgvector） | 退出 0，52 项通过。首次定向复跑发现时区格式断言比较的是字符串，改为比较时间点后通过。云用量测试使用模拟服务回执。 |
| `node --input-type=module -`（Chrome DevTools） | 退出 0。核对两条对话、逐轮时间、刷新恢复、显示器追问、删除和 390 px 布局。 |
| `uv run --locked python -`（独立库升级演练） | 退出 0。从迁移 005 升级，将新迁移重复执行两次，核对旧问答、用量、时间及删除。 |

剩余事项是对话删除目前采用逻辑删除，本地审计记录仍会保留。界面验收使用离线模型。

## 维护 · 质量与评测工作台 · 2026-12-10

- 左侧新增「质量与评测」，包含运行筛选、详情、工具轨迹与反馈，以及评测报告、逐题期望和实际值、Trace 及 Bad Case 回归链接。
- 运营问答继续独立执行，每条问答写入当前浏览器会话的运行列表。评测页通过新审核角色只读访问独立评测库，评测执行和审核动作沿用 CLI。配置见 [README](../README.zh-CN.md#质量与评测)，隔离设计见 [ADR](adr/0010-isolated-data-eval-hub.md#工作台只读评测)。
- 本机加载 `dev:v1`、`holdout:v1`、`regression:v1`，并在独立库复现了预算千分位失败，验证修复、建立 Bad Case 后标记为已验证。独立问答和评测验收使用离线模型。[复查笔记](learning/09-data-eval-hub.md#在工作台复查修复)

| 实际命令 | 结果 |
| --- | --- |
| `uv sync --locked`、`uv run --locked ruff check src tests`、`node --check`（两个前端模块）、`git diff --check` | 最终均退出 0。Ruff 最初提示两行测试过长，调整后通过。 |
| `uv run --locked pytest -q --tb=short`（原生 PostgreSQL 18 + pgvector 隔离实例） | 退出 0，51 项通过。另单跑两项 M7 接口集成测试，退出 0。 |
| `uv run --locked python -m commercepilot migrate` 与 `uv run --locked python -m commercepilot.eval_hub.runner prepare` / `datasets-import` | 分别完成经营库迁移和独立评测库准备，退出 0。 |
| `runner run --dataset regression:v1 --case reg_grouped_revision_amount --agent baseline`（各自 Git worktree） | `b15edfc` 退出 1，实际为 `needs_input`。`90cf2d7` 退出 0，为 `awaiting_confirmation`。`bad-case-create` 与四次 `bad-case-update` 均退出 0。 |
| `node --input-type=module -`（Chrome DevTools） | 最终退出 0。验证记录、筛选、提交反馈、失败与通过报告及两条 Trace。首次移动端检查发现详情网格溢出，收紧网格列后 390 px 下通过。 |

## 维护 · 工作台模型选择与用量显示 · 2026-12-10

- 「运营 Agent」标题下增加模型选择与用量栏。工作台请求按服务端配置的模型列表路由，切换后使用对应的用量计数器。持久会话继续使用服务端默认模型。[设计记录](adr/0011-deepseek-model-usage.md)
- 浏览器中的旧页面仍显示「云端模型」，即使状态接口已经返回用量。页面改为重新获取 HTML，脚本和样式用内容摘要生成 URL。用户刷新后可以获取本次界面更新。
- 本机工作台已加载 `deepseek-flash`、`deepseek-v4-pro` 和离线演示。旧进程最后累计 1,469 token，服务重启后各模型从零开始。云模型推理路由使用模拟回执验收，实际 DeepSeek 验证只读取模型列表。

| 实际命令 | 结果 |
| --- | --- |
| `uv sync --locked`、`uv run --locked ruff check src tests`、`node --check src/commercepilot/retail/web/operations.js`、`git diff --check` | 最终均退出 0。修正集成测试中一行过长的断言。 |
| `uv run --locked pytest -q --tb=short`（隔离 PostgreSQL 18 实例） | 退出 0，51 项通过。回归验证未知模型被拒绝、两种云模型分别计数、离线用量为零、持久会话默认模型计数。 |
| `uv run --locked --env-file .env python -` | 用 `httpx` 验证 DeepSeek 模型列表，HTTP 200，包含两个候选 ID。用相同环境启动本机工作台，验证状态和版本化脚本。 |
| `node --input-type=module -`（Chrome DevTools） | 退出 0。核对下拉框和用量栏，切换离线模型发送样例并获得 482 件结果，390 px 视口无水平溢出。 |

## 维护 · DeepSeek 接入与工作台模型用量 · 2026-12-10

- 通过现有 OpenAI 兼容适配器接入 `deepseek-flash`。工作台在「运营问答」展示当前模型和进程内累计 token。计数依据服务商回执，重启归零，缺回执单独计数。
- 中英文 README 提供本机 `.env` 配置和启动步骤，提交的 `.env.example` 保留空白配置。密钥文件仅在本机，Git 已忽略。
- 学习记录与统计口径见 [ADR 0011](adr/0011-deepseek-model-usage.md)。复核命名工具调用时确认需要对 DeepSeek 显式关闭思考模式。实际账单仍由服务商控制台提供。

| 实际命令 | 结果 |
| --- | --- |
| `uv sync --locked` | 退出 0，沿用现有依赖锁。 |
| `uv run --locked --env-file .env python -` | 退出 0，最小 SDK 探针成功调用命名工具，用量回执 281 token。 |
| `curl` 请求 `/operations/ask` 与 `/operations/status`，再用 Chrome DevTools 验证工作台 | 退出 0。真实键盘问答返回 482 件，工作台显示 `deepseek-flash` 与 387 token（输入 362、输出 25）。390 px 视口无水平溢出。 |
| `uv run --locked pytest -q --tb=short`（设置隔离 PostgreSQL 的两项测试 DSN） | 最终退出 0，51 项通过。一次复验误用系统 PATH 中缺少 pgvector 的 PostgreSQL 14，退出 1。显式选择原生 PostgreSQL 18 后通过。 |
| `uv run --locked ruff check src tests`、`node --check src/commercepilot/retail/web/operations.js`、`git diff --check` | 均退出 0。 |

## 维护 · 逐文件导览与源码注释 · 2026-12-09

- [仓库逐文件导览](REPOSITORY_GUIDE.md)覆盖 111 个 Git 跟踪文件，链接到实际路径，并提供大促试算、Agent 取证、动态修订和评测四条阅读路线。
- 为 14 个 Python 模块解释预算预占、候选裁剪、库存扣减、证据权限、研究复用和评测隔离等关键约束。对比修改前后的 Python AST，结果一致。
- `uv sync --locked`、`uv run --locked ruff check src tests`、`git diff --check` 和目录及链接核对均退出 0。最初的 Ruff 检查发现一行注释过长，拆行后通过。在独立原生 PostgreSQL 18.7、pgvector 0.8.7 上执行 `uv run --locked pytest -q`，最终退出 0，50 项通过。

## V4.1 M8 · 双语开源交付与干净检出验收 · 2026-12-09

- 发布完整中英文 README、Apache 2.0 许可证和安全说明。README 覆盖架构、原生启动、Golden Demo、动态修订、评测、实验结果和产品限制。
- 从 GitHub 克隆到独立目录，取入发布候选。使用新虚拟环境和新的业务、评测、测试库。验收环境为 Apple M2、8 GiB、macOS 26.4.1、Python 3.12.16、PostgreSQL 18.7 和 pgvector 0.8.7。
- 排查修复了空环境中 PostgreSQL 的 locale 启动错误。复现命令、资源观察及许可证核对见 [M8 学习笔记](learning/10-clean-checkout-release.md)。

| 实际命令 | 结果 |
| --- | --- |
| `git clone`、`uv python install 3.12`、`uv sync --locked` | 最终退出 0。首次空缓存下载反复重试后主动中止，退出 143。通过本机代理、下载并发二和 120 秒 HTTP 超时重试安装成功。 |
| `env -i … sh scripts/retail-db.sh start`、`migrate`、`seed`（两次）、`knowledge-ingest`、`health`、`mcp-smoke` | 最终均退出 0。修复前 PostgreSQL 未继承 locale，原生启动退出 1。两次 seed 校验了幂等性。 |
| `ask`、`promotion`、`campaign`、`ask --agent multi`、模拟复盘、`rag-eval` | 均退出 0。键盘销量 482 件，Golden Demo 三策略通过预算和组合毛利校验，multi 执行三个研究角色。 |
| `uv run --locked uvicorn` 和 README 的 HTTP 示例 | 工作台、OpenAPI、健康检查、报告与情景读取返回 200。旧提案确认返回 409，新提案确认返回 200。结束时停止 API。 |
| `python -m commercepilot.eval_hub.runner prepare`、`datasets-import`、`run` | 均退出 0。离线开发集 20/20、冻结留出 40/40、指定回归 1/1。 |
| `uv run --locked pytest -q`、`uv run --locked ruff check src tests`、`sh -n scripts/retail-db.sh`、`git diff --check`、`sh scripts/retail-db.sh stop` | 均退出 0。50 项测试通过，含 PostgreSQL 集成测试，原生数据库已停止。 |

M8 验收通过，V4.1 里程碑交付完成。真实模型表现沿用 M7 记录。

## V4.1 M7 · Data Hub、Eval Hub 与失败回归 · 2026-12-09

- 新增运行列表、按 owner 提交反馈、结构化 Trace 查看，以及隔离的版本化数据集、逐次试验、审阅和 Bad Case 生命周期。工作流和检索沿用现有入口，评分使用独立成交 SQL、冻结政策和库存、预算与三情景的整数重算。
- 冻结 20 条开发、40 条留出及 1 条回归用例。独立评测库离线验收 61/61，另运行 dense 与 hybrid 开发集检索对照。千分位修订失败经审核写入回归，修复后通过且旧建议确认被阻断，Bad Case 状态为 `verified`。
- 真实 Qwen Plus 对照分简单查询和跨品类大促，各模式各 3 次，共 17/18。multi 大促有 1 次模型服务错误，已保留失败结果。三种模式均返回方案的 2 轮大促数值一致。统计和 Trace 见 [M7 学习笔记](learning/09-data-eval-hub.md)。

| 实际命令 | 结果 |
| --- | --- |
| `uv sync --locked`、`runner prepare`、`runner datasets-import`（三个 split） | 均退出 0。原生 PostgreSQL 18.7、pgvector 0.8.7，锁文件无新增依赖。首次指定 case 时漏设应用 DSN，退出 1；补设后开始正式试验。 |
| `runner run --dataset dev:v1`、`holdout:v1`、`regression:v1`，另以 `--retrieval dense` 重跑开发集 | 修复后均退出 0，默认 hybrid 20/20、40/40、1/1，dense 开发集 20/20。JSON 与 Markdown 均已生成。 |
| `runner run --dataset regression:v1 --case reg_grouped_revision_amount`、`runner bad-case-create`、`runner bad-case-update`、`runner trace` | 同用例修复前退出 1，修复后退出 0。建案、审核、收录、关联修复、复验和读取 Trace 均退出 0。 |
| `runner run --live --repeats 3 --case dev_keyboard` 与 `--case dev_golden`，分别使用三种 Agent；随后 `runner compare` | 五组退出 0。multi 大促组退出 1（2/3），两组架构对照命令退出 0，保留逐次结果。 |
| `uv run --locked pytest -q --tb=short`（隔离 PostgreSQL）、`uv run --locked ruff check src tests`、`git diff --check` | 均退出 0，50 项测试通过。 |

表中 `runner` 指 `uv run --locked python -m commercepilot.eval_hub.runner`。
M7 交付。下一阶段 M8 负责干净环境复现和开源交付。[M7 ADR](adr/0010-isolated-data-eval-hub.md)

## V4.1 M6 · 三个按需研究子 Agent · 2026-12-09

- 新增 `multi`。跨两个及以上类目、至少三天的大促，通过 Deep Agents 原生 `task` 委托经营分析、市场研究和供应链。角色使用独立上下文、只读 MCP 工具和版本化 Skill，固定在主 Agent 的同一个冻结快照。营销历史、政策和 Promotion Planning Skill 由主 Agent 处理。
- 主子角色共享运行预算，峰值并发二。一次有明确缺口的补查后提交报告。父工具调用、查询、引用、耗时和用量进入 trace。角色超时会留下结构化报告和降级提示，确定性校验通过的草稿仍可进入本地确认。
- 四 SKU 手算测试中，笔记本跟价且开放 65 件优惠导致乐观情景缺货率为 714 基点，超过 500 基点上限。结果拒绝该优惠，引用竞品查询与供应查询，并保留原价方向。
- Golden Demo 通过 60 SKU、50 万元、七天、组合毛利率至少 15% 的验收。预算降至 35 万元并排除 `KEY-D` 后，三位专家调用从 3 次降为 0 次，旧提案确认返回 409。独立库存更新将 `LAP-A` 从 65 件改为 30 件，刷新后只重跑供应链；经营、市场和营销报告显式重新绑定，新提案可确认。

同快照离线对照 18/18 通过，真实 Qwen Plus 对照 6/6 通过。三种模式的合规方案及情景数值一致。真实对照中三种模式的简单经营查询均为 1 次模型调用、1 次 MCP 调用、0 次委托，均返回 482 件。

| Qwen Plus 大促单次样本 | 模型／MCP 调用 | 输入／输出 token | 子任务／峰值并行 | 端到端耗时 |
| --- | ---: | ---: | ---: | ---: |
| `baseline` | 1／3 | 584／33 | 0／0 | 2.73 秒 |
| `deep_single` | 6／3 | 11,976／576 | 0／0 | 16.43 秒 |
| `multi` | 16／6 | 23,965／783 | 3／2 | 22.65 秒 |

`multi` 的输入 token 中，主 Agent 为 16,372，经营分析为 2,337，市场研究为 2,688，供应链为 2,568。三份报告均为 `ok`。单次真实对照衡量的是该样本的编排成本，延迟与成功率的分布留到 M7 评估。

| 实际命令 | 结果 |
| --- | --- |
| `uv run --locked python "$test_dir/sdk_probe.py"` | 退出 0。两个原生编译子任务均执行，最小子图的消息与父级隔离，运行上下文正确传入。 |
| `uv run --locked python -m commercepilot migrate`、`seed`、`knowledge-ingest` | 隔离测试库和对照库均通过。原生 PostgreSQL 18.7、pgvector 0.8.7。首次配置对照库时漏传管理员 DSN，退出 1；补传后退出 0。 |
| `uv run --locked python -m commercepilot ask --agent multi '双十一跨品类大促，预算50万元，整体毛利至少15%'` | 离线退出 0，三份报告成功、峰值并行二，三种策略均通过。 |
| `uv run --locked python -m commercepilot seed-inventory-revision`、`knowledge-ingest --snapshot-id retail-v1-2026-10-31-inventory-v2` | 均退出 0，成功导入并索引固定的库存修订快照。 |
| `uv run --locked python -m commercepilot harness-compare --trials 3`（离线）及 `--trials 1`（Qwen Plus） | 最终结果见上。早期云端试跑发现模型提前请求后续工具以及角色达到查询上限，分阶段固定工具选择和报告提交后重跑。 |
| `uv sync --locked`、`uv run --locked pytest -q --tb=short`（设置隔离库 DSN）、`uv run --locked ruff check src tests`、`git diff --check` | 均退出 0，47 项通过。开发中一次工作流依赖查询触及 PostgreSQL 语句时限，改用有限窗口日聚合；另一次运行暴露 SDK 在运行时解析类型的要求，改为实际导入后重跑。 |

M6 交付。M7 继续独立 Eval Hub、更多标注用例、受控消融和延迟分布评估。[M6 ADR](adr/0009-native-specialist-delegation.md) · [M6 学习笔记](learning/08-specialist-delegation.md)

## V4.1 M5 · Deep Agents 单运营 Harness · 2026-12-09

- 以 `deepagents==0.7.46` 实现可选 `deep_single`，保留 M4 基线默认入口。大促使用原生待办、按需读取 Promotion Planning Skill、查询历史活动和营销政策、在隔离虚拟文件中保存及回读资料，再交给同一个确定性引擎。两种模式共用 Skill v1.0.0 与候选域。
- 关闭默认通用子 Agent 和专业委托，限制工具白名单、虚拟文件路径、文件大小、模型与 MCP 调用、token 和耗时。费用按配置估算，未知价格显示 `unknown`。trace 记录已执行步骤、模型可见工具、文件和证据引用。真实验证中子 Agent 调用数为 0。
- 使用同快照验证 M4 接续、复用与确认。换用 M5 执行时，35 万元和 SKU 排除修订复用原四份报告，仅重新请求优化器；旧提案确认仍被阻断。

| Qwen Plus 隔离对照，每个格 3 次 | 通过 | 模型／MCP 调用 | 平均输入 token | 平均端到端耗时 |
| --- | ---: | ---: | ---: | ---: |
| M4 基线 · S1 经营查询 | 3/3 | 1／1 | 250 | 1.50 秒 |
| M5 Harness · S1 经营查询 | 3/3 | 1／1 | 985 | 1.47 秒 |
| M4 基线 · S3/S4 大促比较 | 3/3 | 1／3 | 584 | 2.45 秒 |
| M5 Harness · S3/S4 大促比较 | 3/3 | 6／3 | 11,858 | 11.69 秒 |

两种模式的三种可行策略及模拟数值一致。这批样本体现了待办、文件和工具编排的额外模型开销。离线对照的 12 次运行也全部通过。首次云对照误与政策冲突回归测试共用库，基线有一次正确返回 `needs_review`，随后新建独立基准库并重跑上表。

| 实际命令 | 结果 |
| --- | --- |
| `uv run --with 'deepagents==0.7.46' python sdk_probe.py`、`uv add 'deepagents==0.7.46'`、`uv sync --locked` | 最终均退出 0。实际模型工具绑定确认移除了委托和写入工具；以 `TodoListMiddleware` 显式接入待办，Skill 目录使用合规的连字符命名。 |
| `uv run --locked python -m commercepilot migrate`、`seed`、`knowledge-ingest` | 均退出 0，原生 PostgreSQL 18.7、pgvector 0.8.7。30 天键盘销量保持为 482 件。 |
| `uv run --locked python -m commercepilot ask --agent deep_single '双十一跨品类大促，预算50万元，整体毛利至少15%'` | 离线和真实模型最终均退出 0。首轮真实调用触及图步数上限；随后由独立的模型／工具预算和阶段白名单控制复杂任务。 |
| `uv run --locked python -m commercepilot harness-compare --trials 3` | 离线及真实模型隔离对照均退出 0，`same_feasible_decision=true`。 |
| `uv run --locked pytest -q`（设置隔离库 DSN）、`uv run --locked ruff check src tests`、`git diff --check` | 均退出 0，44 项通过。 |

M5 通过验收。下一阶段 M6 将增加经营、市场和供应链三个按需子 Agent 及相应角色 Skill。[M5 ADR](adr/0008-deep-single-harness.md) · [M5 学习笔记](learning/07-deep-single-harness.md)

## V4.1 M4 · 持久会话、动态修订与人工确认 · 2026-12-09

- 单运营 Agent 覆盖 S1–S6。PostgreSQL checkpoint 保存线程、需求版本和待确认状态，重启后可通过相同的本地会话令牌接续。结构化预算、排除名单、活动时间和毛利等硬约束独立于摘要。长结果存到按线程授权的 `app` 产物表，报告、情景和可核查事实可按运行读取。
- 实测预算从 50 万元降到 35 万元并排除 `KEY-D`，需求升为第 2 版。经营、市场、供应、营销四份报告复用，MCP 工具调用从 3 次降为 1 次，旧提案确认返回 `409`。新版批准后可以重复提交同一个决定，返回相同结果。
- 固定库存更新使 `LAP-A` 数量从 65 变为 30。旧快照确认返回 `409`。刷新后重算供应报告和模拟，其余三个领域核对依赖后重新绑定到同一新快照。确认还会再次校验政策冲突与硬约束。跨用户读取线程、报告、原始产物或确认均失败。长期偏好可查看、修改、删除。
- Qwen Plus 做了两组各 4 轮的经营问答，均正确返回 482 件。最后一轮主模型输入从 1,025 降至 678 token。4 轮主模型输入合计从 3,374 降至 2,887；两次摘要另用 514 个输入 token，计入后合计 3,401。该小样本记录了压缩开销和任务成功率。

| 实际命令 | 结果 |
| --- | --- |
| `uv run --with 'langgraph-checkpoint-postgres==3.2.1' python sdk_probe.py`、`uv add 'langgraph-checkpoint-postgres==3.2.1'`、`uv sync --locked` | 最终均退出 0。已验证跨连接从 checkpoint 恢复中断、Postgres Store 写读删和原生摘要。初版摘要探针因必需模型参数缺失退出 1，修正后通过。 |
| `uv run --locked python -m commercepilot migrate`、`seed`、`knowledge-ingest` | 均退出 0。使用原生 PostgreSQL 18.7 与 pgvector 0.8.7，验证库使用临时 Unix socket 和 55442 端口。库存更新由隔离测试调用相同的 seed 实现。 |
| `uv run --locked uvicorn commercepilot.retail.api:create_app --factory --host 127.0.0.1 --port 8767`，按 README 的 `curl` 执行创建、修订及确认 | 退出 0。旧版确认 HTTP 409，新版确认 HTTP 200。进程完成后正常关闭。 |
| `uv run --locked python cloud_memory.py` | 最终退出 0，实际用量见上。初次云端验证发现异步连接池跨事件循环，以及同步客户端由 SDK 共用；调整后由短生命周期调用关闭自己的异步客户端。 |
| `uv run --locked pytest -q`（配置隔离库测试 DSN）、`uv run --locked ruff check src tests`、`git diff --check` | 均退出 0，35 项通过。 |

M4 通过验收。持久化能力由 FastAPI 与 CLI 请求示例验收。M5 将验证 Deep Agents 单 Agent Harness 及促销规划 Skill。[M4 ADR](adr/0007-durable-retail-workflow.md) · [M4 学习笔记](learning/06-persistent-revision.md)

## V4.1 M3 · MCP、RAG 与单运营 Agent · 2026-12-09

- 单 Agent 已覆盖 S1 经营问答、S2 常规直降、S3 大促、S4 策略比较和 S6 复盘。真实 stdio MCP 提供 15 个工具、版本化政策 Resource 和活动研究 Prompt。工具调用记录查询 ID、状态和耗时。S3／S4 返回同快照活动历史、政策证据和三个通过独立校验的策略。
- RAG 将 20 份固定文档索引至 pgvector 和中文预分词 FTS，支持 dense、RRF hybrid 及云端嵌入。集成测试验证领域／所有者／版本过滤、注入文本作为数据处理，以及显式政策条款冲突返回 `needs_review`。
- S6 固定需求重放结果可复现。均衡计划基准销售额为 1,424,005.24 元，模拟执行为 1,504,267.84 元。真实 Qwen Plus 调用完成 S3／S4，并使用 `text-embedding-v3` 返回了五条营销证据。

| 检索对照 | Dense Recall@5／MRR | Hybrid Recall@5／MRR | 引用有效率 | 无答案样例 |
| --- | --- | --- | --- | --- |
| 离线 n-gram | 1.00／1.00 | 1.00／1.00 | 两路 1.00 | 两路通过 |
| 云端 `text-embedding-v3` | 1.00／0.95 | 1.00／0.95 | 两路 1.00 | 两路通过 |

评测共 11 条，其中 10 条有证据目标。离线两路平均约 4 ms，云端两路一次实测约 258／279 ms。最初云模型阈值 0.35 误召回一个无答案问题，核对相似度后改为可配置的 0.45 并重跑。数据集为开发样本，当前对照未观察到 hybrid 的准确度优势。

| 实际命令 | 结果 |
| --- | --- |
| `uv run --no-project --python 3.12 --with 'mcp==1.30.0' python sdk_probe.py`、`uv add 'mcp==1.30.0'`、`uv sync --locked` | 均退出 0。最初用裸 `dict` 的实验未获得预期结构化输出，换成有值类型的字典后，真实工具、资源与 Prompt 均通过。 |
| `uv run --locked python -m commercepilot migrate`、`seed`、`knowledge-ingest`、`mcp-smoke` | 均退出 0。使用 PostgreSQL 18.7 和 pgvector 0.8.7 的临时原生隔离实例验证。 |
| `uv run --locked python -m commercepilot rag-eval` | 离线与云端两次均退出 0，结果见上表。 |
| `uv run --locked python -m commercepilot ask '双十一跨品类大促，预算50万元，整体毛利至少15%'`、`ask '对比双十一增长均衡利润三种策略，预算50万元，组合毛利至少15%'`、`ask '复盘双十一大促，预算50万元，整体毛利至少15%'` | 退出 0。大促返回 `feasible`，复盘返回 `ok`。 |
| `uv run --locked pytest -q`（配置隔离库测试 DSN）、`uv run --locked ruff check src tests`、`node --check src/commercepilot/retail/web/operations.js`、`git diff --check` | 均退出 0，31 项通过。 |

M3 通过验收。政策冲突校验覆盖显式单品毛利底线和活动期限条款。M4 将实现持久状态、记忆和动态修订、提案版本失效及人工确认。[M3 ADR](adr/0006-mcp-rag-agent.md) · [M3 学习笔记](learning/05-mcp-rag-baseline.md)

## V4.1 M2 · 确定性大促决策引擎

- 新增 `campaign` CLI。在同一只读事务冻结经营销量、库存、竞品报价、结构化政策与需求参数，计算无促销基线及增长、均衡、利润三种策略的悲观、基准、乐观情景。每个结果含逐日销量、需求、补贴、缺货和期末库存。模型假设、权重、冻结参考尺度、证据和版本随结果返回。
- 用全额兑换预算、单品政策、三情景组合毛利及乐观情景重点 SKU 缺货上限筛选方案。独立校验器重新计算并模拟最终提案。搜索区分有限候选域确认不可行与截断后未找到。运行在 `observability` 记录输入 hash 和各策略结果。
- 四 SKU 手算得到两件商品合计最大补贴 11,000 元。模拟确认笔记本跟价且开放 65 件优惠会使乐观情景缺货率超过 5%。小样本独立穷举中三个策略的目标差均为零。完整 60 SKU 搜索有截断，以下结果均为已校验的可行方案。

| 60 SKU，50 万元预算，7 天 | 最大补贴（元） | 预算余量（元） | 三情景最低组合毛利率 | 乐观情景重点 SKU 缺货比例 |
| --- | ---: | ---: | ---: | ---: |
| 增长 | 79,190.16 | 420,809.84 | 25.23% | 0% |
| 均衡 | 71,182.16 | 428,817.84 | 25.58% | 0% |
| 利润 | 65,965.76 | 434,034.24 | 25.63% | 0% |

| 实际命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/private/tmp/commercepilot-uv uv sync --locked --offline` | 退出 0，无依赖变更。 |
| `initdb`、`pg_ctl ... start`、`createdb commercepilot_retail_m2_test` | 均退出 0，启动使用私有 Unix socket 和 55440 端口的临时原生实例。已有应用数据库首次连接退出 1，随后确认此前的实例已停止。 |
| `uv run --locked python -m commercepilot migrate`、`seed`、`health`（临时库） | 均退出 0，PostgreSQL 18.7、pgvector 0.8.7，固定样本 hash 与 M0 一致。 |
| `uv run --locked python -m commercepilot campaign --start 2026-11-05 --campaign-days 7 --budget-cents 50000000 --min-portfolio-margin-bps 1500`（两次） | 均退出 0，JSON 除 `run_id` 外相同。两次均记录执行事件，所有策略合规。 |
| 同一 `campaign` 命令将预算改为 `35000000` 并添加 `--exclude KEY-D --requirements-version 2` | 退出 0，三个策略均通过，排除 `KEY-D`，计算 hash 随输入变化。 |
| `uv run --locked pytest -q -s tests/test_decision.py` | 退出 0，7 项通过，输出独立穷举的目标差。 |
| `uv run --locked pytest -q`（设置隔离库测试 DSN） | 退出 0，28 项通过，包含 M1 回归和 60 SKU 决策结果的独立数据库核对。 |
| `uv run --locked ruff check src tests`、`git diff --check`、`sh -n scripts/retail-db.sh` | 均退出 0。 |

M2 通过 CLI 验收。下一阶段 M3 将接入真实 MCP、RAG 与单 Agent 的大促和复盘路径。版本化建议的持久化、报告复用与旧建议确认阻断留到 M4。详见 [决策引擎 ADR](adr/0005-campaign-decision-engine.md) 和 [M2 学习笔记](learning/04-campaign-decision.md)。

## V4.1 M1 · 经营查询、直降试算和前端

- 当前应用统一使用 V4.1 业务，替换网页、API、CLI 和示例。移除历史采购原型的运行代码与旧 Docker 定义，原数据库数据保留。
- 成交、销售额、毛利、销量变化、库存覆盖、流量转化和竞品最低有效价来自原生 PostgreSQL。页面提供经营总览、运营问答和直降试算。
- 按最大兑换数量校验预算、单品毛利、活动期限、政策排除与安全库存。草稿返回快照、政策版本、金额及工具 trace。
- 隔离原生 PostgreSQL 验收的 `pytest -q` 退出 0，10 项通过。含独立 SQL 参考、折扣舍入、库存阈值、缺失竞品、毛利和预算边界、工具及权限。
- Qwen Plus 真实工具调用退出 0，查询键盘近 30 天经营指标，结果为 482 件；默认仍可用离线演示模型。
- 本机 Chrome 自动化验收退出 0，覆盖总览、类目与窗口切换、运营问答、直降排除和毛利阻断，并确认 390 px 界面无水平溢出以及旧 API 返回 404。旧采购容器已停用，旧 PostgreSQL 历史仍可读。
- 见 [设计记录](adr/0004-operating-metrics-and-discounts.md) 和 [学习笔记](learning/03-revenue-and-discount.md)。

### M1 收尾验收 · 2026-12-08

- 已修复评审发现的约束丢失。问答以 3 天处理「活动最多 3 天」，对不支持的档位、重复条件及部分无法解析的条件返回 `needs_input`。SKU 排除由直降表单和 CLI `--exclude` 处理，问答检测到排除要求后提示使用表单。
- 直降 API 请求体和嵌套经营范围拒绝未知字段。传入 `min_portfolio_margin_bps` 或未知查询范围字段时返回 `422`。
- 本次测试使用 Apple Silicon macOS 上的 PostgreSQL 18.7 和 pgvector 0.8.7，在临时私有 Unix socket 的独立实例中运行。Qwen Plus 与 Chrome 验收沿用本节上方的历史结果，本次使用离线演示模型和真实数据库复测 CLI 与 API。

| 实际命令 | 结果 |
| --- | --- |
| `UV_CACHE_DIR=/private/tmp/commercepilot-uv uv sync --locked --offline --reinstall` | 退出 0。重装锁定依赖，修复目录迁移后 `pytest`、`uvicorn` 的旧解释器路径。 |
| `initdb -D "$test_dir/pgdata" --encoding=UTF8 --locale=C --auth-local=trust --auth-host=scram-sha-256`、`pg_ctl -D "$test_dir/pgdata" -l "$test_dir/postgres.log" -w -o "-h '' -k $test_dir -p 55439 -c shared_buffers=32MB -c max_connections=12" start`、`createdb -h "$test_dir" -p 55439 commercepilot_retail_m1_test` | 均退出 0。`test_dir` 表示本次临时目录。 |
| `uv run --locked pytest -q`（设置隔离库的 `COMMERCEPILOT_RETAIL_TEST_*_DSN`） | 退出 0，20 项通过，包含约束回归和实际 FastAPI 入口验证。 |
| `uv run --locked ruff check src tests`、`git diff --check`、`sh -n scripts/retail-db.sh` | 均退出 0。 |
| `uv run --locked python -m commercepilot ask '最近30天键盘销量和库存'` | 退出 0，返回 482 件。 |
| `uv run --locked python -m commercepilot ask '键盘直降 10%，预算 2 万元，活动最多 3 天'` | 退出 0，草稿为 3 天。 |
| `uv run --locked python -m commercepilot ask '键盘直降 5.5%，预算 2 万元'` | 退出 0，状态为 `needs_input`，无草稿。 |
| `uv run --locked python -m commercepilot promotion --category keyboard --budget-cents 2000000 --start 2026-11-05 --campaign-days 7 --discount 10 --exclude KEY-D` | 退出 0，最大补贴 648,396 分，候选为 `KEY-003`、`KEY-015`。 |

M1 收尾完成。下一阶段为 M2 的逐日模拟、三策略和三情景、组合毛利及缺货校验。常规直降继续使用现有有限折扣档位和确定性预算校验。学习实验见 [M1 学习笔记](learning/03-revenue-and-discount.md)。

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
