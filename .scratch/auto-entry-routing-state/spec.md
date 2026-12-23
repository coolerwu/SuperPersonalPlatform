# 自动入口判断中的输入框状态

**Status:** ready-for-agent

修订 `.scratch/auto-session-routing/spec.md` 里「等待期间输入框旁显示『正在判断去向…』和一个『取消』」的呈现方式：判断去向期间不再在输入框下方挂一行转圈/呼吸点的状态条，而是让输入框自身进入「判断中」状态。

## Problem Statement

自动入口提交后，平台在路由完成前把消息按在输入框里。现在的做法是在输入框下方另起一行：一个呼吸圆点 +「正在判断去向…」+ 一个独立的「取消」小按钮（`.auto-entry-route-status`）。这行东西悬在输入框外面，像聊天页底部的加载提示，和输入框本身割裂；用户看到「下方转圈圈」的第一反应是页面卡住了或消息已经发出去了，而不是「你的消息还握在输入框里，正在判断去向」。

## Solution

- 判断期间输入框下方不再渲染任何等待行（去掉呼吸圆点和那行「取消」小按钮）。
- 输入框卡片自己进入「判断中」状态，沿用同一张卡片已有的录音态/转写态语言：
  - 左侧的「+ / 语音」工具位临时让位给一行内联状态「✦ 正在判断去向…」（`role="status"`），卡片高度不变、不产生框外位移。
  - 草稿原样留在文本框里，文字变浅并锁定为只读：消息还在盒子里，只是暂时不能改；期间不能追加附件、开始录音、或再次提交。
  - 右侧发送键原地变成与「停止生成」相同的深色方形停止键，点击即取消这次判断（工具提示写明「取消判断 · 消息留在输入框」）。不再有第二个「取消」文字按钮。
  - 「进行中」的动效只落在输入框卡片的渐变描边上（呼吸式明暗，`prefers-reduced-motion` 下静止），不出现转圈或跳动圆点。
- 取消后的结果与之前一致：判断作废、不投递、草稿与附件都留在输入框，出现同样的「已取消」提示；工具位、文字颜色和发送键恢复。
- 路由失败的错误块（带「重试路由」与「指定去向」两个出口）以及指定去向列表仍在输入框下方，保持不变；它们不是等待态。
- 语义不变：仍不设超时，一直等到给出决定或调用出错；取消不会替用户选去向。

## User Stories

1. 作为平台使用者，我在自动入口发送后不想看到输入框下方多出一行转圈或呼吸点的状态条。
2. 作为平台使用者，我发送后一眼能看出「消息还在这张输入框里、暂时不能编辑、正在判断去向」，并且发送键变成了可点的停止键。
3. 作为平台使用者，我点那个方形停止键就取消这次判断，消息和附件原样留在输入框里，可以改完再发。
4. 作为偏好减少动态效果的人，判断中的卡片不播放呼吸动效也能看懂状态。

## Implementation Decisions

- 输入框卡片新增 `routing` 态（与既有 `recording` / `transcribing` 态并列），由自动入口的「路由进行中」驱动：`ChatPanel` 增加 `routing` 与 `onCancelRouting` 两个可选属性；普通会话的排队/发送中不受影响，仍走原有 `pendingSend` 语义。
- 判断态下：工具区整块替换为状态行（`composer-routing-status`，`grid-area: tools`）；文本框 `readOnly` 并通过样式弱化；操作区只渲染一个 `.composer-send-button.stop` 按钮（`aria-label="取消判断"`、`title="取消判断 · 消息留在输入框"`），点击调用 `onCancelRouting`。
- 自动入口的 `composerExtras` 只保留路由错误块与指定去向列表，不再包含等待状态。
- 样式：删除旧的 `.auto-entry-route-status` / `.auto-entry-route-dot` / `auto-entry-pulse` / `.auto-entry-cancel-route`；新增 `.composer-card.routing`（边框强调）、`.composer-card.routing textarea`（弱化文字、默认光标）、`.composer-routing-status`（内联状态行），以及珍珠主题下渐变描边的呼吸动效。
- 不新增依赖、不改后端与路由语义；`docs/architecture/chat.md`、`README.md` 同步等待态的表述。

## Testing Decisions

- 组件测试（`ChatPanel`）：`routing` 为真时，状态文字「正在判断去向…」位于 `.composer-card` 内部，工具按钮（添加附件、语音输入）不渲染，文本框只读，发送键被「取消判断」按钮替换且点击会调用 `onCancelRouting`。
- 流程测试（`App`）：自动入口提交后出现「正在判断去向…」，且它不在 `.composer-card` 之外；点「取消判断」后状态消失、草稿仍在输入框、发送键恢复；错误块与指定去向行为不变。

## Out of Scope

- 路由失败错误块与「指定去向」的呈现。
- 普通会话的排队、发送中与停止生成交互。
- 路由 Agent 后端行为、超时策略与取消语义。

## Further Notes

- 历史演示 `.scratch/auto-session-routing/demo.html` 里的等待行不随本次改动更新。
- 静态对照页 `.scratch/auto-entry-routing-state/preview.html`（上：判断中；下：判断前）复用 `apps/web/src/styles.css`，可在仓库根起静态服务查看。
- 入口与术语见 `GLOSSARY.md` 的「自动入口」「路由」词条。
