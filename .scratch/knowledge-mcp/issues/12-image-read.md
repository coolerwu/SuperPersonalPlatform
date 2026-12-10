# 12: 笔记内图片读取

**What to build:** 扩展 `read`：路径是 `png` / `jpg` / `jpeg` / `gif` / `webp` 且不超过 5 MB 时返回图片内容；PDF、SVG 与其他后缀、超限图片拒绝；图片与 `offset` / `limit` 同时出现时返回错误。实现前先用一个 spike 验证 SDK 的 MCP 工具结果能把图片内容块送到模型；不可用时退化为返回路径并提示用浏览器工具查看。`search` / `glob` / `find` 仍然只扫笔记，不扫图片。`manual` 与工具描述同步更新。

**Blocked by:** 06: 读写增强：分段、元数据与正则检索

**Status:** ready-for-agent

SDK spike 结论：`claude_agent_sdk` 的工具结果转换直接透传 `{"type": "image", "data": <base64>, "mimeType": ...}` 内容块，图片读取按主方案实现，无需降级。

- [x] 允许的后缀且 ≤5 MB 时返回图片内容；超限、PDF、SVG 与其他后缀拒绝
- [x] 图片与分段参数互斥；分段读取行为不受影响
- [x] SDK spike 有结论；不可用时按降级方案实现
- [x] `manual` 与工具描述同步更新
- [x] 新增测试覆盖成功与拒绝路径；全量测试与 lint 通过
