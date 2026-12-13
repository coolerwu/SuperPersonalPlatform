# 01: 生产知识库根目录 index.md 改名为 README.md

**What to build:** 新版本（15 个知识库工具、无 `manual`）部署后，把生产知识库镜像根目录的 `index.md` 原样改名为 `README.md`，内容不变；同步把改名当作一次本地删除加一次新建传播到坚果云与 Obsidian。平台不自动迁移或删除用户文件。

**Blocked by:** None（先部署新代码，再执行改名，避免旧版 `manual` 引导 Agent 重新创建 `index.md`）

**Status:** ready-for-human

- [ ] 生产镜像根目录列出 `README.md`、无 `index.md`
- [ ] `README.md` 内容与改名前的 `index.md` 一致
- [ ] 同步完成后坚果云与 Obsidian 端只剩 `README.md`
- [ ] Agent 第一次知识库操作会先读根目录 `README.md`
