# CommercePilot 开发说明

- 先读 [项目规格](PROJECT_SPEC.md) 和 [交付进度](docs/PROGRESS.md)。
- 每次交付一个里程碑。先跑通可执行路径，再记录验证命令、退出状态、学习笔记及待办。
- 使用 `uv sync --locked` 安装项目。运行 `uv run --locked pytest` 和 `uv run --locked ruff check .` 验证更改。
- 费用统一使用 CNY 整数分。报价、折扣、库存和硬约束由业务代码校验。模拟供应商库存只能由对应供应商服务读取。
- 本项目只模拟采购前协作。使用合成数据，确认仅写本地建议单。
- 新增外部框架前，先对安装版本做最小调用验证，再锁依赖并记录 ADR。
