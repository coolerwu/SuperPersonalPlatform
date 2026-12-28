# Markdown 输入与渲染做到什么形态

Type: grilling
Status: resolved

## Question

确定想法页 Markdown 的录入与展示形态。

已定约束（见 01 的 Answer 与地图 Notes）：

- 保存的是 Markdown 源文原样（发送 Markdown，不做富文本转换）。
- 想法草稿按 Markdown 渲染展示。
- 输入框随打字自动增高，不出现内部滚动条。
- 新建与编辑想法草稿用同一种形态。

待定：

- **编辑器形态**：
  - a) 纯 textarea + 工具栏按钮（标题、加粗、列表、代码、引用…）+ 预览切换，不引入新依赖；
  - b) 双栏即时预览；
  - c) 引入 Markdown 编辑器库（**新依赖，动手前需用户确认**）。
- **渲染范围**：复用聊天现有 `Markdown` 组件（react-markdown）渲染想法草稿，覆盖哪些语法（标题、列表、代码块、表格、引用、链接等）与样式；只渲染用户自己写的 Markdown，不需要的处理（如 HTML 透传）明确拒绝。

## Answer

用户选择 c 并确认了以下全部决定：

- **编辑模式：源码模式 + 语法着色**。编辑时看到 Markdown 原文（标题、粗体、代码块等着色区分），保存的源文一字符不改；不用 WYSIWYG（序列化会改写原文，违反「保存 Markdown 源文原样」与想法草稿「原样记录」）。
- **编辑器库：CodeMirror 6（MIT，新依赖，已确认）**：`@codemirror/state`、`@codemirror/view`、`@codemirror/lang-markdown`、`@codemirror/commands`、`@codemirror/language`。主题与外观由平台自定。
- **工具栏**：自绘一排按钮（标题、加粗、斜体、列表、待办、代码、引用、链接），点击调用编辑器命令在光标处插入/包裹 Markdown 语法；常用快捷键由 CodeMirror 命令提供。
- **预览**：编辑器外保留「预览」开关，切到聊天同款 Markdown 渲染看效果。
- **自动增高**：输入框随内容自动增高、不出内部滚动条；增高到约半屏高度后封顶，再长才在框内滚动。
- **渲染范围**：沿用聊天 `Markdown` 组件默认——GFM（表格、任务列表、删除线）、代码块高亮 + 复制按钮、`$$` 公式、单回车即换行、链接新标签打开；不启用 Obsidian 语法、不重写工作区相对图片路径。
- **原始 HTML 不渲染**：保持 react-markdown 安全默认，原样当文字显示，不做任何放宽。
- 编辑想法草稿复用同一套编辑器、工具栏与预览。

