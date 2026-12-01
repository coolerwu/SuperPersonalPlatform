# 03: 文档同步与线上验收

**What to build:** 把本功能的文档说明与实现对齐，构建前端产物，部署生产后在随机笔记页做真实笔记的验收。

**Blocked by:** 01、02

**Status:** ready-for-agent

- [x] `docs/architecture/capabilities.md` 与 `README.md` 与实现一致：说明笔记按 Obsidian 方言渲染（图片嵌入与双链），图片走登录态文件路由。
- [x] `.venv/bin/python -m pytest apps/api/app/tests`、`.venv/bin/ruff check apps/api`、`npm test`、`npm run build` 全部通过，`apps/web/dist` 更新。
- [ ] 部署生产后，在线上 `/knowledge` 抽查带图、带双链、带 frontmatter 的笔记各一篇以上，确认显示正确，并记录抽查结果。
