/** Obsidian note syntax support for the random-note page. */

export type ObsidianNoteOptions = {
  /** Embed target (the text inside `![[...]]` before `|`) to knowledge-relative path. */
  attachments: Record<string, string>;
  /** Card title, used to drop a duplicated leading H1. */
  title?: string;
};

type MdNode = {
  type: string;
  value?: string;
  url?: string;
  alt?: string;
  title?: string | null;
  children?: MdNode[];
  data?: { hProperties?: Record<string, string> };
};

const OBSIDIAN_TOKEN = /(!?)\[\[([^\[\]\n]+)\]\]/g;
const IMAGE_SIZE = /^(\d+)(?:x(\d+))?$/;

/** `/api/knowledge/files/<knowledge-relative path>` with encoded segments. */
export function knowledgeFileUrl(relativePath: string): string {
  const encoded = relativePath
    .split("/")
    .filter(Boolean)
    .map(encodeURIComponent)
    .join("/");
  return `/api/knowledge/files/${encoded}`;
}

/** Remove a YAML frontmatter block that starts the document (mirrors the server title logic). */
export function stripNoteFrontmatter(content: string): string {
  const lines = content.split(/\r?\n/);
  if (lines[0] !== "---") return content;
  for (let index = 1; index < lines.length; index += 1) {
    if (lines[index].trim() === "---") {
      return lines.slice(index + 1).join("\n");
    }
  }
  return content;
}

/**
 * Drop the first H1 outside code fences when the card header already shows that
 * title; the server derives the title from that same H1.
 */
export function dropDuplicateTitle(content: string, title?: string): string {
  const wanted = (title ?? "").trim();
  if (!wanted) return content;
  const lines = content.split(/\r?\n/);
  let fence: string | null = null;
  for (let index = 0; index < lines.length; index += 1) {
    const stripped = lines[index].trim();
    if (stripped.startsWith("```")) {
      if (fence === null) fence = "```";
      else if (fence === "```") fence = null;
      continue;
    }
    if (stripped.startsWith("~~~")) {
      if (fence === null) fence = "~~~";
      else if (fence === "~~~") fence = null;
      continue;
    }
    if (fence !== null) continue;
    const match = /^#\s+(.+?)\s*#*\s*$/.exec(stripped);
    if (!match) continue;
    if (match[1].trim() !== wanted) return content;
    lines.splice(index, 1);
    return lines.join("\n");
  }
  return content;
}

function wikilinkText(inner: string): string {
  const pipe = inner.indexOf("|");
  return (pipe >= 0 ? inner.slice(pipe + 1) : inner).trim();
}

function imageNode(target: string, resolved: string, size: string): MdNode {
  const node: MdNode = {
    type: "image",
    url: knowledgeFileUrl(resolved),
    alt: target.split("/").pop() ?? target,
    title: null,
  };
  const match = IMAGE_SIZE.exec(size);
  if (match) {
    const props: Record<string, string> = {};
    if (match[1]) props.width = match[1];
    if (match[2]) props.height = match[2];
    node.data = { hProperties: props };
  }
  return node;
}

/** Replace `[[target|alias]]` and `![[image|size]]` spans. */
function transformText(
  value: string,
  options: ObsidianNoteOptions,
): MdNode[] | null {
  const parts: MdNode[] = [];
  const pattern = new RegExp(OBSIDIAN_TOKEN.source, "g");
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(value)) !== null) {
    if (match.index > last) {
      parts.push({ type: "text", value: value.slice(last, match.index) });
    }
    last = match.index + match[0].length;
    if (match[1] !== "!") {
      parts.push({ type: "text", value: wikilinkText(match[2]) });
      continue;
    }
    const [rawTarget, rawSize = ""] = match[2].split("|");
    const target = rawTarget.trim();
    const resolved = options.attachments[target];
    parts.push(
      resolved
        ? imageNode(target, resolved, rawSize.trim())
        : { type: "text", value: match[0] },
    );
  }
  if (!parts.length) return null;
  if (last < value.length) parts.push({ type: "text", value: value.slice(last) });
  return parts;
}

/** Code and inline-code nodes carry `value` without children, so they are untouched. */
function walk(node: MdNode, options: ObsidianNoteOptions): void {
  if (!Array.isArray(node.children)) return;
  const next: MdNode[] = [];
  for (const child of node.children) {
    if (child.type === "text" && typeof child.value === "string") {
      const replaced = transformText(child.value, options);
      if (replaced) {
        next.push(...replaced);
        continue;
      }
    } else {
      walk(child, options);
    }
    next.push(child);
  }
  node.children = next;
}

/** remark plugin: render Obsidian note syntax inside the random-note page. */
export function remarkObsidian(options: ObsidianNoteOptions) {
  return (tree: MdNode): void => {
    walk(tree, options);
  };
}
