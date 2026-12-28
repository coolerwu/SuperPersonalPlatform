# 把地图决策收敛成想法页改版规格

Type: task
Status: resolved
Blocked by: 02, 06

## Question

把地图 Decisions so far 与各票据答案收敛成 `.scratch/ideas-page-revamp/spec.md`（格式参照 `.scratch/idea-drafts/spec.md`：Problem Statement / Solution / User Stories / Implementation Decisions / Testing Decisions / Out of Scope / Further Notes）。

同步工作：

- `GLOSSARY.md`：新增术语（如「语音转文字」）按词条格式写入，与「输入框草稿」「想法草稿」区分。
- 列出实现时要同步的文档：`CLAUDE.md`、`README.md`、`docs/architecture/business-pages.md`。
- 接口变化只有一件：事项改名需要让 `PATCH /api/ideas/items/{id}` 接受 `title`（现在只收 `status`）；核对无其他数据/接口变化。

完成后，实现与拆实现票据在规格定稿后另起，不在这张地图内。

## Answer

- 已写出 `.scratch/ideas-page-revamp/spec.md`（Status: ready-for-agent），结构同 `idea-drafts/spec.md`，收敛了地图 Decisions so far 与票据 01/02/03/04/06 的全部决策，含用户补充的「去掉页面标题与说明文字」。
- `GLOSSARY.md` 在「Agent 与会话」节、「输入框草稿」词条之后新增 **语音转文字（speech to text）** 词条（_避免_：语音输入、语音消息、语音转写）。
- 核对接口与数据：唯一接口变化是 `PATCH /api/ideas/items/{id}` 增加 `title`（`IdeaItemUpdate` 目前只有 `status`）；`idea_drafts.content` 本来就是纯文本列，保存 Markdown 源文不需要 schema 改动；无其他数据/接口变化。
- 实现时要同步的文档已列在规格 Further Notes：`CLAUDE.md`、`README.md`、`docs/architecture/business-pages.md` 的想法页段落（编辑器、渲染、语音转文字、灯箱、改名、快捷键、新依赖 CodeMirror 6）。
- 地图目的地（改版规格）达成；实现与拆实现票据另起。
