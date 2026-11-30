# 技能、插件、工具与记忆

`CLAUDE.md` 的细节部分：技能与种子技能、插件集市、平台业务工具与浏览器/地图工具，以及记忆、知识库和随机笔记。

## 技能、插件与工具

- 技能：全局 `claude/skills/<name>/SKILL.md`；初始化模板在 `apps/api/app/seed_skills/`（`quant-backtest`、`cron-scheduler`、`trade-journal`、`allocation`、`chanlun`、`web-browser`），按「工具清单 + 组合方式 + 硬契约」组织；`web-browser` 是平台内置浏览器的使用说明，随平台版本分发。技能只是初始化参考：`.seed_state.json` 记录初始化哈希，未修改的随版本更新，改过的永久跳过，用户删除保留墓碑不复活（模板先退役再回归时除外），模板移除只删记录保留本地文件；保留的副本归入「其他技能」。来源分 `initial` / `ai` / `manual`，技能页显示「已调整」，任何技能都可删除；技能没有启用开关，所有 Agent 自动共享；平台没有给 Agent 定时任务工具，也不提供技能创作工具。
- 插件集市：「插件」页（`/plugins`）管理 Claude Code 官方集市 `anthropics/claude-plugins-official`；插件以 user scope 装进运行时 `claude/`（`settings.json` 的 `enabledPlugins`、`plugins/`），所有 Agent 共享。平台调用 SDK 内置 CLI（与 runner 同一二进制）执行 `plugin` 命令，启动与读取不联网；`settings.json`、`plugins/installed_plugins.json` 与 `.plugins-revision` 纳入 client 配置指纹，安装/启停/更新/卸载后下一轮对话重建。插件可带 hooks/MCP，平台不提供沙箱。集市 `playwright` 插件已卸载，浏览器能力改由平台进程内 MCP 提供。
- 平台业务工具：回测 4 个、行情 2 个、交易记录 5 个、资产配置 6 个、缠论 2 个，共 19 个，通过进程内 `platform_tools` SDK MCP server 暴露为 `mcp__platform_tools__*`；runner 为每个缓存的 client 构建 server，插件自带 MCP 继续并存。server 配置 `timeout`（至少 180 秒）和 `disableAutoBackground`，覆盖 `backtest_run` 约 90 秒等待。工具页读取每个 Agent 最近一轮 init frame 的 `tools` / `mcp_servers` / `skills` / `plugins` / `plugin_errors`，不维护 Claude 工具清单；MCP 连接状态优先取活跃会话的实时查询（`GET /api/tools/mcp-status`，取该 Agent 最近使用的缓存 client），没有缓存 client 时回退到 init frame 快照，连接失败的 server 可通过 `POST /api/tools/mcp-servers/{name}/reconnect` 重连（对该 Agent 的缓存 client 并发重试）。
- 浏览器工具：进程内 `browser` SDK MCP server 提供 `mcp__browser__navigate/snapshot/click/type/fill_form/press_key/select_option/wait_for/navigate_back/tabs/take_screenshot/console_messages/close`，复用 `BrowserSession`（venv 的 Playwright + Chromium，无需 Node/npx）；每个会话独立 `chat-<id 前缀>` 标签页、共享 `data/browser_state.json` 登录态，懒启动、空闲 `BROWSER_IDLE_SECONDS`（默认 300）回收、`runner.close_all()` 之后优雅关闭；截图文件名必须是工作区相对路径且以 `.png` 结尾。全局标签页满额时按创建顺序关闭其它会话的标签页（本会话标签页不动，驱逐不等目标 tab 操作锁），本会话自己占满时才返回 `shared browser tabs` 错误；其它会话的标签页都在执行操作时不会驱逐，返回“稍后重试”的共享配额错误。页面渲染进程崩溃由 `page.on("crash")` 标记，下次访问时摘除并重建该标签页，单页崩溃不重置共享浏览器。`web_search`/`web_fetch`、`skill_save` 仍未接入，搜索走内置 WebSearch/WebFetch。见 ADR-0004。
- 地图工具：配置页「地图」全局启用高德官方 HTTP MCP（`amap`，`https://mcp.amap.com/mcp?key=...`，需要高德 Web 服务 Key）。启用且有 Key 时 Runner 把 `amap` 加入 `mcp_servers`，模型可调用 `mcp__amap__*`（POI、地理编码、路线、距离、天气等）；停用或无 Key 时不连接。Key 存在 `settings.json` 的 `maps` 节，`GET/PUT /api/maps` 只返回 `enabled`、`provider`、`has_api_key`，CLI stderr 调试日志中的 Key 脱敏；改 Key/开关后同一会话的下一轮对话重建 client。Key 会进入 SDK 启动 CLI 的 `--mcp-config` 参数，单用户宿主机上本机用户可通过 ps 查看。本期不做地图 UI，也不做 per-Agent 开关。
- 交易记录与资产配置的写入工具对 Agent 开放；`langchain-core` 暂留，用于工具包装。

## 记忆、知识库与随机笔记

- 记忆：记忆页有两张卡片——全局规则 = `claude/CLAUDE.md`（user 级 memory，每次对话开头完整注入、不按相关性筛选，适合必须遵守的规则，跨 Agent，编辑后留 `.bak`，mtime/size 入 client 配置指纹）；Agent 记忆 = `workspaces/<agent_id>/CLAUDE.md`（记忆页按侧栏 Agent 编辑，作为项目级 CLAUDE.md 只对该 Agent 生效，mtime/size 入指纹）。Agent 指令在 `settings.json`；Claude auto memory（`claude/projects/<agent_id>/memory/`）由 Claude 管理，记忆页只读展示；平台没有记忆表、记忆工具、`/memory` 指令或整理记忆。
- 知识库：`KnowledgeSyncRuntime` 在进程内把 WebDAV 目录双向同步到 `knowledge/`；删除双向传播，本地删除要连续两次同步确认（单轮 20 个以上且超过已跟踪文件一半按本地镜像事故处理，不传远端并恢复本地）；配置在 `settings.json` 的 `knowledge` 节；本版不挂载给 Agent。
- 随机笔记：`/knowledge` 页面每次随机展示 `knowledge/` 下一整篇 `.md`/`.txt` 笔记（Markdown 渲染、卡片内滚动），洗牌不重复、本轮看完自动重置；进度存 `data/knowledge_deck.json`（原子写），索引 60 秒缓存；`GET /api/knowledge/notes/random`；卡片「追问」切到聊天新会话并预置引用（路径 + 正文前 6000 字），纯前端、不调模型。
