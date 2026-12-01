import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Markdown } from "./components/Markdown";

afterEach(cleanup);

function renderNote(
  content: string,
  attachments: Record<string, string> = {},
  title = "示例",
) {
  return render(
    <Markdown
      content={content}
      highlight={false}
      obsidian={{ attachments, title }}
    />,
  );
}

describe("note markdown", () => {
  it("renders wikilinks as plain text", () => {
    const { container } = renderNote("- [[Agent Runtime]]\n- [[笔记|别名]]");
    expect(container.textContent).toContain("Agent Runtime");
    expect(container.textContent).toContain("别名");
    expect(container.textContent).not.toContain("[[");
    expect(container.textContent).not.toContain("]]");
  });

  it("hides YAML frontmatter", () => {
    const { container } = renderNote("---\ntitle: 示例\ntags: [a]\n---\n\n正文");
    expect(container.textContent).toContain("正文");
    expect(container.textContent).not.toContain("tags:");
    expect(container.textContent).not.toContain("---");
  });

  it("drops a leading H1 that repeats the card title", () => {
    const { container, queryByRole } = renderNote("# 示例\n\n正文", {}, "示例");
    expect(queryByRole("heading", { level: 1 })).toBeNull();
    expect(container.textContent).toContain("正文");
  });

  it("keeps a leading H1 that is not the card title", () => {
    const { queryByRole } = renderNote("# 别的标题\n\n正文", {}, "示例");
    expect(queryByRole("heading", { level: 1, name: "别的标题" })).not.toBeNull();
  });

  it("drops the first H1 even when an intro paragraph comes first", () => {
    const { container, queryByRole } = renderNote(
      "引言。\n\n# 示例\n\n正文",
      {},
      "示例",
    );
    expect(queryByRole("heading", { level: 1 })).toBeNull();
    expect(container.textContent).toContain("引言。");
  });

  it("does not mistake an H1 inside a code fence for the title", () => {
    const { container } = renderNote("```\n# 示例\n```\n\n正文", {}, "示例");
    expect(container.textContent).toContain("# 示例");
  });

  it("leaves obsidian syntax inside code fences untouched", () => {
    const { container } = renderNote("```\n[[X]]\n![[pic.png]]\n```");
    expect(container.textContent).toContain("[[X]]");
    expect(container.textContent).toContain("![[pic.png]]");
  });

  it("leaves obsidian syntax inside inline code untouched", () => {
    const { container } = renderNote("用 `[[X]]` 表示双链");
    expect(container.textContent).toContain("[[X]]");
  });

  it("keeps plain markdown unchanged when obsidian mode is off", () => {
    const { container } = render(<Markdown content="- [[X]]" highlight={false} />);
    expect(container.textContent).toContain("[[X]]");
  });

  it("renders a resolved image embed through the knowledge file route", () => {
    const { container } = renderNote("![[file-1.png]]", {
      "file-1.png": "99附件/主题/file-1.png",
    });
    const image = container.querySelector("img");
    const expectedSrc = ["99附件", "主题", "file-1.png"]
      .map(encodeURIComponent)
      .join("/");
    expect(image).not.toBeNull();
    expect(image!.getAttribute("src")).toBe(
      `/api/knowledge/files/${expectedSrc}`,
    );
    expect(image!.getAttribute("alt")).toBe("file-1.png");
    expect(image!.getAttribute("loading")).toBe("lazy");
    expect(image!.hasAttribute("width")).toBe(false);
  });

  it("applies embed width", () => {
    const { container } = renderNote("![[file-1.png|294]]", {
      "file-1.png": "99附件/主题/file-1.png",
    });
    const image = container.querySelector("img");
    expect(image!.getAttribute("width")).toBe("294");
    expect(image!.hasAttribute("height")).toBe(false);
  });

  it("applies embed width and height", () => {
    const { container } = renderNote("![[file-1.png|303x447]]", {
      "file-1.png": "99附件/主题/file-1.png",
    });
    const image = container.querySelector("img");
    expect(image!.getAttribute("width")).toBe("303");
    expect(image!.getAttribute("height")).toBe("447");
  });

  it("keeps an unresolved embed as literal text", () => {
    const { container } = renderNote("![[missing.png]]");
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("![[missing.png]]");
  });
});
