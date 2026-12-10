# 08: 追加、复制与随机笔记

**What to build:** 新增 `append(path, content)`：只追加到已存在的 UTF-8 笔记，保留 BOM、换行风格与权限，不新建、不覆盖；文件非空且不以换行结尾时先补换行。新增 `copy(path, new_path)`：把单篇笔记逐字节复制到不存在的新路径，目标父目录自动创建，目标已存在则拒绝，不共享 inode。新增 `random()`：复用 `/knowledge` 页的洗牌进度与锁，抽一篇并返回路径、标题与前 20 行预览。`manual` 与工具描述同步更新。

**Blocked by:** 无（可立即开始）

**Status:** ready-for-agent

- [x] `append` 的成功、非 UTF-8 拒绝、笔记不存在时的提示都符合 spec
- [x] `copy` 逐字节复制、不覆盖、父目录自动创建；源与目标都过围栏
- [x] `random` 复用洗牌进度与锁，返回路径、标题与 20 行预览
- [x] `manual` 与工具描述同步更新
- [x] 新增测试覆盖成功与拒绝路径；全量测试与 lint 通过
