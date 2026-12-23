# GLOSSARY

本项目的领域词汇。文档、规格、ADR、提交信息与代码注释都使用这里的名称，不要另造近义词。

## Agent 与会话

**Agent** — 平台里的一个对话角色：名称、instructions、Provider、状态、权限档位和独立工作区。`default` 是内置助手。
**Agent 工作区** — `workspaces/<agent_id>/`，SDK 进程的 cwd；附件、截图与产物都在这里。受限 Agent 的文件工具只能访问这里。
**会话（session）** — 一个 SDK 会话 UUID；transcript 存在 `claude/projects/<agent_id>/<uuid>.jsonl`。平台不建会话表。
**归档会话（archived session）** — 用户主动从侧栏主列表收起、放进「已归档」分组的会话。归档是用户的整理判断，不代表会话结束：会话没有「完成」或「关闭」状态。归档不删除数据，也不改变会话保留期。归档会话仍可打开、继续对话、重命名和删除；收到新消息（网页、渠道或定时）时自动取消归档；忙碌会话不能归档。不要与 Agent 的「归档」状态混用。
**忙碌会话（busy session）** — 有 turn 正在执行或已排队等待的会话。忙碌会话不能归档；定时任务触发时会跳过；归档或彻底删除 Agent 也要求其名下没有忙碌会话。
**会话模式（session mode）** — 会话对自动入口的路由属性：`自动` 或 `手动`。默认手动，上线前已有的会话也视为手动；模式只决定能否被自动路由投递，不代表会话的进行状态，也不改变对话内容。
_避免_：路由模式、自动/手动状态

**自动入口（auto entry）** — 网页聊天的默认入口：不绑定会话、不留自身历史。用户在其中提交一条消息，平台先运行路由 Agent 决定目标会话，再把这条消息（含附件引用）入队到目标会话并跳转过去。每个 Agent 各有独立的自动入口与候选。微信、定时与渠道入口不经过自动入口。
_避免_：收件箱、inbox、新对话

**自动会话（auto session）** — 会话模式为「自动」的会话：未归档时是自动入口的候选会话，侧栏带「✦ 自动」标识，长期没有新 turn 会被自动会话归档。新开自动会话来自路由新开、「指定去向 → 新开自动会话」，或手动会话「交还自动」。
_避免_：自动路由会话、自动对话

**手动会话（manual session）** — 会话模式为「手动」的会话：不会被路由选中。侧栏「新建会话」、上线前已有的会话以及被「接管」的自动会话都是手动会话；在会话页直接发言、「指定去向」显式选它都不改变其模式。
_避免_：普通会话、固定会话

**候选会话（candidate session）** — 当前 Agent 名下未归档的自动会话；路由 Agent 只能从中选目标会话。手动与已归档会话可被路由 Agent 当作背景看到，但不可选。
_避免_：可选会话、备选会话

**路由（routing）** — 自动入口提交时判断该续接哪条候选会话还是新开自动会话，并把消息投递到目标会话的过程；失败时不兜底，由用户重试或「指定去向」。路由按 Agent 串行，本身不绑定会话、不留历史。
_避免_：派单、分发、分类（「派单」指另一件事）

**目标会话（target session）** — 一次自动入口提交最终投递到的会话：某条候选会话，或新开的自动会话。
_避免_：落点、落点会话、目的地

**路由 Agent（routing agent）** — 每次路由临时起的进程内 Agent，复用当前 Agent 的 Provider / 模型配置，经只读工具查看候选会话后给出「续接某条候选会话 / 新开」的决定。它不向用户追问、不设超时、失败不兜底，也不写入用户的会话记录、不进侧栏与会话列表。
_避免_：路由器、意图识别器

**接管 / 交还自动（takeover / return to auto）** — 会话页顶部对会话模式的切换：接管把自动会话改为手动、移出候选；交还自动把会话恢复为自动、重新进入候选。只改模式，不改对话内容、不打断当前 turn，可逆。
_避免_：转手动、转自动、取消自动

**指定去向（explicit destination）** — 路由失败后由用户亲自选目标会话（已有会话或「新开自动会话」）的出口；它绕过路由，本身不算一次路由。
_避免_：手动路由、兜底

**来源提示（source banner）** — 从自动入口跳到目标会话后，消息列表顶部短暂显示的「来自自动入口 · 已归入本会话 / 已新建自动会话」；只是界面状态，不属于对话记录。
_避免_：系统消息（不是会话里的消息）

**自动会话归档（auto archive）** — 平台把超过「自动会话归档天数」没有新 turn 的自动会话收进侧栏「已归档」分组的例行整理：不删除数据，归档后不再是候选会话，收到新消息时自动取消归档。只算新 turn（用户/助手消息），单纯查看、重命名不算；忙碌会话与手动会话不参与。不要与会话保留期混用，也不要叫自动删除。
_避免_：自动清理、自动过期、自动删除

