# 微信同一文本重复提问被静默丢弃

**Status:** ready-for-agent

## Problem Statement

2026-12-13，用户在微信里对 `/new` 之后重问同一句「你看看现在的知识库MCP呢」，平台没有任何回应。生产诊断确认：

- 该消息没有 `channel_inbounds` 记录、没有 `channel_deliveries` 行、没有 turn，也没有错误日志。
- `/new` 本身成功：会话绑定已切换到新 id，回复正常送达。
- 渠道 `active`、`last_seen_at` 持续刷新，轮询进程正常。

原因在微信 runtime 的文本级去重：同一联系人 300 秒内完全相同的非命令文本只处理一次，命中时只写 DEBUG 日志并直接 `return`。这个去重是跨会话的，`/new` 不会清除它。用户在新会话里重问相同问题，被当成 iLink 的重复回放吞掉了。

`channel_inbounds` 已经按 iLink 的 message_id 做幂等；文本级去重只是额外的兜底，但 300 秒窗口远超真实重放的时间范围，会误伤合法重复。

## Solution

- 文本级去重窗口从 300 秒缩短到 15 秒，只覆盖 6 秒打包窗口加一次轮询余量；同 message_id 的重放仍由 `channel_inbounds` 幂等兜底。
- `/new` 与 `/clear` 在完成新会话绑定前，清掉该联系人的文本去重记录：新会话里重复上一句是合法行为。
- 命中文本去重时写 warning（带 message_id），不再静默丢弃。

## User Stories

1. 作为微信用户，我希望 `/new` 之后重问同一句话能得到正常回复。
2. 作为微信用户，我希望隔一段时间（超过 15 秒）再发相同内容仍会被处理。
3. 作为微信用户，我希望 iLink 在打包窗口内重复回放同一条消息时不会被处理两次或两次入队。
4. 作为运维，我希望被去重丢弃的消息在日志里可见（warning + message_id），不再出现「什么都没发生」。
5. 作为微信用户，我希望其他联系人、其他渠道的去重记录不受本次清理影响。

## Implementation Decisions

- `CONTENT_DEDUP_SECONDS` 改为 15.0，注释说明它只覆盖批次窗口与一次轮询余量，不承担跨轮次去重。
- `_handle_message` 先计算 message_id，再做文本去重判断；命中时写 warning，包含渠道、发送者前缀与 message_id。
- 去重键改为 `(channel_id, sender_id, 内容摘要)` 元组；新增 `_forget_texts(channel_id, sender_id)`，按前两段匹配清理；`/new`/`/clear` 分支在 `flush_pending` 之后、命令 `ingest` 之前调用。
- 不改动 6 秒打包窗口、`channel_inbounds` 幂等、投递义务、会话绑定与运行期其余命令。
- 同步更新 `docs/architecture/channels.md` 中关于渠道去重的描述。

## Testing Decisions

- 沿用现有 seam：`WeixinRuntime._handle_message` + `flush_pending`，使用 `FakeStore` / `FakeRegistry` / `FakeClient`，断言提交的 turn。
- 回归用例：同一条文本先产生一个 turn，`/new` 与 `/clear` 后再发同一条文本，必须产生第二个 turn，且落在当前绑定的 session。
- 去重保留用例：15 秒窗口内两条相同文本（不同 message_id）只产生一个 turn，第二次不进入批次。
- 窗口用例：把 `CONTENT_DEDUP_SECONDS` 置 0 后，相同文本会产生新的 turn（证明窗口是唯一判据）。
- 日志用例：命中去重时写 warning 且包含 message_id（caplog）。
- 不写渠道重启、iLink 服务端行为的测试。

## Out of Scope

- 修改 6 秒打包窗口或消息编号策略。
- 为 `/help`、`/status`、`/stop` 清理去重记录。
- 补发或迁移生产上已被吞掉的那条消息。
- 改变文本去重键的语义（仍是 渠道 + 联系人 + 内容摘要，仅改为元组存储）。

## Further Notes

- 这条修复随下一次 pull + restart 生效；被吞的消息不会自动补发，重发即可。
- 生产诊断用过的只读命令与临时复现用例不进入本次提交。
