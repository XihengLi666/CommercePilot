# M1 · 校验经营指标与直降补贴

启动原生数据库后，使用 [README 中的 CLI](../../README.md) 分别查询键盘近 30 天经营指标与 2 万元直降方案。查询结果同时给出快照、窗口、query_id 和 run_id。

经营数据来自 [metrics.py](../../src/commercepilot/retail/metrics.py)。可以把键盘成交指标与 [独立 SQL 参考](../../tests/integration/test_retail_postgres.py) 对照。前期销量为零时环比未知；当前零销量且有库存时标记库存风险。

促销试算在 [promotions.py](../../src/commercepilot/retail/promotions.py) 使用整数分逐项校验。假设原价 100 元、直降 10%、成本 76.50 元，促销价为 90 元，毛利率刚好达到 15%。预算 55 元、可促销库存 6 件时，优惠上限为 5 件，全额兑换最大补贴 50 元。该条件可通过 [单元测试](../../tests/test_operations_rules.py) 复现。

[运营 Agent](../../src/commercepilot/retail/agent.py) 读取结构化结果。隔离库集成测试通过 rules/demo 模型走两条工具路径；真实 Qwen Plus 烟测查询「最近30天键盘销量和库存怎么样？」，调用经营指标工具，返回 482 件模拟成交销量。
