# M8 · 从干净检出验证交付

## 环境与隔离

在 Apple M2、8 GiB、macOS 26.4.1 上，从 GitHub 克隆 `main`，在临时检出中取入待交付提交进行验收。验收代码包含 `d9ee46f` 的启动修复。重新安装了 Python 3.12.16，用 uv 0.13.6 从锁文件建立虚拟环境。PostgreSQL 18.7 和 pgvector 0.8.7 使用本机已有的 Homebrew 安装，`jq` 使用 macOS 自带的 1.7.1。

验收 shell 清除了业务、模型和数据库环境变量。数据库由仓库的启动脚本初始化，业务、测试与评测分库。默认演示模型和 embedding 均在本地运行。HTTP 服务绑定 `127.0.0.1:8766`，验收结束后停止 API 和临时 PostgreSQL。

## 两个可复现的环境问题

1. 空依赖缓存首次下载经过多次网络重试。主动中止 `uv sync --locked` 后退出 143。沿用已经下载的缓存，使用本机代理并配置 `UV_CONCURRENT_DOWNLOADS=2 UV_HTTP_TIMEOUT=120`，新的虚拟环境完成锁定安装，退出 0。
2. 无 locale 环境变量时，Homebrew PostgreSQL 在 `pg_ctl start` 中退出 1，日志记录 `postmaster became multithreaded during startup`，并提示设置 `LC_ALL`。集群初始化时已经使用 `--locale=C`。启动脚本为服务器显式设置同一个 `LC_ALL=C` 后，空环境中的原生启动成功。

最小复现从仓库根目录运行。业务 socket 在此之前应处于空闲状态。

```bash
env -i PATH="$PATH" USER="$USER" HOME="$HOME" sh scripts/retail-db.sh start
export PGHOST="/tmp/commercepilot-retail-$(id -u)" PGPORT=55433
uv run --locked python -m commercepilot migrate
uv run --locked python -m commercepilot seed
uv run --locked python -m commercepilot knowledge-ingest
uv run --locked python -m commercepilot mcp-smoke
sh scripts/retail-db.sh stop
```

## 业务核对

固定快照中键盘近 30 天成交 482 件。50 万元、7 天的 Golden Demo 生成无促销基线及三策略三情景。增长、均衡、利润三种策略的最大补贴分别为 79,190.16、71,182.16、65,965.76 元。三情景中各策略最低组合毛利率分别为 25.23%、25.58%、25.63%。`multi` 试验触发了三位研究角色，确定性校验通过。FastAPI 返回工作台和 OpenAPI，预算修订后旧提案确认返回 HTTP 409，新版提案通过本地确认。另验证了模拟复盘与 dense/hybrid 检索。

## 资源观察

PostgreSQL 使用脚本配置的 32 MiB 共享缓冲区、最多 12 个连接，研究并行上限为二。系统报告可用内存比例在数据库启动后为 29%，在 API 运行期间为 32%，同时全机已用 swap 约 8.48 GiB。上述数据包含同机其他程序。一次离线 Golden CLI 的 `/usr/bin/time -l` 最大驻留集约 145 MiB；这个值只描述该命令的采样，无法用于估算 API、数据库和 MCP 子进程的总峰值。

## 分发边界

`LICENSE` 使用 Apache Software Foundation 的原始 Apache 2.0 文本。项目许可证覆盖仓库中的自有源码、文档和固定种子合成样本。核对已安装主要依赖的元数据，例如 LangChain、LangGraph、Deep Agents 和 MCP 的 MIT、OpenAI SDK 的 Apache 2.0、psycopg 的 LGPL-3.0-only。依赖由各自上游发布，锁文件没有变化。检查了已跟踪版本中的常见凭据格式和本地配置忽略规则。

真实模型结果沿用 [M7 记录](09-data-eval-hub.md)。M8 验收覆盖 Apple Silicon macOS 的本地路径。云端服务稳定性、其他系统和部署规模仍未在本阶段验证。
