# ADR 0003 · 原生经营数据库与版本化快照

V4.1 采用单个原生 PostgreSQL 实例。业务快照保存于 `business`，应用规划产物预留 `app`，真实运行事件写入 `observability`。评测使用单独数据库，另以 `evaluation` schema 限制答案访问。应用角色对业务表拥有 SELECT 权限，对轨迹表仅有 INSERT 权限。迁移和 seed 运行在单独管理员连接中。

本机使用专用数据库目录与仅拥有者可访问的 Unix socket。原生路径使用 Apple Silicon 上实际验证的 PostgreSQL 18.7 与 pgvector 0.8.7。业务日历使用 Asia/Shanghai。旧版采购连接及历史保留在原 Docker 数据库。

样本导入始终在事务中写入整份快照。数据库通过固定快照 ID 和校验值识别重复导入。生成逻辑发生实质变化时应创建新版本。需求配置与订单生成机制分开，样本编号、成本与成交价可追溯。样本包含未完成订单、积压、零销量、过期竞品价及规格不匹配。

参考 [PostgreSQL initdb](https://www.postgresql.org/docs/current/app-initdb.html) · [PostgreSQL Schema](https://www.postgresql.org/docs/current/ddl-schemas.html) · [pgvector Homebrew](https://formulae.brew.sh/formula/pgvector)
