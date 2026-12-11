# 06: 文档、ADR 与文案同步

**What to build:** 行为落地后，文档与界面说法全部对齐：新增 ADR 记录「所有 Agent 的 Bash 沙箱与禁区」及其代价与残余风险；更新 ADR-0003 的已知限制；GLOSSARY 更新沙箱、Agent 档位与知识库工具的词条；README、CLAUDE、capabilities 与设置页文案同步；记录 `.env` 的最小内容与 `prod.sh` 受影响的操作。

**Blocked by:** 02 — 全 Agent 的 Bash 沙箱禁区；03 — 文件工具禁区 guard；04 — 沙箱状态的可见性；05 — 镜像重置不再保留备份

**Status:** done

- [ ] 新增 ADR，写清硬改回成本、被否方案与残余风险
- [ ] ADR-0003 不再声称知识库与凭据路径可以靠 Bash 越界
- [ ] GLOSSARY 更新沙箱（所有 Agent）、超级/受限 Agent、知识库工具词条
- [ ] README/CLAUDE/capabilities 与新行为一致
- [ ] 设置页不再出现「Agent 用文件工具直接读写知识库镜像目录」
- [ ] 文档写明 `.env` 最小内容、种子清理、Agent 跑 `prod.sh health/retention/smoke-archive` 会失败
