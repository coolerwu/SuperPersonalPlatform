# 知识库与凭据围栏：所有 Agent 的 Bash 沙箱

**Status:** ready-for-agent

## Problem Statement

`knowledge` MCP 现在的定位是「知识库的唯一结构化入口」，但实际不是：

- 全权 Agent（`access="full"`，`bypassPermissions`、无沙箱）可以用 Read / Write / Bash 直接读写知识库目录。
- 受限 Agent 的文件工具被工作区 hook 锁住，但 Bash 在沙箱里**读不受限**（只限制写），`cat ~/.super-personal-platform/knowledge/x.md` 照样能读。
- 因此 per-Agent 的「知识库工具」开关关掉也挡不住直接访问；MCP 只是可选入口，不是边界。
- 全权 Agent 还能直接读 `~/.super-personal-platform/.env` 与 `data/settings.json`：WebDAV 密码、Provider API Key、微信 `bot_token`、网页登录 token 都在里面。网络在 bypass 下是通的，读到凭据就能直接从 WebDAV 把整库拉走。

用户的要求：知识库同步到哪个目录，那个目录就**对所有 Agent 的直接读写一律拒绝**，只能走 `knowledge` MCP；`.env` 与 `settings.json` 同样禁止读写；其他路径保持现状。

## Solution

- 所有 Agent 的 Bash 都进 OS 沙箱（macOS seatbelt / Linux bubblewrap + socat），沙箱策略对禁区路径同时禁读、禁写。
- 文件工具由 PreToolUse hook 按同一张路径表拒绝。
- 全权 Agent 除禁区外照旧可写；受限 Agent 的写范围仍是工作区 + tmp。
- `knowledge` MCP、同步、网页与随机笔记都在平台进程内运行，不受沙箱影响；知识库只留 MCP 这一条路。
- 取消知识库镜像的 `.old-<时间戳>` 备份：重置时直接清空。

## User Stories

1. 作为平台主人，我希望任何 Agent（包括 `default`）的 Bash 都读不到、写不了知识库目录，除非它使用该 Agent 开启的 `knowledge` MCP。
2. 作为平台主人，我希望关掉某个 Agent 的「知识库工具」开关后，它完全碰不到知识库，而不是还能用 Bash 读。
3. 作为平台主人，我希望 Agent 读不到 `.env` 与 `data/settings.json` 里的 WebDAV 密码、Provider Key、微信凭据和网页 token。
4. 作为全权 Agent 的使用者，我希望除了这几处禁区，Bash 的其他读写行为与现在一致（能写 home、能在仓库里 git、能装依赖）。
5. 作为受限 Agent 的使用者，我希望它的写范围仍是自己的工作区，同时这些禁区也一并拒绝。
6. 作为平台主人，我希望沙箱起不来时 Agent 的 Bash 直接失败，而不是静默退回无沙箱。
7. 作为平台主人，我希望从 Agent 侧尝试读禁区时得到明确的拒绝提示，知道知识库应改用 `mcp__knowledge`。
8. 作为平台主人，我希望改知识库同步目录后，禁区跟着新目录走，旧镜像被清掉，不留下可读的副本。
9. 作为平台主人，我希望网页端的知识库页面、随机笔记与同步都不受影响。
10. 作为平台主人，我希望 `.env` 在首次启动后可以精简到只剩登录 token 与必要参数。

## Implementation Decisions

### 沙箱

- 所有 Agent（含 full/default）的 client 都设置 `sandbox`：`enabled=true`、`autoAllowBashIfSandboxed=true`、`allowUnsandboxedCommands=false`、`failIfUnavailable=true`。
- `allowUnsandboxedCommands=false` 是必须的：bypass 模式下 `dangerouslyDisableSandbox` 默认不弹审批，不加这一条 Agent 可以一条命令跳出沙箱。
- 沙箱只作用于 Bash 及其子进程；文件工具走 hook，MCP server 在平台进程内，都不受影响。

### 禁区路径

每条同时进入 `sandbox.filesystem.denyRead` 与 `denyWrite`：

- `settings.knowledge_dir` 经 `realpath` 后的绝对路径。
- `APP_HOME/.env`。
- `APP_DATA_DIR/settings.json`。
- `APP_DATA_DIR/settings.json.bak`（每次保存前的完整副本）。
- 确定的写入临时文件：把 `JsonStore._atomic_write` 的临时名从 `tempfile.mkstemp` 随机名改成 `settings.json.tmp` / `settings.json.bak.tmp`（单进程、单锁，无并发冲突），并加入禁区。

同时禁读禁写是必须的：只禁读时，2.1.149 的 macOS 沙箱对「可写根内的只读禁区」的 rename 拦截未验证；两条都设才会走 write 段的移动拦截。Linux 用 tmpfs / 只读 bind 挂载，挂载点本身不可 rename。

### 写范围

- 全权 Agent：`sandbox.filesystem.allowWrite=["~/"]`（文档支持带斜杠的 `~/`，裸 `~` 未验证），恢复禁区之外的写行为。
- 受限 Agent：保持默认（工作区 + tmp），不额外放行。
- `denyWrite` 优先于 `allowWrite`；禁区不受放行影响。
- 副作用记录：给 home 写权限会让默认隐藏的凭据（`~/.ssh`、`~/.aws` 等）重新可读，与当前无沙箱的全权 Agent 一致，不视为回归。

### 文件工具 hook