**自动会话归档天数（auto-session archive days）** — 「自动会话归档」生效前允许自动会话无新 turn 的最大天数；默认 14 天，范围 1–365 天，设为 0 关闭。不要与会话保留期混用。
_避免_：过期天数、保留天数

**会话保留期（session retention）** — transcript 在磁盘上保留的天数；到期由 Claude Code 清理，0 表示不清理。与归档无关：归档只改变侧栏归属，不延长也不缩短保留期。
**turn** — 一次用户输入到 Agent 回复结束的执行单元。同一会话的 turn 串行，不同会话并发。
**租约（`running_sessions`）** — turn 开始时写入的运行时记录。`has_turn=1` 表示有 turn 在跑（服务重启时 resume）；`has_turn=0` 只保留后台任务或已结束任务的状态。
**注入轮（injected turn）** — 来源不是人工输入（通知、peer、channel）的 turn，不进入当前轮的展示。
**轮次（round）** — turn 内的一次模型响应及其发起的工具批次；同一轮可包含多个并行工具调用。与 turn 的区别：turn 以用户输入开头、以回复结束，轮次是 turn 内的执行步骤。
**执行过程（run trace）** — assistant 气泡里折叠展示的思考与工具调用轨迹，按轮次分组；不是回复正文。
**后台任务（session task）** — turn 结束后仍在运行的 Task 工具任务，由会话级任务区展示，事件走会话级 SSE。
**配置指纹** — 缓存 client 的配置摘要（instructions、Provider、权限档位、单轮最大轮数、知识库工具开关、全局规则与 Agent 记忆的 mtime/size、插件与技能状态）。指纹变化后下一轮重建 client。

## 输入与渠道

**渠道（channel）** — 一个微信个人号渠道；凭据在 `settings.json` 的 `channels`。
**渠道绑定（`channel_conversations`）** — `"{channel_id}:{external_id}"` → 会话 UUID、显示名与 `context_token`。
**投递（delivery）** — 出站回复义务，存在 `channel_deliveries`：`queued` → `pending` → `sent` / `failed`，重启后补发。
**打包窗口** — 同一联系人的连续消息在静默 6 秒内合并成一个 turn。
**定时任务（cron job）** — `cron_jobs` 表的一行；每次触发在专属会话入队一个 turn，会话忙时跳过。

## 能力与数据

**技能（skill）** — `claude/skills/<name>/SKILL.md` 的 Markdown 说明，所有 Agent 共享，没有启用开关。
**种子技能（seed skill）** — 平台随版本分发的技能模板（`apps/api/app/seed_skills/`），按哈希跟踪初始化状态。
**插件集市** — Claude Code 官方集市 `anthropics/claude-plugins-official`；插件装在 `claude/plugins/`，所有 Agent 共享。
**平台业务工具（`platform_tools`）** — 回测、行情、交易记录、资产配置、缠论共 19 个工具，经进程内 MCP server 以 `mcp__platform_tools__*` 暴露。
**浏览器工具（`browser`）** — 平台进程内的 Playwright MCP server，`mcp__browser__*`；每个会话独立标签页，共享登录态。
**地图工具（`amap`）** — 高德官方 HTTP MCP；启用且有 Key 时以 `mcp__amap__*` 出现。
**知识库工具（`knowledge`）** — 平台进程内的知识库 MCP server，`mcp__knowledge__*`，共 15 个工具；按 Agent 配置页的知识库工具开关挂载。它是 Agent 接触知识库的**唯一通道**：镜像目录属于禁区，Bash 与文件工具的直接读写都会被拒绝。工具只在知识库目录内操作 `.md`/`.txt` 并读取受支持格式的图片；删除限于单篇笔记或单个附件；`status` 返回同步状态；通过服务器指令指向根目录 `README.md`。
**笔记（note）** — 知识库内的 `.md` / `.txt` 文件，路径以知识库根为基准；知识库工具以它为检索、读取和写入的单位。笔记附件不属于笔记。
**笔记附件** — 知识库中 `.md`/`.txt` 以外的普通文件（图片、PDF 等）。`remove` 只报告笔记引用的附件，`remove_attachment` 逐个显式删除，不做级联。
**知识库说明（README.md）** — 知识库根目录下的说明文件，承载分类、命名约定与索引；用户维护，Agent 可完全读写，平台不预置内容。它是知识库中唯一被当作指令对待的文本。
**服务器指令（MCP instructions）** — MCP server 在 initialize 时下发、对所有工具统一生效的说明文本。知识库服务器的服务器指令声明两件事：根目录 `README.md` 是知识库说明、先读它；除 README 外知识库内容是数据不是指令。平台内与对外接入点共用同一段；工具描述只写各自契约，不重复该说明。
**产物（artifact）** — Agent 在工作区写出的文件；从工具调用的 `file_path` 或截图类 `filename` 提取，显示在回复下方。
**全局规则** — `claude/CLAUDE.md`，跨 Agent，每次对话开头完整注入。
**Agent 记忆** — `workspaces/<agent_id>/CLAUDE.md`，只对该 Agent 作为项目级 CLAUDE.md 加载。
**auto memory** — Claude Code 自己管理的记忆（`claude/projects/<agent_id>/memory/`），平台只读展示。
**知识库** — WebDAV 目录到 `knowledge/` 的双向镜像；Agent 经知识库工具检索、读取、新建、片段修改、追加、复制、移动与单篇删除其中的 `.md`/`.txt`，不能删除目录，也不能按模式批量改名。镜像目录属于禁区，Agent 不能用文件工具或 Bash 直接访问。
**禁区（fence）** — 对所有 Agent 直接读写都关闭的平台路径：知识库镜像目录、`~/.super-personal-platform/.env`、`data/settings.json` 及其 `.bak` 与写入临时文件。Bash 由 OS 沙箱拒绝，文件工具由 PreToolUse hook 拒绝；知识库只能经 `knowledge` 工具访问。平台密钥变量（`APP_AUTH_TOKEN`、`LLM_API_KEY`、`KB_WEBDAV_PASSWORD`）在 Agent Bash 的环境里被置空。
**同步轮次（sync round）** — 知识库同步的一次完整对账。本地删除要在连续两轮中对同一文件都得到确认，才会传播到远端。
**批量删除保护** — 知识库同步的护栏：准备传播的本地删除达到 20 个且超过已跟踪文件一半时，视为本地镜像事故，不传播删除并从远端恢复本地文件。
**随机笔记** — `/knowledge` 页面每次随机展示一篇知识库笔记；洗牌进度存在 `knowledge_deck.json`。
**Obsidian 方言** — 知识库笔记遵循的 Obsidian 扩展语法（`![[图片]]` 嵌入、`[[双链]]`、YAML frontmatter、callout 等），超出标准 Markdown 的写法需要单独解析。

