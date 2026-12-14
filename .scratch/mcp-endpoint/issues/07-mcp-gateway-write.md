# 07: 写与删除档、幂等与响应上限

**What to build:** 授予写档后出现 6 个写工具（create / update / append / copy / move / move_many），授予删除档后出现 2 个删除工具（remove / remove_attachment）并带 destructiveHint；读档 token 始终看不到它们。ChatGPT 重试同一写调用时 120 秒内返回原结果、不重复追加；超长文本结果截断并附说明，图片维持 5 MB 上限。

**Blocked by:** 06.

**Status:** done

- [x] 三档 token 分别看到 7 / 13 / 15 个工具；越权调用被拒
- [x] 删除档工具带 destructiveHint；写工具不带 readOnlyHint
- [x] 幂等缓存：同 token 同工具同参数在 120 秒内重复调用返回原结果（append 不重复追加），审计标 replayed
- [x] 文本结果超过 512 KiB 截断并说明；图片上限不变，整体低于 envelope
- [x] 测试覆盖工具面、幂等、截断与审计字段
