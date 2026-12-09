# CommercePilot

[简体中文](README.zh-CN.md) · [V4.1 specification](PROJECT_SPEC.md) · [Milestone log](docs/PROGRESS.md) · [Repository file guide](docs/REPOSITORY_GUIDE.md)

CommercePilot is a local decision simulator for a fictional electronics retailer. It answers sales and inventory questions, drafts single-SKU discounts, compares campaign strategies, revises plans, and replays simulated outcomes. Its fixed-seed snapshot covers four categories, 60 SKUs, and 180 days of history. Orders, traffic, inventory, competitors, policies, and evaluation cases are synthetic. Approval records a local decision. It never changes a business snapshot or performs a real transaction.

## Architecture

`CLI / FastAPI → LangGraph workflow → operations agent → stdio MCP → PostgreSQL / pgvector`

- `baseline` runs a LangChain agent. `deep_single` uses the Deep Agents harness. `multi` delegates complex research to up to three specialists in business analysis, market research, and supply. The main agent handles promotion planning in all three modes.
- All three modes use the same deterministic decision engine and independent validator. They enforce the full-redemption budget, SKU and portfolio margins, inventory, and key-SKU stockout limits. Money uses integer CNY cents, rates use basis points, and operating dates use the Asia/Shanghai calendar.
- PostgreSQL stores frozen business snapshots, checkpoints, preferences, and local traces. The evaluation database keeps expected answers outside the application role. Its runner checks outcomes against independent SQL, documented fixtures, and arithmetic rules.

## Quick start on macOS

