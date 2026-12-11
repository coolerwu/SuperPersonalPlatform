# 03: 文件工具禁区 guard

**What to build:** 所有 Agent 的文件工具（Read、Write、Edit、MultiEdit、NotebookEdit、Glob、Grep）触碰禁区路径时被拒绝，并给出可读提示：知识库请改用 `knowledge` MCP，凭据文件属于平台机密。路径按真实路径解析，`..`、绝对路径越界与符号链接逃逸一律拒绝；不扫描 Bash 命令文本。

**Blocked by:** 01 — 共享路径围栏与固定临时名

**Status:** done

- [ ] 禁区内的文件工具调用被拒；禁区外放行；`knowledge` MCP 工具不被误伤
- [ ] full 与 restricted 两个档位都生效；restricted 的工作区限制保持不变
- [ ] `..`、绝对路径越界、符号链接逃逸被拒
- [ ] 拒绝提示能正确引导：知识库 → MCP；凭据文件 → 平台机密