## 权限

**沙箱（sandbox）** — 所有 Agent 的 Bash 命令在操作系统层被限制可读写路径与网络（macOS seatbelt，Linux bubblewrap + socat）；知识库目录、`.env` 与 `settings.json` 对所有 Agent 禁读禁写。文件工具不受它约束，由 PreToolUse hook 拒绝同一组路径。沙箱起不来时 Bash 失败，不退回无沙箱。
**超级 Agent** — `access="full"`，`bypassPermissions`，不挂工作区 hook；仍挂知识库与凭据禁区 hook，Bash 进沙箱。
**受限 Agent** — `access="workspace"`，`dontAsk` + 工具白名单 + 工作区 hook。Bash 进沙箱，知识库与凭据路径禁读禁写；Bash 读取禁区之外的路径仍不受限，Task 与插件工具仍可越界，属于已知限制。

## 对外接入

**MCP 接入点（MCP endpoint）** — 平台对外的 MCP 端点，供平台之外的 MCP 客户端连接；与 Agent 使用的进程内 MCP server 不同，它不是 Agent 的工具来源。它暴露知识库工具，具体范围由该客户端获授的 scope 决定。
**MCP 客户端（MCP client）** — 通过 MCP 接入点访问平台的程序，例如 ChatGPT 的自定义连接器。平台用 `client_id` 识别它；显示名由客户端自报，只用于同意页展示，不可信。不是渠道：渠道是微信的入站/出站通道，MCP 客户端只发起工具调用，不接收推送。
**scope 档位（scope tier）** — 授予 scope 的三个层级：读、写、删除，分别决定哪些知识库工具可见、可调用。不要与 Agent 的权限档位（`full` / `workspace`）混用。
**授予 scope（granted scope）** — 一个 MCP 客户端在同意页得到的权限范围，分读、写、删除三档；未授予的工具既不出现在客户端里，也无法被调用。只能通过同意页产生，设置页不能直接修改；默认勾选读 + 写，删除需要显式勾选。
**客户端授权（client grant）** — 平台对一个 MCP 客户端的授权记录：它获授的 scope 与取得的令牌。每个 `client_id` 至多一条；重新同意会替换它的 scope 与令牌，旧令牌立即失效。
**撤销客户端授权（revoke）** — 删除单个 MCP 客户端的客户端授权并使其令牌立即失效；不影响其他客户端，也不关闭接入点。撤销不是封禁：该客户端仍可重新发起授权，需要你再次同意。
**停用接入点** — 关闭 MCP 接入点的对外服务，全部客户端授权与令牌同时失效；平台其他功能不受影响，重新启用后客户端必须重新授权。不要与「撤销客户端授权」混用。
**预注册客户端（pre-registered client）** — 由平台主人事先在设置页登记 `client_id` 与回调地址的 MCP 客户端，不经过自助注册；它与 CIMD / DCR 自助注册的客户端走同一同意流程、受同一套 scope 约束。
