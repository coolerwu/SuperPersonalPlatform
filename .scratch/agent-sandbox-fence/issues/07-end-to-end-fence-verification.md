# 07: 端到端围栏验证

**What to build:** 在 macOS 与 Linux（含生产机）按清单验证围栏的每条路径与每个入口：禁区的读、写、rename、复制、脚本读取；仓库内 git；`knowledge` MCP 的读写；关闭知识库开关后的完全不可达；沙箱不可用时的 fail-closed。失败项记录并另开票。

**Blocked by:** 02 — 全 Agent 的 Bash 沙箱禁区；03 — 文件工具禁区 guard；04 — 沙箱状态的可见性；05 — 镜像重置不再保留备份

**Status:** ready-for-human

## Comments

2026-12-11 自动化层面已覆盖：沙箱配置两档、旧 CLI 禁用 Bash、缺依赖 fail-closed、文件工具禁区拒绝（含 `..`、祖先目录、符号链接、无法解析路径）、知识库镜像重置成功与删除失败、状态接口字段。未执行的部分：macOS 与 Linux 生产机上的真实命令验证（`cat`/`rg`/`python`/`cp`/`mv`、`mv` 禁区目录、仓库内 git、知识库 MCP 读写、关闭开关后的不可达）。

- [ ] macOS 清单全部通过
- [ ] Linux（生产）清单全部通过：CLI 版本、bwrap/socat、AppArmor
- [ ] 开关关闭的 Agent 对知识库完全不可达
- [ ] `mv` 禁区目录/文件、符号链接、`python` 脚本读取全部失败
- [ ] 仓库内 `git add/commit` 正常，MCP 与网页端功能正常
- [ ] 失败项已记录并开票
