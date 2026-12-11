# ADR-0009: 知识库与凭据围栏，所有 Agent 的 Bash 沙箱

- 状态：Accepted
- 日期：2026-12-11

## 背景

`knowledge` MCP 之前只是知识库的可选入口，不是边界：全权 Agent（`bypassPermissions`、无沙箱）可以用 Read/Write/Bash 直接读写镜像目录；受限 Agent 的文件工具被工作区 hook 锁住，但 Bash 在沙箱里只限制写、不限制读，`cat knowledge/x.md` 照样能读。因此 per-Agent 的知识库开关关掉也挡不住直接访问。

同时，全权 Agent 可以读 `~/.super-personal-platform/.env` 与 `data/settings.json`：WebDAV 密码、Provider API Key、微信 `bot_token`、网页 token 都在里面；网络在 bypass 下是通的，读到凭据就能把整库拉走。

用户要求：知识库同步目录对所有 Agent 的直接读写一律拒绝，只能走 `knowledge` MCP；`.env` 与 `settings.json` 同样禁止读写；其他路径保持现状。

## 决策

- **所有 Agent 的 Bash 都进 OS 沙箱**（macOS seatbelt / Linux bubblewrap + socat）：`enabled=true`、`allowUnsandboxedCommands=false`、`failIfUnavailable=true`。沙箱起不来时 Bash 失败，不退回无沙箱。bypass 模式下默认可无沙箱重试，因此必须显式关掉。
- **禁区路径同时进 `sandbox.filesystem.denyRead` 与 `denyWrite`**：知识库同步目录、`APP_HOME/.env`、`data/settings.json`、`settings.json.bak`，以及确定名写入临时文件（`settings.json.tmp` / `settings.json.bak.tmp`）。只禁读时 macOS 对「可写根内只读禁区」的 rename 拦截不可靠；两条都设才走 write 段的移动拦截，Linux 则用 tmpfs / 只读 bind 让挂载点不可 rename。
- **平台密钥不进入 CLI 环境**：SDK 子进程继承平台 process env，生产的 systemd `EnvironmentFile` 会把 `APP_AUTH_TOKEN`、`LLM_API_KEY`、`KB_WEBDAV_PASSWORD` 放进去，Agent Bash 用 `env` 即可读到，绕过 `.env` 文件围栏。runner 的 `options.env` 用空值遮蔽这三个键；Agent 自己的 Provider Key 仍以 `ANTHROPIC_AUTH_TOKEN` 下发（CLI 必需）。
- **全权 Agent 放行 `allowWrite` 到 home**，禁区之外照旧可写；受限 Agent 保持工作区 + tmp。`denyWrite` 优先于 `allowWrite`。
- **文件工具由 PreToolUse hook 拒绝同一组路径**，对所有 Agent 生效：知识库提示改用 `knowledge` 工具，凭据文件提示平台机密。Glob/Grep 扫描禁区的祖先目录（如 `path=~`）也会被拒：递归扫描会读到禁区文件，这里有意选择过度拦截。不做 Bash 命令文本扫描（ADR-0003 已否）。
- **fail-closed 的可见性**：启动时检查沙箱依赖与 CLI 版本（最低 2.1.149，`sandbox.filesystem` 语义已验证）；不支持时禁用 Bash 并记错误日志，状态接口与设置页暴露结果。
- **知识库镜像不再保留 `.old-*` 备份**：重置时直接清空旧镜像与旧 state；`APP_KNOWLEDGE_DIR` 变更时旧目录由部署步骤手动清。知识库目录进 client 配置指纹。
- `knowledge` MCP、同步、网页与随机笔记都在平台进程内，不受沙箱影响；知识库只留 MCP 这一条路。

## 后果

- 全权 Agent 的 Bash 不再「想写哪写哪」：家目录之外只有临时目录可写（与普通用户权限一致），`.git/hooks` 与 `.git/config` 仍受沙箱保护；`git add/commit` 正常，`git config --local` 会失败。
- 给 home 写权限会让沙箱默认隐藏的凭据（`~/.ssh`、`~/.aws` 等）重新可读——与之前无沙箱的全权 Agent 一致，不算回归。
- 平台 Agent 在宿主机上执行 `deploy/prod.sh health|retention|smoke-archive` 会失败（脚本读 `.env` 取 token）；`pull|install|restart|status|logs` 不受影响。
- `.env` 首启后可以精简为 `APP_AUTH_TOKEN` + 代理 + 可选参数；`LLM_*` 与 `KB_WEBDAV_*` 只是种子。
- 被遮蔽的密钥变量在 CLI 环境里是空字符串，而不是不存在；`env` 里仍能看到变量名。
- 同一 OS 用户下的 `/proc/<pid>/fd` 等理论绕过、浏览器登录态访问 WebDAV、受信任插件/mod 仍在范围外；彻底隔离仍要靠独立用户/容器。
- 生产机需要 CLI 支持 `sandbox.filesystem` 与 Linux 沙箱依赖；升级后要复跑围栏验证清单。

## 改回成本

- 撤销围栏要改回 runner 的 sandbox 配置与 hook 注册并重启服务；没有数据迁移，缓存 client 随重启重建。
- 不可逆的部分是数据：已被重置清空的旧镜像没有 `.old-*` 备份，无法恢复。
- 放宽失败姿态（例如关掉 `failIfUnavailable` 或允许无沙箱重试）会让 Bash 退回无沙箱执行，等于撤销本 ADR 的核心保证，不只是回退一个开关。

## 被否方案

- **只靠 hook 或权限规则**：Bash 是通用解释器，命令文本扫描不可靠；没有内核层的文件访问控制，「各种命令都拒绝」无法兑现。
- **只封受限档**：`default` 固定 full，日常最常用的 Agent 仍然绕过，等于没解决。
- **把所有 Agent 关进工作区**：沙箱只管 Bash，文件工具不受它约束；那等于把 full 降成 workspace，与权限档位设计冲突。
- **独立 OS 用户 / 容器**：成本与部署复杂度高，属于 ADR-0003 的「方案 B」，本期不做。
- **自动删除旧镜像目录**：旧路径只能记在 Agent 可写的 state 里，作为删除依据有风险；改为部署时一次性清理。
