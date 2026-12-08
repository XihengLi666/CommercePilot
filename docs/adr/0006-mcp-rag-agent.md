# 0006 · MCP、RAG 与单运营 Agent

使用 `mcp==1.30.0` 的 `FastMCP`、`stdio_client` 和 `ClientSession`。最小实验完成初始化、发现、调用、政策 Resource 与研究 Prompt，验证 `dict[str, int]` 返回在 `structuredContent` 中可用，再完成 `uv add` 和锁定安装。FastAPI 在应用 lifespan 内共用一个 stdio 子进程，由同一会话串行执行工具调用。CLI 每次进程复用一个会话。[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk/tree/v1.30.0)

服务器绑定合成快照，按可信进程身份注册工具和筛选知识领域；Agent tool 参数由已校验的运行上下文注入。教材角色 `analyst` 无市场、库存及活动工具权限。常规 SQL 继续使用受限 PostgreSQL 角色，索引由管理 CLI 写入 `app`，业务事实只读。App 用户隔离和跨会话状态安排在 M4。

检索对按标题／长度切分的文本做预分词 FTS 和 pgvector 精确余弦搜索，两路各最多 20 条，RRF 用常量 60 融合。索引按嵌入模型隔离，查询先过滤时间、版本、领域和所有者。默认本地固定 n-gram 向量支持离线复验；云端通过兼容 Embedding API，相关性阈值可配置。文档片段作为结构化结果返回。结构化政策是规则来源，受支持的显式毛利与活动天数条款冲突时拦截 Agent 草稿。[pgvector](https://github.com/pgvector/pgvector)

单 Agent 的 LangChain 工具执行冻结 SQL、MCP 检索和业务计算。价格、预算和指标由 M2 引擎产生。复盘让固定种子生成每日需求扰动，重放原提案并用同一计算口径对比计划基准情景。工具 span 记录查询 ID、状态和耗时，不记录凭据、提示词或原始结果。
