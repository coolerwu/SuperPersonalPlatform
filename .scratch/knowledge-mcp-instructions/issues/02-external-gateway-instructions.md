# 02: 对外 MCP 接入点下发同一段服务器指令

**What to build:** ChatGPT 等外部 MCP 客户端连接对外接入点时，initialize 结果带上与进程内 `knowledge` server 完全相同的服务器指令（README 指针与数据边界）；对外工具描述同样不再附指针。两侧只有一份指令文本，不会漂移。

**Blocked by:** 01: 进程内 knowledge MCP 用服务器指令下发 README 指针

**Status:** done

- [x] 对外网关构建的 MCP server 在 initialize 结果里返回与进程内相同的 `instructions` 常量
- [x] 指令文本远短于 512 字符，README 指针与数据边界两句都在开头
- [x] SDK 客户端端到端测试断言 initialize 结果的 `instructions` 等于共享常量
- [x] 网关读侧测试确认对外工具描述不再带 README 指针，仍按授权 scope 只列对应工具
- [x] 不改变 scope 过滤、审计、限流与幂等缓存行为，既有对外接入点测试全部通过
