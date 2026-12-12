# 知识库唯一 index.md：约定与索引合一

**Status:** ready-for-agent

## Problem Statement

知识库根目录的约定分散在两个候选文件里：`manual` 让 Agent「先读 README.md 或 index.md」，但两者谁都不是唯一来源。

- 迁移前生产镜像里实际只有 `README.md`，没有 `index.md`；`manual` 中「新建后按 index.md 补一条索引记录」的步骤从未真正发生。
- 用户要在两个文件之间维护同一套分类与命名约定，Agent 也可能只读其中一个、把另一个当普通笔记。
- 结果是一份没有生效的索引规则和一份重复的约定来源。

## Solution

知识库根目录只保留一个 `index.md`，同时承载分类/命名约定与索引：

- `manual` 指引 Agent 先读根目录的 `index.md`；文件缺失时，Agent 用 `create` 创建一个包含「约定」「索引」两节的骨架，并提醒用户补充。
- Agent 可以**完全读写** `index.md`：新建、移动、删除笔记后维护「索引」小节；「约定」小节同样是可写的。
- 新建笔记的位置遵循「约定」；没有约定时默认放根目录，文件名 `YYYY-MM-DD-标题.md`，正文开头写标题和日期。
- `README.md` 不再是特殊文件，只是普通笔记。
- 生产镜像现有的 `README.md` 原样重命名为 `index.md`，内容不变。

## User Stories

1. 作为知识库主人，我希望根目录只有一个约定文件，这样不用维护两份可能漂移的规则。
2. 作为知识库主人，我希望这份文件同时包含分类、命名约定和索引，这样 Agent 读一次就能开始工作。
3. 作为知识库主人，我希望 Agent 只读 `index.md`，不再寻找 `README.md`。
4. 作为知识库主人，我希望 `index.md` 不存在时，Agent 按固定骨架创建它，这样新库也保持一致。
5. 作为知识库主人，我希望骨架只有「约定」「索引」两节，并且 Agent 创建后提醒我补充内容。
6. 作为知识库主人，我希望 Agent 能完整读写 `index.md`，这样索引可以随笔记的增删移动持续维护。
7. 作为知识库主人，我希望 Agent 修改 `index.md` 时保留两节结构，这样后续 Agent 仍能可靠解析。
8. 作为 Agent，我希望知道新建笔记的位置遵循「约定」小节；没有约定时放根目录。
9. 作为 Agent，我希望默认文件名是 `YYYY-MM-DD-标题.md`，正文开头写标题和日期。
10. 作为 Agent，我希望能用 `update` 在「索引」小节按现有格式补记录，而不是整篇重写 `index.md`。
11. 作为知识库主人，我希望生产上现有的 `README.md` 内容原样迁移为 `index.md`，不丢任何约定。
12. 作为知识库主人，我希望平台不自动删除或改写我的文件，迁移由我确认后执行一次。
13. 作为知识库主人，我希望迁移后坚果云与 Obsidian 里最终只剩 `index.md`。
14. 作为知识库主人，我希望 `README.md` 如果再次出现，只是一篇普通笔记，不会重新成为约定文件。
15. 作为知识库主人，我希望文档与术语统一使用「知识库索引（index.md）」，不再出现「用户索引」。
16. 作为 Agent，我希望 `create` 的工具描述也指向 `index.md`，这样即使我先看工具说明也不会读错文件。
17. 作为知识库主人，我希望这些变化只影响知识库 `manual` 与文档，不改变知识库工具的路径校验与禁区规则。

## Implementation Decisions

- 只修改 `knowledge` MCP 的 `manual` 文本与 `create` 工具描述；工具实现不对 `index.md` 做特判，不强制小节级写入限制，也不自动生成或自动迁移文件。
- `manual` 的首次使用顺序调整为：
  - 先 `list` 根目录，再读 `index.md`；缺失时用 `create` 创建骨架（标题「知识库索引」，两个二级小节「约定」「索引」），并提醒用户补充。
  - 新建位置遵循「约定」；没有约定时放根目录，文件名 `YYYY-MM-DD-标题.md`，正文开头写标题和日期。
  - 新建后按「索引」现有格式补一条记录（用 `update` 修改 `index.md`）。
  - 移动后更新旧路径，删除后清理对应索引项。
- `manual` 的「硬契约」新增一条：`index.md` 是知识库根目录唯一的约定与索引文件，可以完全读写；修改时保留「约定」「索引」两节结构。
- `create` 的工具描述只引用 `index.md`，并说明文件缺失时先创建它。
- 文档同步：README 操作手册、CLAUDE 架构说明、`docs/architecture/capabilities.md` 与 GLOSSARY；GLOSSARY 的「用户索引」改为「知识库索引（index.md）」，并更新「知识库使用手册」词条，删除 README.md 的说法。
- 生产迁移：操作者把生产知识库镜像根目录的 `README.md` 重命名为 `index.md`，内容不变；平台不自动迁移、不删除用户文件。同步会把 `index.md` 当作新笔记上传；`README.md` 的删除按本地删除的两轮确认传播，期间远端可能两个文件短暂并存。该迁移已于 2026-12-12 执行。
- 不新增 API、数据库 schema 或依赖；不改变知识库镜像的禁区、路径校验与同步规则。

## Testing Decisions

- 唯一 seam 是已有的 `knowledge` MCP 工具 handler 接口（`manual` / `create` / `update`），不新增 seam。测试只断言外部可观察的工具输出，不断言内部实现。
- `manual` 返回的文本包含：只引用 `index.md`、缺失时创建骨架、唯一约定与索引文件、默认落根目录；不出现 `README.md`。
- `create` 的工具描述包含 `index.md`，不出现 `README`。
- 一条完整流程通过 handler 验证：`manual` → `create` 出 `index.md` 骨架 → `create` 一篇笔记 → `update` 在「索引」小节补记录。
- 沿用 `test_knowledge_mcp.py` 现有的直接调用工具 handler 的写法。
- 生产迁移属于部署验证，不写单元测试：确认根目录只有 `index.md`、没有 `README.md`，同步完成后 Agent 能读到它。
- 文档一致性不写单元测试。

## Out of Scope

- 平台自动迁移、自动删除或自动生成用户的 `index.md`。
- 强制 Agent 只能修改索引小节（用户选择完全读写）。
- 从笔记内容自动生成索引条目。
- `README.md` 的兼容或回退逻辑。
- 为 `index.md` 增加专用网页编辑界面。
- 新增权限、沙箱或同步规则。

## Further Notes

- 2026-12-12 已在生产镜像完成 `README.md → index.md` 重命名，内容未改。
- 在新 `manual` 部署之前，生产 Agent 看到的仍是旧文案；旧文案同时接受 `index.md`，因此迁移后不会断。
- 若同步产生 `*.conflict-local-*` 副本，按现有约定提醒用户手动合并后删除。
