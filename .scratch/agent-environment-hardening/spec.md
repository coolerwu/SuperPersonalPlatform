# 环境加固（retro 产物）

## 意图

2026-11-30 的复盘发现三处环境缺口：

1. 前端行为没有自动化防线：CI 的 web job 只跑 `tsc` + `vite build`，`apps/web` 没有测试。这次「执行过程按轮次分组」改动的核心是纯前端逻辑（分轮、占位规则、流式节流），回归只能靠手看。
2. 全局 `~/.claude/CLAUDE.md` 的「自我 Code review 3 次」没有定义每一轮查什么，每次运行都在现编角度。
3. `docs/architecture/chat.md` 写了 SSE 事件语义，但没写实现在哪几个文件，找起来要 grep。

## 场景

1. 改 `processRounds` 或占位规则，跑 `npm test` 就能知道分轮行为是否还正确，不必登录、不必真实 turn。
2. 改 `StreamingRow` 渲染，冒烟测试能捕获「轮次标题」「第 N 轮」占位、子 Agent 嵌套位置这类结构回归。
3. CI 在 PR 与 main push 时同样跑前端测试。
4. 读全局规则时，三轮 review 各有具名判据：逐行 diff、行为与边界、规格与文档一致性。
5. 找 SSE 实现时，`chat.md` 一行指到文件。

## 边界

- 只加 vitest（jsdom + Testing Library）做单元与冒烟测试；不引入 eslint、不写 Playwright 组件测试、不搭真浏览器用例。
- 不改聊天运行时行为；测试只覆盖现有逻辑。
- 全局规则只改写措辞，不增加新的强制流程。
- commit 工作流的变化（新增 `npm test` 检查）同步到 `project-commit` 技能与 `CLAUDE.md`。

## 成功标准

- `apps/web` 有 `npm test`，覆盖：分轮与占位规则（含无思考轮次、纯文本轮次）、`StreamingRow` 渲染冒烟（轮次计数、第 N 轮占位、子 Agent 嵌套）。
- CI web job 运行 `npm test`；`CLAUDE.md` 开发命令与 `project-commit` 技能列出该检查。
- `pytest`、`ruff`、`npm run build` 仍通过。
- 全局 `CLAUDE.md` 三轮 review 规则可核对；`chat.md` 有代码入口指针。
