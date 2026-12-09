# M7 · 用失败结果验证评测闭环

## 从业务运行到评测报告

- 应用调用原有的工作流、检索和受限工具。业务 API 通过 owner 检查授权查询与记录反馈，运行响应保留工作流及 Agent 的 Trace 关联。
- 管理员导入 JSONL 并冻结版本。评测进程只持应用身份，逐次生成独立的 owner 和 thread。评分器根据固定证据、独立成交 SQL 和冻结价格／库存／政策重新核对结果。
- 每次试验先落状态、配置和版本，再运行受限子进程，最后保存结果。执行超时、评测器异常和预算跳过各自保留。覆盖率为已执行除以计划，成功率只以已执行为分母。JSON 保留逐次用量、引用及产物 ID，Markdown 适合人工复查。

```bash
uv run --locked python -m commercepilot.eval_hub.runner datasets
uv run --locked python -m commercepilot.eval_hub.runner report "$EVAL_RUN_ID" \
  --output .commercepilot/eval/review
uv run --locked python -m commercepilot.eval_hub.runner trace "$TRACE_ID"
uv run --locked python -m commercepilot.eval_hub.runner compare "$BASELINE" "$DEEP_SINGLE" "$MULTI"
```

对本地业务库审阅 Trace 或建案时显式配置 `COMMERCEPILOT_DATA_ADMIN_DSN`。评测试验本身使用
README 的隔离评测库。业务库的 run ID 与评测库的 result ID 均可作为各自库里的建案来源。

## 实际回归 · 预算千分位

同一用例输入先创建键盘大促，再请求「预算改为350,000元」。修复前进入 `needs_input`，
需求留在第 1 版。Trace 中的工作流状态与评测失败相符。首次需求与修订原先使用不同的数字
规范化流程，后者把逗号后的部分留为未识别条件。修复后进入 `awaiting_confirmation`，
预算为 35,000,000 分，需求升至第 2 版，旧建议确认被拒绝，四份相关报告全部复用。

| 环节 | 可追溯记录 |
| --- | --- |
| 修复前 | `b15edfc`，评测 `0a17a4cf-27c6-435c-b8c8-16cf801007fe`，Trace `87a149d7-fc47-4fe3-b58c-d7469b546337` |
| 人工审核字段与回归 | Bad Case `b4ca977b-1ea6-488c-91bc-b809e4ee88a8`，`regression:v1 / reg_grouped_revision_amount` |
| 修复后 | `90cf2d7`，评测 `3aca9da7-e9f6-4bce-9870-f95fdbe294ae`，Trace `6310737f-902b-4956-a5f9-653376e63fd6`，Bad Case 状态 `verified` |

```bash
uv run --locked python -m commercepilot.eval_hub.runner bad-case-create \
  --category routing --description '千分位预算修订返回待澄清' --result-id "$FAILED_RESULT_ID"
uv run --locked python -m commercepilot.eval_hub.runner bad-case-update "$BAD_CASE_ID" reviewed \
  --reviewer local-review --root-cause '修订和首次请求的数字规范化流程不同'
uv run --locked python -m commercepilot.eval_hub.runner bad-case-update "$BAD_CASE_ID" \
  regression_added --case reg_grouped_revision_amount
uv run --locked python -m commercepilot.eval_hub.runner bad-case-update "$BAD_CASE_ID" fixed \
  --fix-commit "$FIX_SHA"
uv run --locked python -m commercepilot.eval_hub.runner run --dataset regression:v1 \
  --case reg_grouped_revision_amount
uv run --locked python -m commercepilot.eval_hub.runner bad-case-update "$BAD_CASE_ID" verified \
  --result-id "$PASSED_RESULT_ID"
```

## 在工作台复查修复

本机的「质量与评测」可从 Bad Case 直接打开失败运行与通过的回归，并逐项查看期望、实际和关联 Trace。用约定的冻结快照分别执行原提交 `b15edfc` 和修复提交 `90cf2d7`，确认前者返回 `needs_input`，后者返回 `awaiting_confirmation`。只有 CLI 审核流程确认是修复提交上的通过结果后，才显示「已验证」。把执行和审核分开后，同一份报告也能用于终端复现和网页复查。

## 实测对照

macOS 原生 PostgreSQL 18.7、pgvector 0.8.7，固定快照 `retail-v1-2026-10-31`。基线离线开发集
20/20、冻结留出集 40/40、修复后回归 1/1，三个版本的全部 61 条已执行用例均通过。开发集的
dense 与 hybrid 各自 3 条检索用例中，有答案两条，Recall@5、MRR、引用有效率均为 1.00，
无答案一条通过。早期独立的 11 题检索实验见 M3。压缩开关与结构化约束保留的真实对照见 M4。

Qwen Plus 固定 `dev_keyboard` 与 `dev_golden` 各三次，三种模式共 18 次。下表耗时含本机
试验进程开销，P95 为最近秩分位数。未知费用保留为空。

| 用例 | 模式 | 通过 | P50 / P95 秒 | 已取得的输入 token 合计 |
| --- | --- | ---: | ---: | ---: |
| 键盘经营查询 | baseline | 3/3 | 1.73 / 1.98 | 750 |
| 键盘经营查询 | deep_single | 3/3 | 1.79 / 2.37 | 2,955 |
| 键盘经营查询 | multi | 3/3 | 1.94 / 2.16 | 3,156 |
| 跨品类大促 | baseline | 3/3 | 2.96 / 3.94 | 1,752 |
| 跨品类大促 | deep_single | 3/3 | 10.76 / 16.32 | 36,341 |
| 跨品类大促 | multi | 2/3 | 23.78 / 23.88 | 48,055（两次） |

三种模式均取得结果的两轮大促，三策略和三情景数值一致。multi 的两次成功试验均并行执行
两路研究，分别使用 16,161 和 16,128 个主 Agent 输入 token。一轮模型服务错误没有返回
模型用量，按实际失败计入成功率。该对照衡量两个业务样本，后续版本会扩大受控研究质量样本。
本次使用本地 Trace，未配置 Langfuse Cloud。

| 试验 | baseline 评测 ID | deep_single 评测 ID | multi 评测 ID |
| --- | --- | --- | --- |
| 键盘查询 | `1107e57c-e1a9-4793-abd3-fd35dccb2c72` | `eded139e-a739-4f45-861f-fa7a0a1bda98` | `e829f3ad-634a-408f-87f0-b92794a16a00` |
| 大促 | `9d527eae-5161-4261-8d68-809255a67895` | `39ab30b6-addc-44f8-b1fe-ea41e0479d75` | `80c4e43b-e808-4fd5-8b73-f00cc9265084` |

这次真实对照使用修复后的业务源码 `90cf2d7`。新增的未知用量标记和 Trace CLI 在
`aebc142` 完成，旧试验记录保留原样。
