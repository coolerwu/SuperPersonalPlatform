# 渠道与定时

`CLAUDE.md` 的细节部分：微信渠道的入站、打包、投递与命令，以及定时任务的调度与推送。

## 渠道

- 渠道配置与 `channel_conversations`（key `"{channel_id}:{external_id}"`，含 `context_token`）在 `settings.json`；`channel_inbounds` 幂等去重；`channel_deliveries` 在入队时创建 `queued`、turn 开始时提升为 `pending`，结束回填并发送，重启补发；同一联系人静默 6 秒打包（无总时长上限）；文本/图片/文件、引用找回与渠道命令都保留；运行期截图实时推送的 `channel_images` 接线未做（浏览器工具已接入，当前无调用方）。
- 渠道来源的 turn 以原文投递（`client_composed`）：入站文本不触发 `@路径` 展开与斜杠命令分发；网页来源 turn 保持原有引用/命令能力。原文投递的 turn 跳过 turn-start attachment，规则与技能清单在首个工具调用后补注入。
- 渠道消息在入队前创建 `queued` 投递行，turn 开始时提升为 `pending`；排队中重启由启动兜底答复，`/stop` 丢弃排队 turn 的投递行。
- 同一联系人的相同文本在 15 秒内只处理一次，用于压掉 iLink 在打包窗口内的重复回放（同 message_id 另由 `channel_inbounds` 幂等兜底），命中时写 warning 并带 message_id；`/new`、`/clear` 会清掉该联系人的窗口记录，新会话里重复上一句是合法消息。

## 定时

- `cron_jobs.session_id` 是 SDK 会话 UUID；每次触发在专属会话入队一个 turn；会话忙时跳过并更新 `cron_jobs.last_skipped_at`；启动补跑最多一次；推送目标是当前 Agent 的 active 微信渠道下已有 1:1 联系人，复用渠道投递。
