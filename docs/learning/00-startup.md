# M0 · 从启动到健康检查

FastAPI 在 lifespan 完成后开始处理请求。源码入口见 [api.py](../../src/commercepilot/api.py)；Compose 先等待 PostgreSQL 通过 TCP 查询验证目录表，再启动 API。应用健康检查会查看实际存储、pgvector 扩展和目录行数。

```bash
docker compose up -d --build --wait
docker compose logs --tail=20 app
curl --noproxy '*' --fail http://127.0.0.1:8765/health
docker compose restart app
docker compose up -d --wait
curl --noproxy '*' --fail http://127.0.0.1:8765/health
```

两次健康检查应返回相同的 30 个 SKU 和 12 份知识文档，`storage` 为 `postgres`。重复启动走 PostgreSQL 的 `ON CONFLICT DO NOTHING`。服务启动轨迹见 Compose 应用日志；后续采购业务阶段会记录 Agent、工具和询价事件。

模拟依赖故障时，可在独立的开发环境将 `COMMERCEPILOT_DATABASE_HOST` 指向一个不可用的本地 PostgreSQL 实例。配置了数据库时，应用启动失败会显示连接错误。停用该变量会显式进入文件模式，适合单独开发 API 与目录分类。