Install [Homebrew](https://brew.sh/) first. Run commands from the checkout root. The default demo uses offline models and embeddings. It needs no cloud keys or Docker.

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

The script starts an independent cluster under `.commercepilot/retail/pgdata` and listens on a private Unix socket. Export the same `PGHOST` and `PGPORT` in each additional terminal. For an existing local PostgreSQL instance, supply `COMMERCEPILOT_RETAIL_ADMIN_DSN` and `COMMERCEPILOT_RETAIL_DSN` for separate migration and application roles.

```bash
uv run --locked uvicorn commercepilot.retail.api:create_app --factory --host 127.0.0.1 --port 8766
```

Open the [operations workbench](http://127.0.0.1:8766/) or [OpenAPI UI](http://127.0.0.1:8766/docs). The workbench and sample questions use Chinese. Stop the API with Ctrl+C, then run `sh scripts/retail-db.sh stop`.

## Configure your own model key

The default workbench runs offline. To use DeepSeek, create an [API key](https://platform.deepseek.com/api_keys) and start the database as described above. From the repository root, create your local configuration file.

```bash
cp -n .env.example .env
chmod 600 .env
```

Edit these entries in `.env` and replace the placeholder with your own key.

```dotenv
COMMERCEPILOT_MODEL=deepseek-flash
# Optional additional models on the same endpoint and key.
# COMMERCEPILOT_MODEL_OPTIONS=deepseek-v4-pro
COMMERCEPILOT_MODEL_BASE_URL=https://api.deepseek.com
COMMERCEPILOT_MODEL_API_KEY=replace_with_your_own_key
```

Start the API in a terminal with the database socket exported. Use `--env-file` to load `.env`.

```bash
export PGHOST="/tmp/commercepilot-retail-$(id -u)" PGPORT=55433
uv run --locked --env-file .env uvicorn commercepilot.retail.api:create_app --factory --host 127.0.0.1 --port 8766
```

In **Operations chat** (运营问答), use **Current model** (当前模型) to select a configured model for the next question. Use **Chat history** (历史对话) to create, switch, and delete conversations. Refreshing the page restores the selected conversation. Each question shows its Shanghai-time timestamp, model, and reported usage. The conversation total includes agent, specialist, and summarization calls. Missing provider receipts are shown separately, and saved usage survives service restarts. Check the provider dashboard for billing.

For an existing database, run `uv run --locked python -m commercepilot migrate` with its usual database connection before restarting the API. Prior standalone questions are available with their original saved data. Deleting a conversation removes it from chat and the run list, blocks further access, and invalidates pending drafts. Local audit records are retained.

Git ignores `.env`. Keep the key on the server and commit only the empty template. Rotate a key in the provider console if it has been disclosed.

## Golden Demo

The default sample asks for a seven-day cross-category campaign with a CNY 500,000 subsidy ceiling and a 15% minimum portfolio margin. The JSON includes a no-promotion baseline, growth/balanced/profit strategies, and low/base/high demand scenarios. Review daily quantities, budget headroom, and the maximum key-SKU shortage risk in that output.

```bash
uv run --locked python -m commercepilot ask '最近30天键盘销量和库存怎么样？'
uv run --locked python -m commercepilot campaign \
  --start 2026-11-05 --campaign-days 7 --budget-cents 50000000 \
  --min-portfolio-margin-bps 1500 > /tmp/commercepilot-golden.json
uv run --locked python -m commercepilot ask --agent multi \
  '双十一跨品类大促，预算50万元，整体毛利至少15%'
```

The fixed snapshot has **482 keyboard units sold in the 30-day snapshot window**, measured over calendar days in Shanghai. See the [Chinese README](README.zh-CN.md#m4-动态修订与人工确认) for the full HTTP example. It creates a session, reduces the campaign budget to CNY 350,000, excludes `KEY-D`, and approves the revised local proposal. The same endpoint can replay the plan against an isolated fixed-seed demand path. The [decision engine notes](docs/learning/04-campaign-decision.md) explain the hand-checked four-SKU example and how the search reports feasibility.

## Evaluation and tests

Run evaluation in a separate database. Feedback and Bad Cases link a failed trial to review, a regression case, a fix commit, and a verified rerun. Reports include the dataset hash, source commit, per-trial result, trace and artifact references, timing, and recorded model usage.

```bash
PG_BIN="$(brew --prefix postgresql@18)/bin"
"$PG_BIN/createdb" commercepilot_eval_local
export COMMERCEPILOT_EVAL_ADMIN_DSN='dbname=commercepilot_eval_local'
export COMMERCEPILOT_EVAL_APP_DSN='dbname=commercepilot_eval_local user=commercepilot_retail_app'
uv run --locked python -m commercepilot.eval_hub.runner prepare
for split in dev holdout regression; do
  uv run --locked python -m commercepilot.eval_hub.runner datasets-import \
    "$split:v1" "datasets/$split/v1.jsonl" --reviewer local-review
done
uv run --locked python -m commercepilot.eval_hub.runner run --dataset dev:v1 \
  --agent baseline --output .commercepilot/eval/dev-baseline
uv run --locked python -m commercepilot.eval_hub.runner run --dataset regression:v1 \
  --case reg_grouped_revision_amount
```

For the complete test suite, set both test DSNs. Without them, pytest skips the PostgreSQL integration tests.

```bash
"$(brew --prefix postgresql@18)/bin/createdb" commercepilot_retail_test
export COMMERCEPILOT_RETAIL_TEST_ADMIN_DSN='dbname=commercepilot_retail_test'
export COMMERCEPILOT_RETAIL_TEST_DSN='dbname=commercepilot_retail_test user=commercepilot_retail_app'
uv run --locked pytest -q
uv run --locked ruff check src tests
```

## Quality and evaluation workbench

Open **Quality and evaluation** (质量与评测) in the local workbench. Ask a question in Operations chat, then select **View this run and feedback** (查看本次运行与反馈). The Runs page lists questions from the browser's local session and shows their model, snapshot, tool calls, and feedback.

To show evaluations, prepare the isolated database described above and configure its read-only review connection in `.env` before starting the API with `--env-file .env`:

```dotenv
COMMERCEPILOT_EVAL_REVIEW_DSN='dbname=commercepilot_eval_local user=commercepilot_eval_review'
```

For existing databases, run `uv run --locked python -m commercepilot migrate` for the operations database and `uv run --locked python -m commercepilot.eval_hub.runner prepare` for the configured evaluation database. Run evaluations and update Bad Cases through the CLI. Refresh **Evaluations and regressions** (评测与回归) to review dataset versions, expected and observed values, and traces. Existing Bad Cases link to the failing and verified runs.

## Results and limits

- The [M7 evaluation](docs/learning/09-data-eval-hub.md) passed 20 development, 40 frozen holdout, and one regression case offline. The regression used an observed failure involving comma-grouped CNY amounts and verified the fix through the same workflow.
- The Qwen Plus comparison ran each mode three times on two sample tasks. It passed 17 of 18 trials. One multi-agent campaign trial had a model service error. The two campaign trials with results from all modes agreed on the decision numbers. The sample measures behavior and orchestration cost in those runs.
- The demand response and price elasticity are fixture assumptions. The engine models single-SKU discounts with explicit caps and a bounded search. A feasible result carries no global optimality guarantee. Replay outcomes are simulated.
- Cloud services are opt-in through the process environment. See [`.env.example`](.env.example) for model and embedding variables. The demo reads environment variables directly. Configured cloud services receive the corresponding query or knowledge text, so use synthetic inputs only.
- Keep the demo API on loopback and the PostgreSQL socket private. The [release validation notes](docs/learning/10-clean-checkout-release.md) record the Mac configuration, resource observations, and tested scope.

## License and security

Project source, documentation, and bundled synthetic fixtures are available under the [Apache License 2.0](LICENSE). Installed dependencies retain their own licenses. See the [security policy](SECURITY.md) for private reporting and local deployment boundaries.
