# V4.1 M0 · 从原生数据库读经营快照

参照 [快速启动](../../README.md) 启动 PostgreSQL 后，在相同的 `PGHOST`、`PGPORT` 环境中执行如下命令。

```bash
uv run --locked python -m commercepilot seed
uv run --locked python -m commercepilot seed
uv run --locked python -m commercepilot snapshot
```

`seed` 首次写入固定种子的经营数据。重复执行时比较快照校验值，保留既有记录。实现入口见 [database.py](../../src/commercepilot/retail/database.py) 和 [fixtures.py](../../src/commercepilot/retail/fixtures.py)。快照包含明确的截至日、数据版本和各组件版本，后续指标、政策和模拟均可引用同一版本。

以应用身份查询，用管理员查看本次 `run_id` 对应的两个事件。下例查最近一次快照读取并核对已记录的事件。

```bash
"$(brew --prefix postgresql@18)/bin/psql" -U commercepilot_retail_app -d commercepilot_retail \
  -c 'SELECT sku, title FROM business.products ORDER BY sku LIMIT 3;'
"$(brew --prefix postgresql@18)/bin/psql" -d commercepilot_retail \
  -c 'SELECT event_type FROM observability.run_events WHERE run_id = (SELECT run_id FROM observability.runs ORDER BY ended_at DESC LIMIT 1) ORDER BY recorded_at;'
```

权限异常可在隔离测试库复现。[PostgreSQL 集成测试](../../tests/integration/test_retail_postgres.py) 使用应用身份尝试更新业务表和读取评测答案，两个操作都必须被 PostgreSQL 拒绝。
