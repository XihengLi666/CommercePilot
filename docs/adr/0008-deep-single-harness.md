# 0008 · Deep Agents 单运营 Harness

通过官方 `deepagents==0.7.46` 构建单 Agent。最小实验核对实际模型绑定的工具和 Skill 读取结果。该版本需要显式加入 LangChain 的 `TodoListMiddleware`，由原生 `write_todos` 记录待办。应用为模型注册 `HarnessProfile`，关闭 `general_purpose_subagent`，并传入空的 `subagents`。运行时基于当前意图实施工具白名单。[Deep Agents Profiles](https://docs.langchain.com/oss/python/deepagents/profiles)

大促路径按规划、读 Skill、查历史与政策、回读证据和计算五个阶段依次放开工具。两种模式使用同一版 Promotion Planning Skill。基线把 Skill 作为可信提示注入，M5 通过 SDK 动态加载。Slug 使用 SDK 规定的 `promotion-planning`，追踪中的业务标识为 `promotion_planning`。[SkillsMiddleware](https://reference.langchain.com/python/deepagents/middleware/skills/SkillsMiddleware)

使用原生 `StateBackend`，文件作用域为一次调用。仅应用能写两个固定的虚拟报告文件，模型只可读取本次任务文件白名单。返回引用、摘要和哈希，并把完整可追溯的业务结果交回 M4 按线程授权的持久产物存储。审批、报告依赖失效、短期记忆和长期偏好继续由外层工作流管理，内层每次调用独立运行。

两种模式共用首轮业务工具范围、MCP、RAG、校验器、数据和标准预算。M5 另有计划和文件读取等 Harness 工具。中间件限制最多 8 次模型调用、14 次工具调用、3 次 MCP 调用、30,000 输入 token、2,400 输出 token 和 45 秒。优先使用服务端报告的真实 token，离线模型使用估算。价格可配置，运行时按配置估算费用。触发上限会停止本轮并保留追踪。

候选方向是有证据引用的解释字段。折扣、优惠数量、补贴和情景保持由原有确定性候选域计算。默认作为 M4 基线的可选执行模式交付，专业子 Agent 的设计和受控消融进入后续里程碑。