- 新增一个「禁区 guard」PreToolUse hook，对**所有** Agent 挂载；检查 `Read`、`Write`、`Edit`、`MultiEdit`、`NotebookEdit`、`Glob`、`Grep` 的路径字段。
- 路径按 `realpath` 解析，拒绝 `..`、绝对路径越界与符号链接逃逸；多根判断复用 `agent_guard` 的 `_inside` 思路。
- 拒绝时返回中文提示：知识库路径提示改用 `mcp__knowledge`；`.env` / `settings.json` 提示是平台机密。
- 不做 Bash 命令文本扫描：ADR-0003 已否掉这条路线，边界由沙箱负责；hook 只做文件工具与提示层。

### 知识库镜像与备份

- `KnowledgeSyncRuntime._reset_mirror` 从「改名保留 `knowledge.old-<时间戳>`」改为「清空旧镜像与旧 state」。删除放到线程里执行（`asyncio.to_thread` + `shutil.rmtree`），避免阻塞事件循环。
- 触发场景不变：WebDAV 地址/账号/根目录变化、state 缺失或不可读。数据影响明确：旧镜像里尚未同步出去的本地修改会丢失。
- `APP_KNOWLEDGE_DIR` 变更时旧目录不自动删除（旧路径只能记在 Agent 可写的 state 里，自动删有风险）；部署步骤手动清，写入 README。设置页/README 里「旧镜像保留为备份」的文案同步改掉。

### 配置与启动检查

- `knowledge_dir` 的绝对路径加入 client 配置指纹；目录变化后缓存 client 下一轮重建，禁区跟着新路径。
- 启动时检查沙箱可用性与 CLI 版本：CLI 不支持 `sandbox.filesystem` 时不得静默运行；Bash 失败并在日志/设置页说明原因。生产最低 CLI 版本写进 README。
- 沙箱依赖缺失时（Linux 缺 bwrap/socat、AppArmor 限制 userns）按 fail-closed 处理，Bash 直接失败。

### 文档同步

- 新增 ADR：所有 Agent 的 Bash 沙箱与禁区（权限模型变化，硬改回成本高）。
- 更新 ADR-0003：知识库与凭据路径不再适用「Bash 仍可越界」的已知限制；其余路径的限制保留。
- 更新 `GLOSSARY.md`：沙箱（所有 Agent）、超级/受限 Agent、知识库工具的「唯一入口」表述。
- 更新 `README.md`：沙箱节、`.env` 最小内容与种子清理、镜像不再保留备份、生产 CLI 版本与 bwrap/socat 前提。
- 更新 `CLAUDE.md`、`docs/architecture/capabilities.md`、设置页文案（删除「Agent 用文件工具直接读写知识库镜像目录」）、`config.py` 里过时的注释。

## Testing Decisions

- client options 捕获：full 与 restricted 两档都带上沙箱、`allowUnsandboxedCommands=false`、`failIfUnavailable=true`、正确的 `denyRead`/`denyWrite` 与 `allowWrite`。
- guard hook：禁区内的 Read/Write/Edit/Glob/Grep/NotebookEdit 被拒；禁区外放行；`..`、绝对路径、符号链接逃逸被拒；`mcp__knowledge__*` 调用不被误伤。
- 配置指纹：`knowledge_dir` 变化会改变指纹。
- 镜像重置：不再产生 `.old-*`；旧镜像与旧 state 被删除；删除失败有日志。
- 设置写入：临时文件名为确定值，原子替换与 `.bak` 行为不变。
- 前端：设置页与知识库提示文案的测试更新。
- 手工验证清单（macOS + Linux 各跑一遍）：`cat`/`rg`/`python -c open(...)`/`cp`/`mv` 禁区全部失败；`mv knowledge /tmp` 与 `mv .env workspace/` 被拒；仓库内 `git add/commit` 正常；MCP 工具可读可写；开关关闭后无任何入口。
- 生产验证：`claude --version` 满足最低版本、bwrap+socat 可用、守卫对 `default` 生效。

## Out of Scope

- 独立 OS 用户 / 容器隔离（ADR-0003 的「方案 B」）。
- 封禁其他平台数据：transcript、`data/browser_state.json`、`app.db`、业务数据文件。
- 浏览器 MCP 的 WebDAV 域名封禁（浏览器登录过坚果云时的残余路径）。
- Bash 命令文本扫描。
- 自动删除旧镜像目录、自动清理 `.env` 种子。
- 改变 `knowledge` MCP 的工具面或同步协议。

## Further Notes

- 残余风险：同一 OS 用户下的 `/proc/<pid>/fd` 等理论绕过不在本期；彻底隔离靠独立用户/容器。
- 沙箱保护 `.git/hooks` 与 `.git/config`：`git add` / `git commit` 正常，`git config --local` 会被拒；在仓库根目录启动命令。
- `allowWrite=["~/"]` 下 `~/.super-personal-platform/claude`（`CLAUDE_CONFIG_DIR`）仍受沙箱保护，Agent 改不了自己的 Claude 配置。
- `.env` 禁读后，平台 Agent 在宿主机上执行 `deploy/prod.sh health|retention|smoke-archive` 会失败（脚本读 `.env` 取 token）；`pull|install|restart|status|logs` 不受影响。
- 首启后 `.env` 可手动精简为 `APP_AUTH_TOKEN` + 代理 + 可选参数；`LLM_*` 与 `KB_WEBDAV_*` 只是种子。
- 启动目录的 `.env` 副本（生产不存在）不在禁区；如未来出现需单独处理。
- 2.1.149 的 Linux 沙箱用 tmpfs / 只读 bind 实现禁读；macOS 用 seatbelt 的 `file-write-unlink` / `file-write-create` 规则阻止 rename。生产升级 CLI 后需复跑手工验证清单。
