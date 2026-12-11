# 04: 沙箱状态的可见性

**What to build:** 平台主人能从设置页/状态接口/启动日志看出：沙箱是否启用、CLI 版本是否满足、bwrap/socat 等依赖是否齐全，以及最近一次不可用的原因。README 记录最低 CLI 版本与部署前提，让「Bash 失败」是可诊断的，而不是谜题。

**Blocked by:** 02 — 全 Agent 的 Bash 沙箱禁区

**Status:** done

- [ ] 状态接口或设置页能读到沙箱启用状态、CLI 版本检查结果与依赖检查结果
- [ ] 启动日志在不可用时给出明确、可操作的原因
- [ ] README 写明最低 CLI 版本、Linux 依赖与 AppArmor 前提
- [ ] 一切正常时不产生噪音
