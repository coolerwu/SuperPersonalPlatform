# 04: 受限档放行

**What to build:** 受限档（`workspace`）Agent 在知识库开关打开时，五个知识库工具按服务器级白名单放行；开关关闭时不出现；Agent 对工作区之外其他路径的文件工具调用仍被拒绝。

**Blocked by:** 01: 知识库 server 骨架与 per-Agent 开关

**Status:** ready-for-agent

- [ ] 受限档 + 开关打开：`mcp__knowledge` 的全部工具可用（不做单工具白名单拆分）
- [ ] 受限档 + 开关关闭：知识库工具不可用
- [ ] 越界的文件工具调用（Read / Write / Edit / Glob / Grep）仍被拒绝
- [ ] 新增测试覆盖白名单的条件分支
