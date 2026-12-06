# ADR 0002 · 单采购 Agent 和目录查询页

LangChain 1.5.2 的 `create_agent` 负责调用模型和分发工具，LangGraph 1.2.25 提供执行图，langchain-openai 1.8.7 对接兼容 Chat Completions 的模型。默认离线规则模型通过相同图发出工具调用，接受已支持的自然语言格式。已通过实际 Qwen Plus 请求核验模型端的工具调用。

目录搜索从当前请求提取受支持的预算与配置约束。Python 工具执行筛选，并以结构化结果交给 API。模拟目录参考价按 SKU 独立存储，与公开商品目录一起打包，仅用于单台预算初选。采购 Agent 不持有供应商库存及报价。

前端使用同源的 HTML、CSS 和 JavaScript，避免为一个页面引入独立构建或跨域配置。每条查询独立使用当前输入，工作台保存的对话历史用于回看。任务状态与模型记忆在后续里程碑处理。

参考 [LangChain Agents](https://docs.langchain.com/oss/python/langchain/agents) · [LangChain Tools](https://docs.langchain.com/oss/python/langchain/tools) · [Qwen OpenAI 兼容接口](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope)
