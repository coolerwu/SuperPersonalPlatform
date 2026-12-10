# 09: 结构化检索与同步状态

**What to build:** 新增 `find(tags?, aliases?, path?)`：只解析 YAML frontmatter 的 tags / aliases（字符串按逗号拆分或列表），不区分大小写、精确匹配，多值与字段之间都是 AND；两个过滤条件都为空时报错；无 frontmatter 或 YAML 非法的笔记跳过；返回相对路径、标题与命中字段，上限 50。新增 `status()`：只读返回同步启用、同步中、阻塞（含重试时间）、上次同步时间、上次错误与上一轮计数；把同步运行时注入知识库 server，运行时缺失时返回「同步状态不可用」。`manual` 与工具描述同步更新。

**Blocked by:** 无（可立即开始）

**Status:** ready-for-agent

- [x] `find` 的 tags / aliases 过滤、AND 语义、逗号拆分、大小写不敏感与空过滤报错正确
- [x] 非法 YAML 与无 frontmatter 的笔记跳过且不报错；命中上限 50
- [x] `status` 在有运行时与无运行时两种情况下返回正确；运行时注入不影响既有 runner 构造
- [x] `manual` 与工具描述同步更新
- [x] 新增测试覆盖成功与拒绝路径；全量测试与 lint 通过
