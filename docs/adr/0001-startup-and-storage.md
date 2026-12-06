# ADR 0001 · 启动与目录存储

状态：接受（M0）

应用基于 Python 3.12、FastAPI、Uvicorn、Pydantic 与 Psycopg，Python 依赖由 uv 锁定。FastAPI 的 lifespan 在监听前校验合成数据，并在 Compose 模式下将其写入 PostgreSQL。应用库账号 `commercepilot` 仅获目录和知识文档表的读取及插入权限。

本地进程默认读同一份合成公开目录，便于在首次开发时快速验证 HTTP。Compose 配置真实 PostgreSQL 17 和 pgvector，作为后续 RAG 与持久化的存储入口。两个模式通过相同 API 验证数据；是否使用 PostgreSQL 由健康检查的 `storage` 字段明确区分。

空数据卷由镜像的初始化脚本创建扩展、表和应用角色。应用启动在一个事务内以主键去重插入，重复启动保留已有记录。私有供应商快照独立保存在各自文件中，采购镜像的构建上下文只打包公开目录。供应商运行时和私有数据库权限随 M4 交付。

协议、Agent SDK 与模型配置会在各自里程碑加入，并以该阶段的实际调用验证后再锁定。

参考：[uv 的 Docker 配置](https://docs.astral.sh/uv/guides/integration/docker/) · [Compose 启动顺序](https://docs.docker.com/compose/how-tos/startup-order/) · [pgvector](https://github.com/pgvector/pgvector)
