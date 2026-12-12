"""EffectFuzz：用效果差分模糊测试为 LLM Agent 的工具建立安全模型，并据此在运行时授权。

四步：learn（效果差分模糊测试，得到工具行为树）→ autostd、derive（连成资源关系图，自动定标准，生成推导树模板）
→ tree、compiler、llm（任务推导树：答案引导的上限、零大模型只锚定、一次大模型选择题）→ monitor（预测、检查、暂存、提交前核对）。
适配器：runner（AgentDojo）、tau（τ-bench）、mcp（MCP 服务器）；pipeline 把监控接到 AgentDojo 的端到端流水线上。"""
