# CommercePilot · 电商大促智能决策平台

CommercePilot 模拟一家自营数码电商的经营分析与促销决策。当前工作台包含经营总览、运营问答和常规单品直降试算。所有企业和商品数据来自固定种子。

## macOS 原生启动

```bash
brew install postgresql@18 pgvector
uv sync --locked
sh scripts/retail-db.sh start
export PGHOST="/tmp/commercepilot-retail-$(id -u)" PGPORT=55433
uv run --locked python -m commercepilot migrate
uv run --locked python -m commercepilot seed
uv run --locked python -m commercepilot health
uv run --locked uvicorn commercepilot.retail.api:create_app --factory --host 127.0.0.1 --port 8766
```

打开 [运营工作台](http://127.0.0.1:8766/) 或 [API 文档](http://127.0.0.1:8766/docs)。工作台按类目和时间筛选成交、毛利、库存及积压标记。运营 Agent 可用自然语言访问相同指标，直降表单可指定活动窗口、单品毛利下限和排除 SKU。

数据库 `commercepilot_retail` 通过私有 Unix socket 访问，数据目录在 `.commercepilot/retail/pgdata`。应用身份可读业务表，运行轨迹单独写入 `observability`。连接已有 PostgreSQL 可设置 `COMMERCEPILOT_RETAIL_ADMIN_DSN` 和 `COMMERCEPILOT_RETAIL_DSN`。

## CLI 示例

```bash
uv run --locked python -m commercepilot snapshot
uv run --locked python -m commercepilot metrics --category keyboard --days 30
uv run --locked python -m commercepilot ask '最近30天键盘销量和库存怎么样？'
uv run --locked python -m commercepilot promotion --category keyboard \
  --budget-cents 2000000 --start 2026-11-05 --campaign-days 7 --discount 10 --exclude KEY-D
```

默认用本地演示模型。配置 `COMMERCEPILOT_MODEL`、`COMMERCEPILOT_MODEL_API_KEY`，以及兼容端点所需的 `COMMERCEPILOT_MODEL_BASE_URL`，即可启用云端工具调用。真实模型负责选择受限工具，SQL 和直降校验负责数值。启用时查询文本会发送至配置的模型服务。

直降草稿按全额兑换占用补贴预算，校验单品政策毛利、活动期限和安全库存。草稿仅用于观察结果。组合毛利、缺货情景、三策略和大促优化属于后续阶段。

## 验证与停止

```bash
uv run --locked pytest -q
uv run --locked ruff check src tests
```

真实 SQL 集成测试使用独立数据库。首次测试前创建专用数据库并配置连接。

```bash
"$(brew --prefix postgresql@18)/bin/createdb" commercepilot_retail_test
export COMMERCEPILOT_RETAIL_TEST_ADMIN_DSN='dbname=commercepilot_retail_test'
export COMMERCEPILOT_RETAIL_TEST_DSN='dbname=commercepilot_retail_test user=commercepilot_retail_app'
uv run --locked pytest -q
```

退出 API 使用 Ctrl+C。停止原生 PostgreSQL 用 `sh scripts/retail-db.sh stop`。

[V4.1 完整规格](PROJECT_SPEC.md) · [交付进度](docs/PROGRESS.md)
