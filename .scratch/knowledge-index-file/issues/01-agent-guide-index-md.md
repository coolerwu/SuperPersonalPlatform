# 01: Agent 指南切到唯一 index.md

**What to build:** Agent 第一次使用知识库时，`manual` 只引导它读根目录的 `index.md`；文件缺失时，按「知识库索引 / 约定 / 索引」骨架创建并提醒用户补充。Agent 可完全读写 `index.md`：新建笔记的位置遵循「约定」，没有约定时放根目录，默认文件名 `YYYY-MM-DD-标题.md`，正文开头写标题和日期；新建、移动、删除后按「索引」现有格式维护条目。`create` 的工具描述同样只引用 `index.md`，并说明缺失时先创建它。知识库工具的路径校验、禁区与同步规则保持不变。

**Blocked by:** None (can start immediately)

**Status:** done

- [ ] `manual` 文本只引用 `index.md`，不再出现 `README.md`
- [ ] `manual` 说明缺失时创建「知识库索引 / 约定 / 索引」骨架，并提醒用户补充
- [ ] `manual` 说明 `index.md` 可完全读写，修改时保留两节结构
- [ ] 新建位置遵循「约定」；没有约定时放根目录，默认文件名与正文格式写明
- [ ] `create` 描述只引用 `index.md`，并说明缺失时先创建
- [ ] 测试覆盖 `manual → create index.md → create 笔记 → update 索引` 的完整流程
- [ ] 现有路径校验、禁区与同步行为没有变化
