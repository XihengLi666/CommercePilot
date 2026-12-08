# 0007 · 持久工作流、依赖复用与本地确认

M4 在现有单运营 Agent 外编排 LangGraph `prepare → work → approval`。`langgraph-checkpoint-postgres==3.2.1` 的 `PostgresSaver` 和 `PostgresStore` 由管理员迁移到 `app` schema。先验证实际 SDK 的同步 checkpoint、中断、跨连接恢复、Store 与摘要接口，再锁定依赖。同步外图使用同步检查点，异步工具 Agent 在独立运行上下文中调用。[LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)

每条线程通过一次发放的本地不透明令牌绑定所有者。数据库只存令牌摘要，服务端负责验证线程、运行、报告和产物归属。Postgres Store 只保存明确提交、可跨任务复用的偏好。LangGraph 状态保存冻结请求、需求版本、消息摘要和待确认提案。业务 schema 保持只读，结构化产物存放在 `app`，模型使用摘要和运行引用。应用用户不能写入知识索引或业务表。

上一次提案会在需求版本变化时失效。每次确认前重新检查活动快照、政策、模型和需求版本，并校验价格、库存及数值结果。工作流使用线程级 PostgreSQL advisory lock 串行化同一线程的修改，并用输入哈希校验消息重试。用户拒绝和批准均为本地状态，同一决定可幂等重试。

报告复用同时检查线程所有者、24 小时有效期、内容依赖指纹和来源版本。调预算与排除 SKU 不改变经营、市场、供应和营销记录的历史观察范围。库存变化只使供应报告重算，其他领域在核对依赖一致后生成带原报告 ID 的新快照绑定。重算所有候选方案及模拟结果，以保证预算与库存的整体一致性。
