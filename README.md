# CommercePilot

CommercePilot 是一个模拟企业 IT 设备选型、询价与采购建议的多智能体项目。当前工作区已落地 M0 启动与数据基础。

## 快速启动

```bash
docker compose up -d --build --wait
```

打开 [本地 API 文档](http://127.0.0.1:8765/docs) 或 [健康检查](http://127.0.0.1:8765/health)。健康检查应显示 `storage: postgres`、30 个合成 SKU 和 12 份中文模拟知识文档。Compose 默认仅监听本机，首次构建需要下载镜像和 Python 依赖。需要自定义端口或本地数据库口令时，从 `.env.example` 复制 `.env`。

使用本机 Python 3.12 和 uv 也可启动公开目录，健康检查会显示 `storage: fixtures`：

```bash
uv sync --locked
uv run --locked uvicorn commercepilot.api:create_app --factory --host 127.0.0.1 --port 8765
```

## 可调用接口

| 路径 | 用途 |
| --- | --- |
| `GET /health` | 查看运行模式与目录数据量 |
| `GET /catalog/products?limit=5` | 浏览模拟商品规格 |
| `GET /catalog/products/AI-001` | 查看指定 SKU 的规格 |

商品、政策和供应商快照均为合成数据。Golden Demo 的需求与供应商输入位于 `fixtures/`，由后续询价阶段接入。

## 开发与停止

```bash
uv run --locked pytest
uv run --locked ruff check .
docker compose down
```

`docker compose down` 保留数据库卷。初始化脚本只在创建空卷时运行，修改本地口令后已有卷的角色密码需在 PostgreSQL 中同步更新。

规格与验收见 [项目规格](PROJECT_SPEC.md) 和 [交付进度](docs/PROGRESS.md)。
