import { describe, expect, it } from "vitest";

import { applySyntaxOp, mergeVoiceText } from "./ideasEditorOps";

describe("applySyntaxOp", () => {
  it("wraps the selection in bold and keeps it selected", () => {
    expect(applySyntaxOp("先定地板", 0, 4, "bold")).toEqual({
      from: 0,
      to: 4,
      insert: "**先定地板**",
      selection: { anchor: 2, head: 6 },
    });
  });

  it("inserts placeholder text when nothing is selected", () => {
    const italic = applySyntaxOp("abc", 3, 3, "italic");
    expect(italic.insert).toBe("*斜体文字*");
    expect(italic.selection).toEqual({ anchor: 8, head: 8 });
    expect(italic.from).toBe(3);
    expect(italic.to).toBe(3);

    const link = applySyntaxOp("", 0, 0, "link");
    expect(link.insert).toBe("[链接文字](https://)");
    expect(link.selection).toEqual({ anchor: 5, head: 5 });
  });

  it("wraps a selected link target", () => {
    const link = applySyntaxOp("看文档", 0, 3, "link");
    expect(link.insert).toBe("[看文档](https://)");
    expect(link.selection).toEqual({ anchor: 1, head: 4 });
  });

  it("prefixes the current line for block syntax", () => {
    expect(applySyntaxOp("标题", 2, 2, "heading")).toEqual({
      from: 0,
      to: 0,
      insert: "## ",
      selection: { anchor: 5, head: 5 },
    });
    expect(applySyntaxOp("第一行\n第二行", 6, 6, "heading")).toEqual({
      from: 4,
      to: 4,
      insert: "## ",
      selection: { anchor: 9, head: 9 },
    });
    expect(applySyntaxOp("条目", 0, 0, "list").insert).toBe("- ");
    expect(applySyntaxOp("条目", 0, 0, "todo").insert).toBe("- [ ] ");
    expect(applySyntaxOp("引用", 0, 0, "quote").insert).toBe("> ");
  });

  it("uses fences without a single-line selection and inline code with one", () => {
    const block = applySyntaxOp("abc", 3, 3, "code");
    expect(block.insert).toBe("```\n代码\n```");
    expect(block.selection).toEqual({ anchor: 9, head: 9 });

    const inline = applySyntaxOp("abc", 0, 3, "code");
    expect(inline.insert).toBe("`abc`");
    expect(inline.selection).toEqual({ anchor: 1, head: 4 });

    const multiline = applySyntaxOp("a\nb", 0, 3, "code");
    expect(multiline.insert).toBe("```\na\nb\n```");
    expect(multiline.selection).toEqual({ anchor: 4, head: 7 });
  });

  it("clamps out-of-range selections to the document", () => {
    const edit = applySyntaxOp("abc", 99, 120, "bold");
    expect(edit.from).toBe(3);
    expect(edit.to).toBe(3);
    expect(edit.insert).toBe("**加粗文字**");
  });
});

describe("mergeVoiceText", () => {
  it("replaces blank text and separates appended transcriptions", () => {
    expect(mergeVoiceText("", "语音")).toBe("语音");
    expect(mergeVoiceText("   ", "语音")).toBe("语音");
    expect(mergeVoiceText("先说一句", "语音")).toBe("先说一句 语音");
    expect(mergeVoiceText("先说一句 ", "语音")).toBe("先说一句 语音");
    expect(mergeVoiceText("先说一句\n", "语音")).toBe("先说一句\n语音");
  });
});
