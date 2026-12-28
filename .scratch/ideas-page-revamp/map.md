# 地图：想法页改版

## Destination

一份新的想法页改版规格（`.scratch/ideas-page-revamp/spec.md`）：把「视觉重做 + Markdown 记录体验 + 语音转文字 + 补齐页面功能」梳理成可直接进入实现的规格。这张地图只产出决策与规格，不在地图里写代码。

## Notes

- 现状：想法页（`apps/web/src/components/IdeasPage.tsx`）是纯 `textarea` 输入 + 纯文本展示，事项列表是简单按钮卡片。用户反馈：页面太丑、功能太少、输入框不是 Markdown、要支持语音输入。
- 边界：这次只动用户侧页面体验；ADR-0013 的 Agent 边界不变（用户独占写入、Agent 只有 `ideas_list` / `ideas_read` 只读工具、无搜索工具、无复盘流程）。
- 语音输入＝**语音转文字**：复用聊天语音输入与 `/api/asr/transcribe`（DeepSeek ASR，≤2 分钟，ffmpeg 转码），转写文字填入/追加到输入框，不自动保存草稿，不保存音频。
- 领域词汇以 `GLOSSARY.md` 为准；术语用「事项」「想法草稿」，不单用「草稿」。
- 视觉原型：`.scratch/ideas-page-revamp/prototype.html`（票据 02，三变体 A/B/C，待用户裁决）。
- 每个会话先读本文件，再按需读票据；相关技能：grilling、domain-modeling；视觉方向用 prototype。
- 规格定稿后，实现阶段预期同步 `GLOSSARY.md`、`CLAUDE.md`、`README.md`、`docs/architecture/business-pages.md`。

## Decisions so far

- [这一版想法页改版包含哪些功能](issues/01-scope.md): 核心 6 项 = Markdown 输入（保存 Markdown 源文原样、草稿按 Markdown 渲染、输入框自动增高不出滚动条）+ 编辑也用 Markdown + 图片灯箱 + 视觉重做 + 事项改名 + 语音转文字；整理类与导出、复制放第二批（Out of scope）。
- [Markdown 输入与渲染做到什么形态](issues/03-markdown-editor.md): 源码模式 + 语法着色，引入 CodeMirror 6（`@codemirror/state`、`view`、`lang-markdown`、`commands`、`language`，MIT，新依赖已确认）；自绘工具栏（标题/加粗/斜体/列表/待办/代码/引用/链接）+ 预览开关；渲染沿用聊天 Markdown 组件（GFM、代码高亮+复制、`$$` 公式、单回车换行、不渲染原始 HTML）；自动增高约半屏封顶；编辑复用同一套。
- [语音转文字在想法页输入框上的交互](issues/04-voice-interaction.md): 麦克风按钮与「添加图片」并列（新建/编辑都有）；转写文字追加到输入框末尾、不自动保存；状态与提示全部沿用聊天（波形 + 计时、2 分钟自停、「正在转写…」、太短/无内容/权限拒绝提示、录音或转写中保存禁用）；ASR 未启用时隐藏按钮。
- [新版想法页的视觉方向与布局](issues/02-visual-direction.md): 用户选 B「单列专注流」——顶部横向事项胶囊切换、当前事项标题与操作、输入框、单列约 760px 草稿流（时间在左轨道、无卡片边框、悬停出操作）；A 双栏工作台与 C 看板+抽屉不采纳。
- [想法输入框的保存快捷键](issues/06-save-shortcut.md): 废止「回车即保存」；Enter 换行（组字中的 Enter 不触发），点「保存」按钮或 ⌘/Ctrl+Enter 保存；编辑想法草稿同样键盘行为，Esc 取消。
- [把地图决策收敛成想法页改版规格](issues/05-write-spec.md): 规格定稿 `.scratch/ideas-page-revamp/spec.md`（ready-for-agent）；`GLOSSARY.md` 新增「语音转文字」；唯一接口变化为 `PATCH /api/ideas/items/{id}` 接受 `title`。

## Not yet specified

- 无：地图已走完，目的地规格在 `.scratch/ideas-page-revamp/spec.md`；实现与拆实现票据另起。

## Out of scope

- 任何 Agent 侧边界变化：Agent 写回、Agent 搜索工具、跨事项 Agent 读取、从聊天/微信记录想法、同步到知识库（ADR-0013 锁定不动）。
- 保存音频或语音消息（只做语音转文字）。
- 第二批候选（本规格明确不做，将来另开）：E 页面内搜索、G 想法草稿移动到其他事项、H 想法草稿置顶/折叠、I 跨事项最近想法时间线、J 删除可撤销/回收站、K 导出/复制单条想法草稿。
- 实现本身与拆实现票据：规格定稿后的下一阶段。
