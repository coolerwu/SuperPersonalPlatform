# 01: 归档后端语义

**What to build:** 用户可以通过接口把会话归档或取消归档：归档后会话在列表接口中标记为已归档；忙碌会话归档被拒绝；不存在或跨 Agent 的会话被拒绝。归档状态在平台重启后保持。

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] 会话列表接口每行返回 `archived` 布尔字段；已归档会话仍出现在列表中（由前端负责分组），不被过滤掉。
- [ ] 新增 `POST /api/sessions/{id}/archive`，请求体 `{archived: true | false}`，`agent_id` 查询参数校验归属；归档写入 SDK tag（`__hidden`），取消归档清除 tag。
- [ ] 归档忙碌会话（会话注册表判定执行中或有排队 turn）返回 409；取消归档不受忙碌限制。
- [ ] 会话不存在或不属于该 Agent 返回 404；无效会话 id 的校验与既有重命名/删除一致。
- [ ] 归档状态在服务重启后仍能从 SDK 会话信息读出。
- [ ] 会话目录单测覆盖 tag 到 `archived` 的映射与排序；接口测试覆盖归档、取消归档、忙碌 409、跨 Agent 404。
- [ ] 文档：`docs/architecture/chat.md` 增补归档接口与会话列表字段说明。
