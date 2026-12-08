# CommercePilot 开发说明

- 先读 [V4.1 项目规格](PROJECT_SPEC.md) 和 [交付进度](docs/PROGRESS.md)。
- 每次交付一个里程碑。记录实际命令、退出状态、学习笔记及剩余事项。保留可运行的主路径。
- 开发及验收以 macOS 原生 PostgreSQL + pgvector、uv 和 CLI 为主。使用 `uv sync --locked` 安装，运行 `uv run --locked pytest` 和 `uv run --locked ruff check src tests`。
- 除迁移与种子工具外，业务 schema 仅供读取。只使用固定种子的模拟数据，只产生建议和本地草稿。金额用 CNY 整数分，比例用基点，活动使用 Asia/Shanghai 业务日历。
- 先完成能覆盖 S1–S6 的单运营 Agent，再实现 Deep Agents 单 Agent 与三个按需研究子 Agent。营销规划由主 Agent 和 Promotion Planning Skill 负责。价格、数量和预算由可重复的 Decision Engine 与校验器计算。
- 核对实际 SDK，先验证最小调用，再锁依赖与记录 ADR。使用竖直业务路径验证技术，保留独立的评测预期。
