# ADR-0008: 会话归档状态存于 SDK tag

- 状态：Accepted
- 日期：2026-12-07

## 背景

会话没有平台表（ADR-0001），侧栏之前只有重命名与删除。现在需要「归档」：把已完成的会话从主列表收起、数据完整保留、随时可恢复。归档标记需要一个持久存储点，候选是 SDK tag（写进 transcript 的 tag 行）、`settings.json` 映射与 `app.db` 新表。

## 决策

- 归档用 SDK tag 表示：归档写 `tag_session(id, "__hidden")`，取消归档写 `tag_session(id, None)`；`session_catalog.list_sessions` 读取 `SDKSessionInfo.tag` 过滤。
- SDK 文档明确把 tag 作为软删除（soft-delete）的扩展点，`delete_session` 的文档即建议用 tag + 列表过滤实现；状态跟着 transcript 走，不需要 schema 变更，也不会出现第二个事实来源。

## 后果

- 归档标记随 transcript 生命周期：保留期清理不区分归档会话。因为归档意味着用户要求长期保留，`runtime.session_retention_days` 的默认值改为 0（不清理）；设置项保留，用户仍可自定义清理天数，已部署实例的现有配置不被默认值改写。
- tag 只有一个字符串字段；若以后要加置顶等第二种标记，先设计编码方案，不要加第二个 tag 字段。
- 该 tag 在 Claude Code CLI 中可见，属于可接受的暴露。
