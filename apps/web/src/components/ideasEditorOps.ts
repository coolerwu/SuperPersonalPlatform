export type MarkdownSyntaxOp =
  | "heading"
  | "bold"
  | "italic"
  | "list"
  | "todo"
  | "code"
  | "quote"
  | "link";

export type SyntaxEdit = {
  /** Range in the original document the edit replaces. */
  from: number;
  to: number;
  /** Replacement text for that range. */
  insert: string;
  /** Selection expressed in the document after the edit. */
  selection: { anchor: number; head: number };
};

function wrap(
  start: number,
  end: number,
  selected: string,
  pre: string,
  post: string,
  placeholder: string,
): SyntaxEdit {
  if (selected) {
    const insert = pre + selected + post;
    const innerStart = start + pre.length;
    return {
      from: start,
      to: end,
      insert,
      selection: { anchor: innerStart, head: innerStart + selected.length },
    };
  }
  const insert = pre + placeholder + post;
  const caret = start + pre.length + placeholder.length;
  return {
    from: start,
    to: end,
    insert,
    selection: { anchor: caret, head: caret },
  };
}

function linePrefix(doc: string, from: number, prefix: string): SyntaxEdit {
  const lineStart = doc.lastIndexOf("\n", from - 1) + 1;
  const caret = from + prefix.length;
  return {
    from: lineStart,
    to: lineStart,
    insert: prefix,
    selection: { anchor: caret, head: caret },
  };
}

/**
 * Turn a toolbar click into a document edit. Pure so the insertion rules stay
 * easy to test without a live CodeMirror view.
 */
export function applySyntaxOp(
  doc: string,
  from: number,
  to: number,
  op: MarkdownSyntaxOp,
): SyntaxEdit {
  const start = Math.max(0, Math.min(from, doc.length));
  const end = Math.max(start, Math.min(to, doc.length));
  const selected = doc.slice(start, end);
  switch (op) {
    case "heading":
      return linePrefix(doc, start, "## ");
    case "list":
      return linePrefix(doc, start, "- ");
    case "todo":
      return linePrefix(doc, start, "- [ ] ");
    case "quote":
      return linePrefix(doc, start, "> ");
    case "bold":
      return wrap(start, end, selected, "**", "**", "加粗文字");
    case "italic":
      return wrap(start, end, selected, "*", "*", "斜体文字");
    case "link":
      return wrap(start, end, selected, "[", "](https://)", "链接文字");
    case "code":
      if (!selected || selected.includes("\n")) {
        return wrap(start, end, selected, "```\n", "\n```", "代码");
      }
      return wrap(start, end, selected, "`", "`", "代码");
  }
}

/** Same joining rule the chat composer uses for voice transcription. */
export function mergeVoiceText(current: string, text: string): string {
  if (!current.trim()) return text;
  return /\s$/.test(current) ? current + text : `${current} ${text}`;
}
