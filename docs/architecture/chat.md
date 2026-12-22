# 网页聊天与会话任务区

`CLAUDE.md` 的细节部分：聊天接口、SSE 事件与续传、排队/中断/取消、附件与产物、命令面板，以及会话级任务区与会话事件。

- 代码入口：SSE 端点 `apps/api/app/routers/sessions.py`；流事件映射 `apps/api/app/services/sdk_events.py`（`StreamMapper`），由 `services/claude_runner.py` 发布；历史回放 `services/session_catalog.py`；前端实时状态 `apps/web/src/App.tsx`（`applyStreamEvent`），渲染 `components/MessageList.tsx` 与 `components/ChatPanel.tsx`，执行过程的轮次分组规则在 `apps/web/src/runTrace.ts`。

## 网页聊天

- 接口：`POST /api/chat/messages` → `{session_id, turn_id, accepted}`；SSE `GET /api/sessions/{uuid}/stream?turn_id=...`；历史 `GET /api/sessions/{uuid}/messages?agent_id=...`（`&before=<message_id>` 取压缩分隔之前的更早历史，见下）；中断 `POST /api/sessions/{uuid}/interrupt` 返回 `{interrupted, cancelled_turn_ids}`，网页只丢弃被取消 turn 的占位消息，未被取消的排队追问继续跟随；历史把 `[Request interrupted by user]` 渲染为系统行，`No response requested.` 不显示；CLI 斜杠命令的协议行不原样显示：`<command-name>`/`<command-args>` 记录转成用户命令行（`/name args`），`<local-command-stdout>` 转成系统行（`Compacted` → 「上下文已压缩」，超 200 字符截断），压缩摘要行（内容以 `This session is being continued…` 开头）不显示原文、与相邻的 `Compacted` 合并为一条「上下文已压缩」（`variant="compaction"`）；命令协议行之外还有正文的消息原样保留；命令 `POST /api/chat/commands`（`/new` `/clear` `/stop` `/status` `/help`）。
- 压缩前的历史：SDK 会话链从压缩摘要开始，更早消息不返回。压缩分隔行（`variant="compaction"`）在列表首行时提供「载入更早的对话」入口，点击后请求 `messages?before=<分隔行 id>`；后端 `services/transcript_history.py` 直接解析 transcript 文件，按 `parentUuid` 回溯每段主链（过滤 sidechain、`isMeta`、工具结果行），跨多个压缩边界逐段拼回，历史最旧在前插到顶部，前端把视图定位回点击前的首行；载入结果只存于当前页面内存，刷新或 turn 结束重载后入口重新出现。
- 网页提交校验 Agent 为 active 且 session 属于该 Agent。SSE 事件除 `assistant_delta` / `reasoning_delta` / `tool_call`（带 tool_use id）/ `round_start` / `turn_end` 外，还包括子 Agent 的 `subagent_text` / `subagent_tool_call` 和后台任务的 `task_started` / `task_progress` / `task_updated` / `task_notification`；`round_start` 在每次模型响应开始时发出（来自原始 `message_start` 流事件），前端据此把实时「执行过程」按轮次分组；子 Agent 实时嵌在所属轮次派生它的工具下，并可在历史「执行过程」里按父工具调用懒加载完整 transcript（`GET /api/sessions/{uuid}/subagents`）；后台任务由会话级任务区展示、可在刷新/重连后恢复，并可通过 `POST /api/sessions/{uuid}/tasks/{task_id}/stop` 单独停止；历史每条 assistant 消息的 thinking/tool_use 保留为 `rounds` 的一组（`blocks` 仍是供产物提取的扁平列表），实时与历史同形：折叠标题「K 轮 · M 个工具」，没有思考的轮次前用「第 N 轮」占位。
- 同进程刷新会在数秒内通过 `current_turn_id` 重放当前轮缓冲；SSE 断线按事件序号自动续传，进程重启才丢失，历史从 transcript 重建；重连探活收到 401 时不重试，按登录过期切回登录页（见 `business-pages.md`），会话事件流的延迟重连也要求当前处于登录态。运行中排队的追问按提交顺序显示「排队中 N/M」，可通过 `POST /api/sessions/{uuid}/turns/{turn_id}/cancel` 单独撤回；`/stop` 仍一次取消当前与全部排队。
- turn 进入终态（完成/失败/取消）后按 turn id 清理未被历史内容匹配上的乐观用户行，避免上下文压缩后历史从压缩摘要开始、内容匹配失效时该行残留在回答下面；断线期间错过 `turn_end` 的轮次在重连探活确认结束后同样清理。SSE 事件带递增 id，`GET /api/sessions/{uuid}/stream?turn_id=...&after=N` 从下标 N（含）开始回放；客户端断线先查 `GET /api/sessions/{uuid}/turn?turn_id=...` 判断该轮是否仍可订阅，再按序号重连。
- 每条出站 prompt 以字典消息发送、带平台生成的 uuid 和 `origin=human`；`turn_end` 只由 `user_message_uuid(s)` 命中该 uuid 的 result 触发，注入轮或内部结果不结束当前轮；未归属的 result（旧 CLI、本地命令）回退到 origin 判断（None/human 视为本轮）。prompt 被吸收进注入轮时，其 result 仍凭 uuid 归属。
- 停止时前端冻结当前实时内容，历史已落盘则收敛为历史行，否则显示「已停止」行。切走会话或页面不可见时轮次完成/失败会在侧栏记未读点并在标签标题显示计数（仅内存）。侧栏会话行提供重命名弹窗，调用现有 rename 接口。会话归档：列表每行带 `archived`，归档/取消归档走 `POST /api/sessions/{uuid}/archive`（忙碌会话归档返回 409），已归档会话收进侧栏底部默认折叠的「已归档」分组，可打开继续对话；网页、渠道、定时的新 turn 入队时自动取消归档（重启恢复除外）。
- 命令面板：`GET /api/chat/slash-commands?agent_id=...` 返回 Claude Code init frame 的 `slash_commands`（排除终端绑定与平台重名项）；平台只处理自己实现的五个命令，其余裸命令只有出现在该列表里才作为普通消息转发给 Agent，未知命令回复当前可用列表。
- 附件：保存到 `workspaces/<agent_id>/uploads/`，单文件 10 MB；图片浏览器端缩到最长边 1600 px；消息里写文件名、相对工作区路径（`uploads/<name>`）和字节数，Agent 用文件工具按 SDK cwd 解析；旧 transcript 的 `/uploads/<name>` 兼容解析。手机端附件 chip 与执行过程路径 chip 可收缩、文件名限宽 160px（桌面 260px），消息滚动区不横向拖动。
- 产物：Agent 回复里的相对图片/文件链接按当前 Agent 工作区解析，经 `GET /api/agents/{agent_id}/files/{path}` 读取（可执行类型强制下载）；assistant 消息附带「产物」列表，来自 tool_use 的 `file_path` 与截图类工具 `filename`，实时事件 `tool_call.artifact`，工作区外路径不展示。回复末尾「产物」使用响应式网格：文本文件是整行宽度的文档卡片（高度约半屏、超出在卡片内滚动），通过 `GET /api/agents/{agent_id}/file-preview/{path}` 读取（扩展名白名单、512 KB 截断、UTF-8 解码），`.md` 按 Markdown 渲染、其他文本原样滚动；图片是方块缩略图，PDF/Office/压缩包显示类型图标；预览缓存在页面内。
- 消息操作支持整条复制/引用，也支持在单条消息内选中片段后划词引用；聊天页不显示顶部标题栏，手机端聊天视图顶栏只保留菜单按钮。回复中的 `markdown`/`md`/`text`/`txt`/`plaintext`/`log` 围栏自动换行，其他代码围栏保持横向滚动。
- 语音输入：配置页「语音识别」用全局 DeepSeek API Key；输入框麦克风按钮录音后上传 `/api/asr/transcribe`，后端 ffmpeg 转 16 kHz 单声道 WAV 再调 DeepSeek ASR；录音时输入框位置显示实时波形与计时，右侧「取消」丢弃录音、「终止」把文字放进草稿、「发送」立即发出；转写与发送期间输入框显示加载状态，提示以输入框上方临时 tips 展示；已有草稿不会隐式发送，120 秒自动停止按终止处理；单次最长 120 秒，音频不落盘；生产机已装 ffmpeg，本地需自行安装。录音与转写结果归属发起录音的会话：录音中切换会话会取消录音并提示，转写中切换则把文字追加进发起会话草稿（落点不是当前会话时在页面底部给出去向提示），「停止并发送」只发送到发起会话；发起会话不存在时丢弃并提示。

## 后台任务与会话任务区

- `running_sessions` 两用——`has_turn=1` 是 turn 租约，启动恢复只处理这种行；`has_turn=0` 保留后台任务或已完成任务的记录。`tasks_json` 保存任务快照，`SessionTaskService` 负责 `task_*` 实时广播、1 秒防抖写库、10 分钟保留、32 任务/64KB 上限和保活；`GET /api/sessions/{id}/tasks` 返回快照，`GET /api/sessions/{id}/events` 是会话级 SSE（先订阅再快照，断线重连靠新快照）。
- 前端在输入框上方显示会话级任务区，跨 turn 保留；有运行中任务时 client 不按空闲 TTL 逐出，每个任务从 `started_at` 起最多保活 10 分钟；client 逐出、连接超时、配置重建、服务关机或重启时任务标记「已中断」。每轮「执行过程」不再显示任务列表，只保留思考/工具/子 Agent；删除会话时同时 `forget` 任务行。
- 聊天页输入框上方显示当前会话的上下文用量胶囊（`GET /api/sessions/{uuid}/context-usage`，与 CLI `/context` 同源；按「上下文已用 X%」展示，避免被读成剩余比例）；只读已缓存 client，会话没有活跃 client 时不显示，turn 结束与会话切换时刷新。
