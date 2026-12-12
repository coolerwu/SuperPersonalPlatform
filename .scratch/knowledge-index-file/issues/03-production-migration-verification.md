# 03: 生产 README→index 迁移与同步验证

**What to build:** 生产知识库镜像根目录的 `README.md` 已重命名为 `index.md`（2026-12-12 执行，内容不变）。验证根目录只有 `index.md`、没有 `README.md`；坚果云同步完成后远端与 Obsidian 端也只剩 `index.md`；Agent 能正常读到 `index.md`。平台不自动迁移或删除用户文件。

**Blocked by:** None (迁移已执行)

**Status:** ready-for-human

- [ ] 生产知识库根目录列出 `index.md`、无 `README.md`
- [ ] `index.md` 内容与迁移前的 `README.md` 一致
- [ ] 同步完成后坚果云与 Obsidian 端无 `README.md`
- [ ] Agent 能正常读到 `index.md`
