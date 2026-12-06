# CommercePilot

CommercePilot 是一个模拟企业 IT 设备选型、询价与采购建议的项目。当前版本提供单采购 Agent 和采购工作台，支持自然语言查询模拟商品目录。

## 快速启动

```bash
docker compose up -d --build --wait
```

打开 [采购工作台](http://127.0.0.1:8765/)，点击左侧示例或输入自己的问题。可以试试“3000 元以内适合编程的笔记本”“AI-001 支持多少内存和显存？”或“支持 CUDA、显存至少 12 GB 的工作站”。

默认使用本地规则模型，启动无需模型密钥。目录参考价为合成的单台价格，每条消息独立查询。Compose 默认仅监听本机，首次构建需要下载镜像和 Python 依赖。可通过 [健康检查](http://127.0.0.1:8765/health) 查看存储模式和数据量。

工作台会保存每条查询、回答和当时的商品结果。点「新查询」可另开对话，点左侧「查询记录」可回看，使用记录旁的删除按钮可删除整段。历史通过浏览器 Cookie 归属到当前浏览器。清除该站点的 Cookie 或更换浏览器后，旧记录不会显示。

使用本机 Python 3.12 和 uv 也可启动公开目录，健康检查会显示 `storage: fixtures`：

```bash
uv sync --locked
uv run --locked uvicorn commercepilot.api:create_app --factory --host 127.0.0.1 --port 8765
```

### 配置真实模型

将 `.env.example` 复制为 `.env`，设置 `COMMERCEPILOT_MODEL` 和 `COMMERCEPILOT_MODEL_API_KEY`。使用其他 OpenAI 兼容服务时，另外设置供应商提供的 `COMMERCEPILOT_MODEL_BASE_URL`。选择支持工具调用的聊天模型，随后运行 `docker compose up -d --wait`。本机进程通过同名环境变量读取配置。页面会显示“模型已配置”，该模式会将查询文本发给配置的模型服务。

## 可调用接口

| 路径 | 用途 |
| --- | --- |
| `GET /health` | 查看运行模式与目录数据量 |
| `GET /agent/status` | 查看当前模型模式 |
| `POST /agent/ask` | 提交 `{"message":"AI-001 显存是多少？"}`，返回回答和商品规格 |
| `POST /conversations/ask` | 发送问题并保存；可附 `conversation_id` 继续当前对话 |
| `GET /conversations` | 查看当前浏览器的查询记录 |
| `GET` / `DELETE /conversations/{id}` | 打开或删除一段对话 |
| `GET /catalog/products?limit=5` | 浏览模拟商品规格 |
| `GET /catalog/products/AI-001` | 查看指定 SKU 的规格 |

商品、价格、政策和供应商快照均为合成数据。单 Agent 已接入目录工具，供应商询价、报价校验、多轮记忆和 Golden Demo 仍在后续阶段。

## 商品和对话表

Compose 使用数据库 `commercepilot`，商品表为 `public.catalog_product`。表结构在 [001_catalog.sql](migrations/001_catalog.sql)，启动时从 [catalog.json](fixtures/public/catalog.json) 导入商品。页面使用的模拟参考价来自 [reference_prices.json](fixtures/public/reference_prices.json)。

```bash
docker compose exec -T postgres psql -U postgres -d commercepilot \
  -c 'SELECT sku, name, ram_gb, vram_gb FROM public.catalog_product ORDER BY sku LIMIT 10;'
```

对话和查询结果分别存入 `query_conversation` 与 `query_turn`。Compose 启动时为已有数据库卷应用历史表迁移。本机文件模式使用 `.commercepilot/history.sqlite3` 保存对话，可用 `COMMERCEPILOT_HISTORY_PATH` 指定其他位置。

## 开发与停止

```bash
uv run --locked pytest
uv run --locked ruff check .
docker compose down
```

`docker compose down` 保留数据库卷。初始化脚本只在创建空卷时运行，修改本地口令后已有卷的角色密码需在 PostgreSQL 中同步更新。

规格与验收见 [项目规格](PROJECT_SPEC.md) 和 [交付进度](docs/PROGRESS.md)。
