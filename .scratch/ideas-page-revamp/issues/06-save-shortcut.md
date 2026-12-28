# 想法输入框的保存快捷键

Type: grilling
Status: resolved

## Question

想法页输入框换成 Markdown 源码编辑器后，原规格的「回车即保存」与新编辑器冲突：Enter 必须是换行，否则写不了多行 Markdown。需要定保存的触发方式（新建输入框与编辑想法草稿的输入框同样适用）：

- a) **Enter 换行 + 「保存」按钮 + ⌘/Ctrl+Enter 快捷保存**（原型 `prototype.html` 按此实现）；
- b) Enter 仍保存、Shift+Enter 换行（牺牲 Markdown 编辑的直觉）；
- c) 只有「保存」按钮，不加键盘快捷键。

另外确认：编辑想法草稿的「保存修改」是否同键盘行为。

## Answer

用户确认全部按推荐：

- **新建输入框**：Enter 换行（中文输入法组字时的 Enter 不受影响）；点「保存」按钮或按 **⌘/Ctrl+Enter** 保存。
- **编辑想法草稿**：同一套键盘行为——Enter 换行、⌘/Ctrl+Enter 保存修改、「保存修改」按钮保存；**Esc 取消**编辑（不保存，恢复原样）。
- 原规格的「回车即保存」随 Markdown 源码编辑器一并废止。
