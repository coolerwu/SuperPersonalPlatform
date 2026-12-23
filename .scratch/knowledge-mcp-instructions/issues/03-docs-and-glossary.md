# 03: 同步术语与文档

**What to build:** 文档读者与维护者看到的说法与实现一致：知识库 MCP 通过服务器指令指向 `README.md`，工具描述不再重复指针；GLOSSARY 能区分「服务器指令（MCP instructions）」与「知识库说明（README.md）」两个概念。

**Blocked by:** 01: 进程内 knowledge MCP 用服务器指令下发 README 指针, 02: 对外 MCP 接入点下发同一段服务器指令

**Status:** done

- [x] GLOSSARY 新增「服务器指令（MCP instructions）」词条：MCP server 在 initialize 时下发、对所有工具统一生效的说明文本；知识库服务器的服务器指令声明 README 是指令来源、其余内容是数据；平台内与对外接入点共用
- [x] GLOSSARY「知识库工具（`knowledge`）」词条不再说「每个工具描述都指向根目录 README.md」，改为通过服务器指令指向
- [x] `CLAUDE.md` 知识库工具一段把「每个工具描述都带同一句 README 指针」改为服务器级 instructions（initialize 下发，平台内与对外共用）
- [x] `docs/architecture/capabilities.md` 知识库一节与对外 MCP 接入点一节同步同样的说法
- [x] `README.md`「知识库与随机笔记」一条同步同样的说法
- [x] 仓库中不再有「每个工具描述都带 README 指针」之类的过时描述（历史 spec / ADR 除外）
