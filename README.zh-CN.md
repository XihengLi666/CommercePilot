# CommercePilot · 电商大促智能决策平台

[English](README.md) · [V4.1 项目规格](PROJECT_SPEC.md) · [交付进度](docs/PROGRESS.md) · [逐文件导览](docs/REPOSITORY_GUIDE.md)

CommercePilot 是自营数码电商的本地经营决策模拟器。工作台支持经营问答、常规直降、大促规划、策略比较、动态修订和模拟复盘。4 个品类、60 个 SKU 和 180 天业务历史由固定种子生成。仓库内的订单、流量、竞品价格、库存、政策与评测样本均为合成数据。输出为建议和本地草稿，确认不会产生交易或修改经营快照。

## 架构

`CLI / FastAPI → LangGraph 工作流 → 运营 Agent → stdio MCP → PostgreSQL / pgvector`

- `baseline` 使用 LangChain 单 Agent，`deep_single` 使用 Deep Agents 单 Agent，`multi` 在复杂大促中按需委托经营、市场、供应链三个角色。营销规划由主 Agent 和 Promotion Planning Skill 负责。
- 同一决策引擎负责预算、商品毛利、组合毛利、库存与缺货约束，独立校验器复核提案。金额使用 CNY 整数分，比例使用基点，活动和销量窗口按 Asia/Shanghai 业务日历。
- LangGraph 使用 PostgreSQL 保存会话和确认检查点。运行轨迹、业务快照和评测预期按权限隔离。评测 Runner 用独立 SQL 和规则复核业务结果。

## macOS 原生启动

