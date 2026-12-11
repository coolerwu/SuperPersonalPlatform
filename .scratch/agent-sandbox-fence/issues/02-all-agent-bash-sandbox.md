# 02: 全 Agent 的 Bash 沙箱禁区

**What to build:** 所有 Agent（包括 full/default）的 Bash 都在 OS 沙箱里运行。知识库同步目录、`.env`、`settings.json` 及其 `.bak` 与写入临时文件同时禁读、禁写：Bash 及其子进程无论如何拼接路径（变量、脚本、符号链接）都碰不到。全权 Agent 除禁区外照旧可写（放行 `~/`），受限 Agent 保持工作区 + tmp。沙箱不可绕道：不允许无沙箱重试；沙箱起不来时 Bash 直接失败。知识库同步目录变化后，缓存的 client 会在下一轮重建并跟随新路径。

**Blocked by:** 01 — 共享路径围栏与固定临时名

**Status:** done

## Comments

2026-12-11 实现与自动化测试完成。手工 E2E（`cat`/`rg`/`python`/`cp`/`mv`、仓库内 git、MCP 与网页端）未在本机执行，统一列在 07。

- [ ] full 与 restricted 两档的 client 都带上沙箱配置，禁区路径同时出现在禁读与禁写列表
- [ ] full 档放行 `~/` 写、restricted 档没有额外写路径；禁区不受放行影响
- [ ] 不允许无沙箱重试；沙箱起不来时 Bash 失败而不是静默运行
- [ ] CLI 不支持沙箱能力时 Bash 失败，并在日志里说明原因
- [ ] 手工验证：任何 Agent 的 `cat` / `rg` / `python` / `cp` / `mv` 触碰禁区全部失败，`mv` 禁区目录也失败
- [ ] 手工验证：禁区外的写入、仓库内 `git add/commit`、MCP 工具与网页端知识库不受影响
- [ ] 修改知识库同步目录后，下一轮 client 重建，禁区跟着新路径
