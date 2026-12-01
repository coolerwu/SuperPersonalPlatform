# 知识笔记渲染：实现与测试决策

本文件记录本次方案讨论中已经定下的实现与测试决策，是 [spec.md](./spec.md) 的配套说明。规格本身仍以 spec.md 为准；若两者冲突，以 spec.md 的意图与边界为准并回头修正本文件。

## 背景事实

- 渲染链路：随机笔记页拿到后端返回的原始笔记文本，交给共享的 `Markdown` 组件（react-markdown + remark-gfm/math/breaks + rehype-katex）渲染；知识页调用时没有传 `agentId`/`basePath`。
- 生产知识库：210 篇笔记；图片引用全部是 `![[文件名.png]]`（含 `|294`、`|303x447` 尺寸），文件位于 `99附件/<笔记标题>/`，文件名全库唯一；130 篇带 frontmatter，308 处双链，51 篇 CRLF。
- 后端没有知识库文件路由；不存在的非 `/api` 路径会被 SPA fallback 返回 `index.html`，`<img>` 收到 HTML 必然失败。
- 知识库同步是全文件镜像（50MB 内），图片确实在服务器磁盘上。

## 实现决策

### 后端

1. **新增图片路由** `GET /api/knowledge/files/{path:path}`，挂在知识库路由现有鉴权之下。
   - 路径解析：NFC 规范化，拒绝空段、`..`、绝对路径与盘符；解析后的真实路径必须位于知识库目录内；最终路径不得是符号链接；只接受普通文件。
   - 扩展名白名单：`png`、`jpg`、`jpeg`、`gif`、`webp`、`avif`；不匹配一律 404。SVG 不内联（沿用工作区文件路由的 `_UNSAFE_INLINE` 思路）。
   - 响应：按扩展名给出 media type，`Cache-Control: private, no-cache`、`X-Content-Type-Options: nosniff`（与工作区文件路由一致）。
2. **附件解析服务**：扫描知识库目录（跳过隐藏目录/文件，排除规则与同步一致），按小写 basename 建索引；与笔记索引同样的 60 秒 TTL 缓存，并提供测试用的重置钩子。
   - 解析顺序：引用里带 `/` → 直接按知识库相对路径解析；basename 全库唯一 → 命中；多个同名 → 先试 `99附件/<笔记标题>/`，再试笔记所在目录；仍不唯一 → 未解析。
3. **随机笔记响应新增 `attachments`**：`{引用 token: 知识库相对路径}`。token 是 `![[` 与 `|`（或 `]]`）之间的原文；只包含解析成功的目标；未解析的键不出现。`content` 本身保持原文不变。
4. 附件扫描正则覆盖正文中所有 `![[…]]`；代码块内的引用即使进入附件表也无害——前端插件不会转换代码块。

### 前端

1. `Markdown` 组件新增可选属性 `obsidian?: { attachments: Record<string, string>; title?: string }`。传入时启用「笔记模式」：frontmatter 剥离、Obsidian 插件、知识库图片 URL；不传则完全走现有逻辑，聊天与产物不受影响。
2. 纯函数 `stripNoteFrontmatter(content)`：仅当文档首行正好是 `---` 且能找到闭合 `---` 时移除该块，与后端提取标题时的同名逻辑保持一致。
3. 纯函数 `dropDuplicateTitle(content, title)`：与后端标题提取同款扫描——跳过围栏代码块，找到正文第一个 H1；若它与卡片标题相同则移除该行。
4. remark 插件 `remarkObsidian`：只处理文本节点（代码块与行内代码天然跳过）。
   - `![[token|size]]`，size 形如 `\d+` 或 `\d+x\d+`：token 命中附件表 → 生成图片节点，URL 指向知识库文件路由，alt 为文件名，宽度/高度经 `data.hProperties` 传给渲染器；未命中 → 保持原文。
   - `[[目标]]` → 文本「目标」；`[[目标|别名]]` → 文本「别名」。
5. `knowledgeFileUrl(relPath)`：拼 `/api/knowledge/files/` + 按段 `encodeURIComponent` 的相对路径。
6. 图片组件：透传 `width`/`height`（存在时），保留 `loading="lazy"`；现有 `.markdown img { max-width: 100% }` 继续约束大图。
7. 随机笔记页传入 `obsidian={{ attachments: note.attachments, title: note.title }}`；`RandomNote` 类型增加必填的 `attachments` 字段（后端总是返回，可能是空对象）。
8. 笔记模式仍保持 `highlight={false}`（与现状一致，不在本次调整）。
9. 图片 401/404 时依赖浏览器破图与 alt 文本呈现，不加额外错误 UI。

### 文档与术语

- GLOSSARY 新增「Obsidian 方言」词条。
- 实现完成后同步 `docs/architecture/capabilities.md` 的知识库章节（说明笔记按 Obsidian 方言渲染、图片走鉴权文件路由）、`README.md` 的相关说明。
- 不新增 ADR：该决策可逆，且与既有的「平台只做 web UX、渲染归前端」原则一致。

## 测试决策

**好测试的标准**：只断言外部行为——HTTP 状态与响应体、页面渲染出的 DOM；不断言内部函数调用、模块结构或实现细节。

**接缝**：共两个，都复用既有接缝。

1. **后端 HTTP API**（最高接缝，先例：知识库笔记 API 测试、附件下载测试）。用临时知识库目录写入 md 与图片字节，断言：
   - 随机笔记响应包含按 token 映射的附件表；
   - 图片路由登录后 200、media type 正确、字节一致；
   - 未登录 401；
   - `..`/绝对路径/符号链接/不存在/非图片扩展名 → 404。
2. **前端 `Markdown` 组件渲染**（先例：`streamingRow.test.tsx` 的 testing-library 渲染）。以 props 给定笔记内容与附件表，断言 DOM：
   - `![[…|303x447]]` 渲染出指向 `/api/knowledge/files/…` 的图片，宽高正确；
   - 未解析引用保持 `![[…]]` 文本；
   - `[[X]]`/`[[X|Y]]` 只显示文字；
   - frontmatter 不出现；H1 去重；
   - 代码块与行内代码内的方言不被改写。
   不 mock 插件内部，只走组件对外接口。

**额外验证**：`npm test`、`npm run build`、pytest、ruff；部署后线上抽查。

## 暂缓与已知取舍

- callout、高亮、注释、标签、脚注、Mermaid、裸 HTML、单美元数学：暂不处理，维持原文文本。
- 只写宽度（`|294`）的嵌入没有高度信息，只能预留横向空间；宽x高（`|303x447`）才完整预留。
- SVG 与其他文件类型：不经图片路由提供；如未来需要，再单独评估安全策略。
- 双链没有跳转目标；未来若做笔记详情页，再补链接语义。