准备 [Homebrew](https://brew.sh/)。默认使用 Python 3.12 从锁文件安装，并使用离线模型和嵌入。快速启动、迁移、fixture 和评测命令均从仓库根目录运行。测试、评测和 API 例中的 shell 命令可分段执行，使用同一个 PostgreSQL socket 时请在新终端重新设置 `PGHOST` 和 `PGPORT`。

```bash
git clone https://github.com/XihengLi666/CommercePilot.git
cd CommercePilot
brew install uv postgresql@18 pgvector jq
uv python install 3.12
uv sync --locked
sh scripts/retail-db.sh start
export PGHOST="/tmp/commercepilot-retail-$(id -u)" PGPORT=55433
uv run --locked python -m commercepilot migrate
uv run --locked python -m commercepilot seed
uv run --locked python -m commercepilot knowledge-ingest
uv run --locked python -m commercepilot health
uv run --locked python -m commercepilot mcp-smoke
```

在同一终端启动 API。其他 CLI 和 HTTP 示例可在另一个终端执行。

```bash
uv run --locked uvicorn commercepilot.retail.api:create_app --factory --host 127.0.0.1 --port 8766
```

打开 [运营工作台](http://127.0.0.1:8766/) 或 [API 文档](http://127.0.0.1:8766/docs)。工作台按类目和时间筛选成交、毛利、库存及积压标记。运营 Agent 可用自然语言访问相同指标，直降表单可指定活动窗口、单品毛利下限和排除 SKU。

数据库 `commercepilot_retail` 通过私有 Unix socket 访问，数据目录在 `.commercepilot/retail/pgdata`。应用身份可读业务表，运行轨迹单独写入 `observability`。连接已有 PostgreSQL 可设置 `COMMERCEPILOT_RETAIL_ADMIN_DSN` 和 `COMMERCEPILOT_RETAIL_DSN`。

## 接入自己的模型和 API Key

默认工作台可以离线运行。使用 DeepSeek 时，先在 [DeepSeek 控制台](https://platform.deepseek.com/api_keys)创建 API Key，并按上文启动数据库。在仓库根目录创建本机配置文件。

```bash
cp -n .env.example .env
chmod 600 .env
```

编辑 `.env` 中的三项，把最后一项替换成你自己的 API Key。

```dotenv
COMMERCEPILOT_MODEL=deepseek-flash
# 可选，同一个 API 端点与密钥下的候选模型。
# COMMERCEPILOT_MODEL_OPTIONS=deepseek-v4-pro
COMMERCEPILOT_MODEL_BASE_URL=https://api.deepseek.com
COMMERCEPILOT_MODEL_API_KEY=replace_with_your_own_key
```

在终端设置数据库 socket，再用 `--env-file` 显式加载 `.env` 启动 API。

```bash
export PGHOST="/tmp/commercepilot-retail-$(id -u)" PGPORT=55433
uv run --locked --env-file .env uvicorn commercepilot.retail.api:create_app --factory --host 127.0.0.1 --port 8766
```

打开工作台的 **运营问答**，通过 **当前模型** 为下一条问题选择已配置的云模型或本地演示。左侧 **历史对话** 支持新建、切换和删除，刷新后可恢复已选对话。回答下方显示每轮模型与用量，提问时间按上海时间显示。顶部按对话汇总服务商回执，包括主 Agent、专业研究和摘要调用。缺少回执的调用单独标记，已保存的用量可跨服务重启读取。实际账单以服务商控制台为准。

已有工作台先按原数据库连接运行 `uv run --locked python -m commercepilot migrate`，再重启 API。旧独立问答可在历史中查看，旧记录的问答范围与时间以当时保存的数据为准。删除会从运营问答和运行列表隐藏该对话、阻断后续访问，并使待确认草稿失效。审计记录仍保存在本地数据库。

`.env` 已被 Git 忽略。仓库只提交空白模板，密钥保存在本机服务端。如果密钥已公开，去服务商控制台撤销并换新。

## CLI 示例

```bash
uv run --locked python -m commercepilot snapshot
uv run --locked python -m commercepilot metrics --category keyboard --days 30
uv run --locked python -m commercepilot ask '最近30天键盘销量和库存怎么样？'
uv run --locked python -m commercepilot promotion --category keyboard \
  --budget-cents 2000000 --start 2026-11-05 --campaign-days 7 --discount 10 --exclude KEY-D
```

默认用本地演示模型，近 30 天固定样本的键盘销量为 **482 件**。配置 `COMMERCEPILOT_MODEL`、`COMMERCEPILOT_MODEL_API_KEY`，以及兼容端点所需的 `COMMERCEPILOT_MODEL_BASE_URL`，即可启用云端工具调用。这些是进程环境变量，项目不会自动加载 `.env`。真实模型负责选择受限工具，SQL 和直降校验负责数值。启用时查询文本会发送至配置的模型服务。

常规直降草稿按全额兑换占用补贴预算，校验单品政策毛利、活动期限和安全库存。大促的组合毛利、缺货情景和策略优化通过下面的 `campaign` 命令运行。

问答支持明确的直降档位、开始日、活动天数和单品毛利下限。例如「键盘直降 10%，预算 2 万元，活动最多 3 天」按 3 天试算。未指定的开始日、天数和折扣会随结果标出默认值。需要排除 SKU 时使用直降表单或 CLI 的 `--exclude`。如果问答无法解析显式条件，会先要求澄清。结构化 API 遇到未知字段会返回 `422`。

## M2 大促 Golden Demo

启动并导入原生数据库后运行。配置为 60 个 SKU、50 万元补贴、7 天活动、组合毛利率至少 15%。

```bash
uv run --locked python -m commercepilot campaign \
  --start 2026-11-05 --campaign-days 7 --budget-cents 50000000 \
  --min-portfolio-margin-bps 1500 > /tmp/commercepilot-golden.json
```

JSON 包含无促销基线、增长／均衡／利润三种策略，以及每种策略的悲观／基准／乐观情景、逐日销量和库存、预算余量、缺货和证据。命令无需模型凭据。可重复指定 `--category` 和 `--exclude`。用 `--profile profit --weights-bps 2000 6500 1500` 可以指定利润策略及销售额、毛利、清理率三项权重。实测结果和手算实验见 [M2 学习笔记](docs/learning/04-campaign-decision.md)。

## M3 单 Agent、MCP 与 RAG

```bash
uv run --locked python -m commercepilot mcp-smoke
uv run --locked python -m commercepilot ask '最近30天键盘销量、库存和促销政策'
uv run --locked python -m commercepilot ask '双十一跨品类大促，预算50万元，整体毛利至少15%'
uv run --locked python -m commercepilot ask '对比双十一增长均衡利润三种策略，预算50万元，组合毛利至少15%'
uv run --locked python -m commercepilot ask '复盘双十一大促，预算50万元，整体毛利至少15%'
uv run --locked python -m commercepilot rag-eval
```

`mcp-smoke` 会启动 stdio 子进程，验证经营查询工具、版本化政策资源和活动研究 Prompt。大促问答会返回历史活动、政策证据和三种策略。复盘用同一冻结输入及固定种子的隔离需求重放，比较计划指标与模拟执行结果。

默认通过本地固定中文 n-gram 向量运行 dense／hybrid 检索。要使用兼容云端 Embedding API，配置 `.env.example` 中的 `COMMERCEPILOT_EMBEDDING_*` 环境变量并重跑 `knowledge-ingest`，然后以同一配置启动 API 或运行 CLI。云模式会发送模拟知识内容和检索查询。评测输出 Recall@5、MRR、引用校验、无答案及延迟。[M3 学习笔记](docs/learning/05-mcp-rag-baseline.md)

## M4 动态修订与人工确认

升级已有数据库时先运行 `uv sync --locked` 和 `uv run --locked python -m commercepilot migrate`，再启动 FastAPI。以下命令使用 `curl` 和 `jq`，从干净的基础快照生成草稿、修订和确认。

```bash
BASE=http://127.0.0.1:8766
TOKEN=$(curl -fsS -X POST "$BASE/sessions" | jq -er .token)
AUTH="Authorization: Bearer $TOKEN"
THREAD=$(curl -fsS -X POST "$BASE/threads" -H "$AUTH" | jq -er .thread_id)
FIRST=$(curl -fsS "$BASE/threads/$THREAD/messages" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"message":"双十一跨品类大促，预算50万元，整体毛利至少15%"}')
REVISED=$(curl -fsS "$BASE/threads/$THREAD/messages" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"message":"预算降至35万元，排除 KEY-D"}')
printf '%s\n' "$REVISED" | jq '{status, requirements_version, proposal, report_refs}'
RUN=$(printf '%s' "$REVISED" | jq -er .run_id)
CONFIRM=$(printf '%s' "$REVISED" | jq -c '{proposal_id: .proposal.proposal_id, requirements_version}')
curl -fsS "$BASE/runs/$RUN/confirm" -H "$AUTH" -H 'Content-Type: application/json' -d "$CONFIRM"
```

持有同一令牌可以在服务重启后继续会话。修订也可传入 `revision` 对象和 `expected_requirements_version`。`GET /runs/{run_id}/reports` 和 `/scenarios` 分别读取研究报告和模拟情景；`GET /threads/{thread_id}` 读取结构化需求及待确认提案。在对话里发送「复盘本次活动」可对当前冻结计划做模拟复盘。确认接口只记录本地草稿的审批结果。

`GET`、`PATCH` 和 `DELETE /memory/preferences` 管理同一令牌的跨会话偏好，例如 `{"category":"keyboard"}`，删除用 `?key=category`。通过 `COMMERCEPILOT_SUMMARY_TRIGGER_TOKENS` 可调节摘要阈值，默认 1800 个估算 token。隔离实验中可运行 `uv run --locked python -m commercepilot seed-inventory-revision` 启用新的库存样本，再发送 `{"revision":{"refresh_snapshot":true}}` 看报告重新绑定。该命令会改变持久工作流后续读取的活动快照。[M4 学习笔记](docs/learning/06-persistent-revision.md)

## M5 Deep Agents 单 Agent

启动并导入知识索引后，可以用同一问题选择 M4 基线或 M5 Harness。

```bash
uv run --locked python -m commercepilot ask --agent deep_single \
  '对比双十一增长均衡利润三种策略，预算50万元，组合毛利至少15%'
uv run --locked python -m commercepilot harness-compare --trials 3
```

设置 `COMMERCEPILOT_AGENT_VARIANT=deep_single` 后启动 FastAPI，可在已有的 M4 线程、修订和人工确认路径上使用 M5。默认模式仍为 `baseline`。复杂请求会使用原生待办、按需读取 Promotion Planning Skill、查询历史活动和营销政策、把证据写入任务虚拟文件并回读，然后调用同一个决策引擎。简单查询直接调用业务工具。

结果中的 `harness` 记录模型、工具、MCP 调用、token、技能版本、文件引用和执行限制。默认关闭委托、宿主文件访问和命令执行。模型单价未知时费用标为 `unknown`；提供 `.env.example` 中的输入／输出单价和可选费用上限后，Harness 会按该费率判断是否继续调用。[M5 学习笔记](docs/learning/07-deep-single-harness.md)

## M6 三个按需研究子 Agent

```bash
uv run --locked python -m commercepilot ask --agent multi \
  '双十一跨品类大促，预算50万元，整体毛利至少15%'
uv run --locked python -m commercepilot harness-compare --trials 3
```

选择 `multi` 时，至少覆盖两个类目且活动不少于三天的大促会委托经营分析、市场研究和供应链三个角色，最多同时运行两个。简单经营查询和常规直降由主 Agent 处理。主 Agent 使用 Promotion Planning Skill，查询历史活动及适用政策，再交由决策引擎计算价格、数量、补贴和缺货风险。

设置 `COMMERCEPILOT_AGENT_VARIANT=multi` 后启动 FastAPI，可沿用上面的修订与确认流程。运行返回角色发现、查询 ID 和降级提示，完整报告位于 `GET /runs/{run_id}/reports`。同快照预算修订可以复用已有调查。切换到库存修订快照时，可执行 `knowledge-ingest --snapshot-id retail-v1-2026-10-31-inventory-v2`，使知识依赖和权限均匹配的报告继续复用。

`harness-compare` 在同一快照上运行 `baseline`、`deep_single` 和 `multi`，报告数值一致性、分角色 token、子任务次数及并行度。实测与限制见 [M6 学习笔记](docs/learning/08-specialist-delegation.md)。

## M7 Data Hub 与评测

业务会话持有人可调用 `GET /runs?limit=20&offset=0` 查询自己的运行，并向
`POST /runs/{run_id}/feedback` 提交 `{"rating":4,"note":"模拟反馈"}`。使用 M4 的
Bearer 会话令牌。评测答案、结果和失败审核保存在仅管理身份可读写的 `evaluation` schema。

评测使用原生 PostgreSQL 的独立数据库。沿用快速启动的 `PGHOST` 和 `PGPORT`。

```bash
"$(brew --prefix postgresql@18)/bin/createdb" commercepilot_eval_local
export COMMERCEPILOT_EVAL_ADMIN_DSN='dbname=commercepilot_eval_local'
export COMMERCEPILOT_EVAL_APP_DSN='dbname=commercepilot_eval_local user=commercepilot_retail_app'
uv run --locked python -m commercepilot.eval_hub.runner prepare
for split in dev holdout regression; do
  uv run --locked python -m commercepilot.eval_hub.runner datasets-import \
    "$split:v1" "datasets/$split/v1.jsonl" --reviewer 'local-review'
done
uv run --locked python -m commercepilot.eval_hub.runner run --dataset dev:v1 \
  --agent baseline --output .commercepilot/eval/dev-baseline
uv run --locked python -m commercepilot.eval_hub.runner run --dataset regression:v1 \
  --case reg_grouped_revision_amount --output .commercepilot/eval/regression
```

`--output` 生成 JSON 和 Markdown。`report RUN_ID` 可重新导出，`trace TRACE_ID` 可查看本地轨迹。
`compare RUN_ID RUN_ID [RUN_ID]` 对照同问题、模型、快照及运行限制下的不同 Agent。
真实模型运行使用 `--live`，可配置 `--max-model-calls`、`--max-tokens` 和
`--max-cost-cny-micros`，金额上限需同时配置输入与输出单价。默认离线。评测用例全部通过时
`run` 退出 0，有失败、错误、超时或预算跳过时退出 1，并照常写入报告。

审核人可通过 `bad-case-create --result-id RESULT_ID` 从报告的失败行建案，通过
`bad-case-update` 推进审核、回归收录、修复和验证。命令、实测与限制见
[M7 学习笔记](docs/learning/09-data-eval-hub.md)。

## 质量与评测

在本机工作台左侧打开 **质量与评测**。先在「运营问答」发送一个问题，再点回复下的 **查看本次运行与反馈**。可以核对模型、Agent 模式、快照、工具查询 ID 和 token，然后给这次运行评分。浏览器保存本地会话令牌，运行和反馈随会话归属。登录时使用的 API 会话也可以继续用原有接口查询自己的运行。

「评测与回归」使用上节准备好的独立评测库。升级已有数据库时，在相同 PostgreSQL socket 下运行 `uv run --locked python -m commercepilot migrate` 更新经营库，运行 `uv run --locked python -m commercepilot.eval_hub.runner prepare` 更新已配置的评测库。将下面一行加入本机 `.env`，然后按快速启动的 `--env-file .env` 方式重启工作台。数据库名与实际使用的评测库一致。

```dotenv
COMMERCEPILOT_EVAL_REVIEW_DSN='dbname=commercepilot_eval_local user=commercepilot_eval_review'
```

CLI 跑完后，在「评测与回归」点 **刷新**，选一条评测，再点具体用例。可以核对期望和实际值、查看两种 Trace，并从已有 Bad Case 进入失败评测和验证结果。工作台使用只读审核角色读取报告。启动评测和推进审核状态仍使用 CLI。预算千分位的案例和命令见 [M7 学习笔记](docs/learning/09-data-eval-hub.md#实际回归--预算千分位)。

## 验证与停止

真实 SQL 集成测试使用独立数据库。首次测试前创建专用数据库并配置连接。两条测试 DSN 均需设置，否则 PostgreSQL 集成测试会跳过。

```bash
"$(brew --prefix postgresql@18)/bin/createdb" commercepilot_retail_test
export COMMERCEPILOT_RETAIL_TEST_ADMIN_DSN='dbname=commercepilot_retail_test'
export COMMERCEPILOT_RETAIL_TEST_DSN='dbname=commercepilot_retail_test user=commercepilot_retail_app'
uv run --locked pytest -q
uv run --locked ruff check src tests
```

退出 API 使用 Ctrl+C。停止原生 PostgreSQL 用 `sh scripts/retail-db.sh stop`。

## 实验结果与限制

- [M7 评测](docs/learning/09-data-eval-hub.md)的 20 条开发、40 条冻结留出、1 条回归用例在离线基线上全部通过。千分位预算修订通过失败记录、审核、修复和指定用例重跑得到验证。
- Qwen Plus 的三个 Agent 模式在两个业务样例上各运行三次，共 17/18 通过。多 Agent 大促有一次模型服务错误。两个三种模式均返回结果的大促试验数值一致。样本用于对照编排成本和运行结果，未验证多 Agent 对业务质量的提升。
- 促销只模拟单 SKU 直降。折扣候选、响应参数和需求情景来自固定配置；有限搜索不保证全局最优。复盘指标来自隔离的需求重放。
- 工作台面向本机演示。建议按文档绑定回环地址，使用私有 PostgreSQL socket。云模型和检索需在有凭据时显式启用，只提供合成数据。硬件观察与从干净检出的验收记录见 [M8 学习笔记](docs/learning/10-clean-checkout-release.md)。

## 许可证和安全

项目源码、文档和仓库内的合成样本采用 [Apache 2.0](LICENSE)。安装的依赖由各自的许可证约束。
安全问题请按 [安全说明](SECURITY.md) 报告。
