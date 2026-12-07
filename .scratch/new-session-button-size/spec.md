# 侧栏「新对话」按钮尺寸与保留期提示

- Status: ready-for-agent
- 日期：2026-12-07
- 关联：`.scratch/session-archive/spec.md`（保留期默认改为 0）、ADR-0001（transcript 由 Claude Code 清理）

## Problem Statement

手机端侧栏的「新对话」按钮虽然受 44px 最小高度兜底，但字号仍是 13px，放在约 70px 高的会话卡上方显得又薄又小；桌面端按钮只有 36px 高。用户在手机侧栏不容易把它一眼认作主操作。

另外，设置页的保留期说明只写了「0 表示不清理」，没有说明设置正数后归档会话也会按期清理。Claude Code 的清理按文件年龄执行、不看归档 tag，归档会话不会豁免。

## Solution

- pearl 主题的「新对话」按钮：桌面 44px 高、14px 字号；手机（≤860px）48px 高、15px 字号；加号图标同步放大（桌面 16px、手机 18px）；保持胶囊形状与渐变色。
- 设置页保留期说明增加一句：设置正数后归档会话也按同一保留期清理，到期不可恢复。
- 核实生产 `settings.json` 的 `session_retention_days`；如果仍是升级前的 30，改回 0。

## Implementation Decisions

- 只改 pearl 主题规则：全站唯一主题，`App.tsx` 固定渲染 `app-shell pearl`。
- 手机尺寸用 `@media (max-width: 860px)` 覆盖，放在 pearl 按钮规则之后，避免被同权重规则按源码顺序覆盖。
- 沿用现有 `prod.sh` 模式新增 `retention [days]` 动词：不带参数读取 `/api/settings`，带天数时 PUT 写入；token 只在生产机本地读取，不打印。
- 不改 API、不改 schema、不改平台默认值（默认已经是 0）。

## Testing Decisions

- 前端 vitest 与 `npm run build` 跑通。
- 浏览器预览：375px 下确认按钮 48px 高、15px 字，与会话卡层级正常；桌面宽度下确认 44px/14px，侧栏排版无回归。
- `bash -n deploy/prod.sh` 检查脚本语法；在生产执行 `retention` 读取当前值，必要时写入 0 并再次读取确认。

## Out of Scope

- 侧栏其他按钮或会话行的尺寸调整。
- 保留期默认值、设置范围或清理机制的改动。
- 让归档状态豁免保留期清理（Claude Code 不支持）。

## Further Notes

- Claude Code 的 `cleanupPeriodDays` 同时控制 transcript 与 debug、paste-cache、uploads、file-history 等缓存目录；保持 0（写成 36500）意味着这些也不清理，单人使用短期可接受，长期需要关注磁盘。
