# 05: 文档同步

**What to build:** 行为落地后，操作手册与架构文档与最终实现一致：README.md（操作说明，含开关与工具行为）、CLAUDE.md（架构与约定）、`docs/architecture/capabilities.md`（技能、工具与记忆章节）、GLOSSARY.md（知识库条目从「镜像」扩展为含检索与读写工具面）。README 第一版说明文件由用户手动写入知识库，不属于本票。

**Blocked by:** 01: 知识库 server 骨架与 per-Agent 开关；02: 全文检索 search；03: 新建与片段更新 create / update；04: 受限档放行

**Status:** ready-for-agent

- [ ] README 操作说明覆盖开关、五个工具的行为与限制
- [ ] CLAUDE.md 架构段落更新
- [ ] `docs/architecture/capabilities.md` 更新
- [ ] GLOSSARY 知识库条目扩展
- [ ] 文档与实现行为一致，无过期描述
