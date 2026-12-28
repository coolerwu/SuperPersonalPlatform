import { createRef } from "react";
import { fireEvent, render, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  IdeasMarkdownInput,
  type IdeasMarkdownInputHandle,
} from "./IdeasMarkdownInput";

function editorContent(container: HTMLElement): HTMLElement {
  const content = container.querySelector(".cm-content");
  if (!content) throw new Error("editor content not rendered");
  return content as HTMLElement;
}

describe("IdeasMarkdownInput", () => {
  it("mounts a source editor with the raw markdown and aria label", () => {
    const { container } = render(
      <IdeasMarkdownInput
        value={"## 标题\n\n- **加粗**"}
        onChange={() => {}}
        ariaLabel="记一条想法草稿"
      />,
    );
    const content = editorContent(container);
    expect(content.textContent).toContain("## 标题");
    expect(content.textContent).toContain("- **加粗**");
    expect(content.getAttribute("aria-label")).toBe("记一条想法草稿");
  });

  it("reports document edits made through the toolbar handle", () => {
    const onChange = vi.fn();
    const ref = createRef<IdeasMarkdownInputHandle>();
    render(
      <IdeasMarkdownInput
        ref={ref}
        value="先定地板"
        onChange={onChange}
        ariaLabel="记一条想法草稿"
      />,
    );
    ref.current?.insertSyntax("heading");
    expect(onChange).toHaveBeenCalledWith("## 先定地板");
  });

  it("calls the save shortcut on Mod+Enter and the escape handler on Esc", () => {
    const onSubmit = vi.fn();
    const onEscape = vi.fn();
    const { container } = render(
      <IdeasMarkdownInput
        value="abc"
        onChange={() => {}}
        onSubmitShortcut={onSubmit}
        onEscape={onEscape}
        ariaLabel="输入"
      />,
    );
    const content = editorContent(container);
    content.focus();
    fireEvent.focus(content);
    // jsdom reports an empty navigator.platform, so CodeMirror treats Ctrl as Mod.
    fireEvent.keyDown(content, { key: "Enter", ctrlKey: true });
    expect(onSubmit).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(content, { key: "Escape" });
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  it("inserts a newline on plain Enter instead of saving", () => {
    const onChange = vi.fn();
    const onSubmit = vi.fn();
    const { container } = render(
      <IdeasMarkdownInput
        value="abc"
        onChange={onChange}
        onSubmitShortcut={onSubmit}
        ariaLabel="输入"
      />,
    );
    fireEvent.keyDown(editorContent(container), { key: "Enter" });
    expect(onSubmit).not.toHaveBeenCalled();
    expect(onChange).toHaveBeenCalledWith("\nabc");
  });

  it("syncs external value changes into the editor document", async () => {
    const { container, rerender } = render(
      <IdeasMarkdownInput value="旧的" onChange={() => {}} ariaLabel="输入" />,
    );
    expect(editorContent(container).textContent).toContain("旧的");
    rerender(
      <IdeasMarkdownInput value="旧的新追加" onChange={() => {}} ariaLabel="输入" />,
    );
    await waitFor(() =>
      expect(editorContent(container).textContent).toContain("旧的新追加"),
    );
  });
});
