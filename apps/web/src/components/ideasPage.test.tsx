import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { api } from "../api";
import { invalidatePageCache } from "../pageCache";
import type { IdeaDraft, IdeaItem, IdeaItemDetail } from "../types";
import { IdeasPage } from "./IdeasPage";

vi.mock("../api", () => ({
  api: {
    listIdeaItems: vi.fn(),
    createIdeaItem: vi.fn(),
    getIdeaItem: vi.fn(),
    updateIdeaItem: vi.fn(),
    deleteIdeaItem: vi.fn(),
    createIdeaDraft: vi.fn(),
    updateIdeaDraft: vi.fn(),
    deleteIdeaDraft: vi.fn(),
    getAsrConfig: vi.fn(),
    transcribeAudio: vi.fn(),
  },
  errorText: (exc: unknown) => String(exc),
}));

// The real CodeMirror editor needs a live browser layout; the page tests use
// a textarea stand-in with the same props and imperative handle, while
// ideasMarkdownInput.test.tsx covers the real editor.
vi.mock("./IdeasMarkdownInput", async () => {
  const React = await import("react");
  const { applySyntaxOp } = await import("./ideasEditorOps");
  const MockInput = React.forwardRef(function MockInput(
    props: {
      value: string;
      onChange: (value: string) => void;
      onSubmitShortcut?: () => void;
      onEscape?: () => void;
      placeholder?: string;
      ariaLabel: string;
    },
    ref: React.Ref<unknown>,
  ) {
    const { value, onChange, onSubmitShortcut, onEscape, placeholder, ariaLabel } =
      props;
    React.useImperativeHandle(ref, () => ({
      insertSyntax: (op: Parameters<typeof applySyntaxOp>[3]) => {
        const edit = applySyntaxOp(value, value.length, value.length, op);
        onChange(value.slice(0, edit.from) + edit.insert + value.slice(edit.to));
      },
    }));
    return React.createElement("textarea", {
      "aria-label": ariaLabel,
      placeholder,
      value,
      onChange: (event: React.ChangeEvent<HTMLTextAreaElement>) =>
        onChange(event.target.value),
      onKeyDown: (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
        if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
          event.preventDefault();
          onSubmitShortcut?.();
        }
        if (event.key === "Escape" && onEscape) {
          event.preventDefault();
          onEscape();
        }
      },
    });
  });
  return { IdeasMarkdownInput: MockInput };
});

function item(overrides: Partial<IdeaItem> = {}): IdeaItem {
  return {
    id: "item-1",
    title: "装修",
    status: "open",
    draft_count: 0,
    last_draft_at: null,
    created_at: "2026-12-27T10:00:00+00:00",
    updated_at: "2026-12-27T10:00:00+00:00",
    ...overrides,
  };
}

function draft(overrides: Partial<IdeaDraft> = {}): IdeaDraft {
  return {
    id: "draft-1",
    item_id: "item-1",
    content: "先定地板",
    images: [],
    created_at: "2026-12-27T10:05:00+00:00",
    updated_at: "2026-12-27T10:05:00+00:00",
    edited: false,
    ...overrides,
  };
}

function detail(overrides: Partial<IdeaItemDetail> = {}): IdeaItemDetail {
  return {
    ...item({ draft_count: 1, last_draft_at: "2026-12-27T10:05:00+00:00" }),
    drafts: [draft()],
    ...overrides,
  };
}

function railDay(value: string): string {
  const date = new Date(value);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function railTime(value: string): string {
  const date = new Date(value);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

class FakeMediaRecorder {
  static isTypeSupported = vi.fn(() => true);
  state = "inactive";
  mimeType: string;
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  constructor(_stream: MediaStream, options?: { mimeType?: string }) {
    this.mimeType = options?.mimeType ?? "audio/webm";
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({
      data: new Blob(["audio"], { type: this.mimeType }),
    });
    this.onstop?.();
  }
}

beforeEach(() => {
  vi.clearAllMocks();
  invalidatePageCache("ideas:");
  URL.createObjectURL = vi.fn(() => "blob:test");
  URL.revokeObjectURL = vi.fn();
  vi.mocked(api.getAsrConfig).mockResolvedValue({
    enabled: false,
    has_api_key: false,
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function enableVoiceMocks() {
  vi.mocked(api.getAsrConfig).mockResolvedValue({
    enabled: true,
    has_api_key: true,
  });
  vi.stubGlobal("MediaRecorder", FakeMediaRecorder);
  Object.defineProperty(navigator, "mediaDevices", {
    value: {
      getUserMedia: vi.fn().mockResolvedValue({
        getTracks: () => [{ stop: vi.fn() }],
      }),
    },
    configurable: true,
  });
}

describe("IdeasPage", () => {
  it("creates an item from the chips row and opens its empty draft stream", async () => {
    vi.mocked(api.listIdeaItems)
      .mockResolvedValueOnce({ items: [] })
      .mockResolvedValue({ items: [item()] });
    vi.mocked(api.createIdeaItem).mockResolvedValue(item());
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });

    render(<IdeasPage onClose={() => {}} />);
    expect(await screen.findByText(/还没有事项/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "想法" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "＋ 新事项" }));
    fireEvent.change(screen.getByLabelText("新事项标题"), {
      target: { value: "  装修  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "创建" }));

    await waitFor(() => expect(api.createIdeaItem).toHaveBeenCalledWith("装修"));
    expect(await screen.findByRole("heading", { name: "装修" })).toBeTruthy();
    expect(await screen.findByText("还没有想法草稿。写下第一条想法吧。")).toBeTruthy();
  });

  it("records a draft with an image, then edits it and keeps the saved time", async () => {
    const created = draft({
      content: "先定木地板",
      images: [
        {
          name: "abc123def456.png",
          url: "/api/ideas/images/draft-1/abc123def456.png",
        },
      ],
    });
    vi.mocked(api.listIdeaItems).mockResolvedValue({
      items: [item({ draft_count: 1, last_draft_at: created.created_at })],
    });
    vi.mocked(api.getIdeaItem)
      .mockResolvedValueOnce({ ...item(), drafts: [] })
      .mockResolvedValueOnce({
        ...item({ draft_count: 1 }),
        drafts: [created],
      })
      .mockResolvedValue({
        ...item({ draft_count: 1 }),
        drafts: [{ ...created, content: "改过的", edited: true }],
      });
    vi.mocked(api.createIdeaDraft).mockResolvedValue(created);
    vi.mocked(api.updateIdeaDraft).mockResolvedValue({ ...created, edited: true });

    const { container } = render(<IdeasPage onClose={() => {}} />);
    const composer = (await screen.findByLabelText(
      "记一条想法草稿",
    )) as HTMLTextAreaElement;
    fireEvent.change(composer, { target: { value: "先定地板" } });
    const file = new File(["png"], "shot.png", { type: "image/png" });
    const fileInput = container.querySelector(
      '.ideas-composer[data-composer="new"] .ideas-file-input',
    ) as HTMLInputElement;
    fireEvent.change(fileInput, { target: { files: [file] } });
    expect(await screen.findByAltText("shot.png")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await waitFor(() =>
      expect(api.createIdeaDraft).toHaveBeenCalledWith("item-1", "先定地板", [file]),
    );

    expect(await screen.findByText("先定木地板")).toBeTruthy();
    expect(screen.getByAltText("想法草稿图片 abc123def456.png")).toBeTruthy();
    expect(container.querySelector(".ideas-rail-day")?.textContent).toBe(
      railDay(created.created_at),
    );
    expect(container.querySelector(".ideas-rail-time")?.textContent).toBe(
      railTime(created.created_at),
    );

    fireEvent.click(screen.getByRole("button", { name: "编辑" }));
    fireEvent.change(screen.getByLabelText("编辑想法草稿"), {
      target: { value: "改过的" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存修改" }));
    await waitFor(() =>
      expect(api.updateIdeaDraft).toHaveBeenCalledWith("draft-1", {
        content: "改过的",
        keepImages: ["abc123def456.png"],
        images: [],
      }),
    );
    expect(await screen.findByText("已编辑")).toBeTruthy();
    expect(container.querySelector(".ideas-rail-day")?.textContent).toBe(
      railDay(created.created_at),
    );
  });

  it("asks for confirmation before deleting a draft and an item", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({
      items: [item({ draft_count: 1 })],
    });
    vi.mocked(api.getIdeaItem)
      .mockResolvedValueOnce(detail())
      .mockResolvedValue({ ...item(), drafts: [] });
    vi.mocked(api.deleteIdeaDraft).mockResolvedValue({ deleted: true });
    vi.mocked(api.deleteIdeaItem).mockResolvedValue({ deleted: true });

    render(<IdeasPage onClose={() => {}} />);
    expect(await screen.findByText("先定地板")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "删除" }));
    expect(api.deleteIdeaDraft).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
    fireEvent.click(
      screen.getAllByRole("button", { name: "删除" }).at(-1) as HTMLButtonElement,
    );
    await waitFor(() => expect(api.deleteIdeaDraft).toHaveBeenCalledWith("draft-1"));

    fireEvent.click(screen.getByRole("button", { name: "删除事项" }));
    fireEvent.click(
      screen.getAllByRole("button", { name: "删除" }).at(-1) as HTMLButtonElement,
    );
    await waitFor(() => expect(api.deleteIdeaItem).toHaveBeenCalledWith("item-1"));
  });

  it("renders items as chips in server order, switches items and shows drafts newest first", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({
      items: [
        item({ id: "a", title: "进行中的事", status: "open", draft_count: 2 }),
        item({ id: "b", title: "已完成的事", status: "done", draft_count: 0 }),
      ],
    });
    vi.mocked(api.getIdeaItem).mockImplementation(async (itemId: string) =>
      itemId === "a"
        ? {
            ...item({ id: "a", title: "进行中的事", draft_count: 2 }),
            drafts: [
              draft({
                id: "new",
                content: "新的一条",
                created_at: "2026-12-27T11:00:00+00:00",
              }),
              draft({
                id: "old",
                content: "旧的一条",
                created_at: "2026-12-27T10:00:00+00:00",
              }),
            ],
          }
        : {
            ...item({
              id: "b",
              title: "已完成的事",
              status: "done",
              draft_count: 0,
            }),
            drafts: [],
          },
    );

    const { container } = render(<IdeasPage onClose={() => {}} />);
    await waitFor(() =>
      expect(container.querySelectorAll(".ideas-chip-title").length).toBe(2),
    );
    expect(
      Array.from(container.querySelectorAll(".ideas-chip-title")).map(
        (node) => node.textContent,
      ),
    ).toEqual(["进行中的事", "已完成的事"]);
    expect(
      screen.getByRole("button", { name: /进行中的事/ }).getAttribute("aria-pressed"),
    ).toBe("true");

    await waitFor(() =>
      expect(container.querySelectorAll(".ideas-entry").length).toBe(2),
    );
    const entries = Array.from(container.querySelectorAll(".ideas-entry"));
    expect(entries[0].textContent).toContain("新的一条");
    expect(entries[1].textContent).toContain("旧的一条");

    fireEvent.click(screen.getByRole("button", { name: /已完成的事/ }));
    await waitFor(() => expect(api.getIdeaItem).toHaveBeenLastCalledWith("b"));
    expect(await screen.findByRole("heading", { name: "已完成的事" })).toBeTruthy();
    expect(await screen.findByText("还没有想法草稿。写下第一条想法吧。")).toBeTruthy();
  });

  it("tells the user when picked images exceed the per-draft limit", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });
    const { container } = render(<IdeasPage onClose={() => {}} />);
    await screen.findByLabelText("记一条想法草稿");

    const files = Array.from(
      { length: 11 },
      (_, index) => new File(["x"], `shot-${index}.png`, { type: "image/png" }),
    );
    const input = container.querySelector(
      '.ideas-composer[data-composer="new"] .ideas-file-input',
    ) as HTMLInputElement;
    fireEvent.change(input, { target: { files } });

    expect(await screen.findByText(/最多 10 张图片/)).toBeTruthy();
    expect(
      container.querySelectorAll(
        '.ideas-composer[data-composer="new"] .ideas-image-chip',
      ).length,
    ).toBe(10);
  });

  it("accepts pasted images on the whole composer card", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });
    const { container } = render(<IdeasPage onClose={() => {}} />);
    await screen.findByLabelText("记一条想法草稿");

    const card = container.querySelector(".ideas-composer") as HTMLElement;
    const file = new File(["png"], "pasted.png", { type: "image/png" });
    fireEvent.paste(card, { clipboardData: { files: [file] } });
    expect(await screen.findByAltText("pasted.png")).toBeTruthy();
  });

  it("toggles the item status", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue(detail());
    vi.mocked(api.updateIdeaItem).mockResolvedValue(item({ status: "done" }));

    render(<IdeasPage onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "标记已完成" }));
    await waitFor(() =>
      expect(api.updateIdeaItem).toHaveBeenCalledWith("item-1", { status: "done" }),
    );
  });

  it("renames the current item inline", async () => {
    vi.mocked(api.listIdeaItems)
      .mockResolvedValueOnce({ items: [item()] })
      .mockResolvedValue({ items: [item({ title: "装修第二版" })] });
    vi.mocked(api.getIdeaItem)
      .mockResolvedValueOnce(detail())
      .mockResolvedValue(detail({ title: "装修第二版" }));
    vi.mocked(api.updateIdeaItem).mockResolvedValue(
      item({ title: "装修第二版" }),
    );

    render(<IdeasPage onClose={() => {}} />);
    await screen.findByRole("heading", { name: "装修" });
    fireEvent.click(screen.getByRole("button", { name: "改名" }));
    const input = screen.getByLabelText("事项标题") as HTMLInputElement;
    expect(input.value).toBe("装修");
    fireEvent.change(input, { target: { value: "  装修第二版  " } });
    const renameForm = input.closest("form") as HTMLFormElement;
    fireEvent.click(renameForm.querySelector('button[type="submit"]') as HTMLButtonElement);

    await waitFor(() =>
      expect(api.updateIdeaItem).toHaveBeenCalledWith("item-1", {
        title: "装修第二版",
      }),
    );
    expect(
      await screen.findByRole("heading", { name: "装修第二版" }),
    ).toBeTruthy();
  });

  it("opens images in a lightbox and closes it with Esc or a click", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({
      items: [item({ draft_count: 1 })],
    });
    vi.mocked(api.getIdeaItem).mockResolvedValue(
      detail({
        drafts: [
          draft({
            content: "",
            images: [
              { name: "abc.png", url: "/api/ideas/images/draft-1/abc.png" },
            ],
          }),
        ],
      }),
    );

    render(<IdeasPage onClose={() => {}} />);
    const thumb = await screen.findByRole("button", {
      name: "放大查看图片 abc.png",
    });
    fireEvent.click(thumb);
    const dialog = screen.getByRole("dialog", { name: "图片预览" });
    expect(dialog.querySelector("img")?.getAttribute("src")).toBe(
      "/api/ideas/images/draft-1/abc.png",
    );
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "图片预览" })).toBeNull();

    fireEvent.click(thumb);
    fireEvent.click(screen.getByRole("dialog", { name: "图片预览" }));
    expect(screen.queryByRole("dialog", { name: "图片预览" })).toBeNull();
  });

  it("renders draft markdown and never renders raw html", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({
      items: [item({ draft_count: 1 })],
    });
    vi.mocked(api.getIdeaItem).mockResolvedValue(
      detail({
        drafts: [
          draft({ content: "**加粗** 与 <b>不渲染</b> 与 `代码`" }),
        ],
      }),
    );

    const { container } = render(<IdeasPage onClose={() => {}} />);
    await waitFor(() =>
      expect(container.querySelector(".ideas-entry .markdown strong")).toBeTruthy(),
    );
    const markdown = container.querySelector(".ideas-entry .markdown") as HTMLElement;
    expect(markdown.querySelector("strong")?.textContent).toBe("加粗");
    expect(markdown.querySelector("code")?.textContent).toBe("代码");
    expect(markdown.querySelector("b")).toBeNull();
    expect(markdown.textContent).toContain("<b>不渲染</b>");
  });

  it("wires the toolbar, freezes markdown on preview and saves via Mod+Enter", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });
    vi.mocked(api.createIdeaDraft).mockResolvedValue(draft({ content: "x" }));

    const { container } = render(<IdeasPage onClose={() => {}} />);
    const composer = (await screen.findByLabelText(
      "记一条想法草稿",
    )) as HTMLTextAreaElement;
    fireEvent.change(composer, { target: { value: "先定地板" } });
    fireEvent.click(screen.getByRole("button", { name: "加粗" }));
    expect(
      (screen.getByLabelText("记一条想法草稿") as HTMLTextAreaElement).value,
    ).toBe("先定地板**加粗文字**");
    fireEvent.click(screen.getByRole("button", { name: "标题" }));
    const headingValue = "## 先定地板**加粗文字**";
    expect(
      (screen.getByLabelText("记一条想法草稿") as HTMLTextAreaElement).value,
    ).toBe(headingValue);

    fireEvent.click(screen.getByRole("button", { name: "预览" }));
    expect(container.querySelector(".ideas-preview h2 strong")?.textContent).toBe(
      "加粗文字",
    );
    fireEvent.click(screen.getByRole("button", { name: "继续编辑" }));
    const composerAgain = screen.getByLabelText(
      "记一条想法草稿",
    ) as HTMLTextAreaElement;
    expect(composerAgain.value).toBe(headingValue);

    fireEvent.keyDown(composerAgain, { key: "Enter" });
    expect(api.createIdeaDraft).not.toHaveBeenCalled();
    fireEvent.keyDown(composerAgain, { key: "Enter", ctrlKey: true });
    await waitFor(() =>
      expect(api.createIdeaDraft).toHaveBeenCalledWith("item-1", headingValue, []),
    );
  });

  it("keeps save and Esc cancel working while the preview replaces the editor", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue(detail());
    vi.mocked(api.createIdeaDraft).mockResolvedValue(draft({ content: "x" }));
    vi.mocked(api.updateIdeaDraft).mockResolvedValue(draft({ edited: true }));

    render(<IdeasPage onClose={() => {}} />);
    const composer = (await screen.findByLabelText(
      "记一条想法草稿",
    )) as HTMLTextAreaElement;
    fireEvent.change(composer, { target: { value: "预览里保存" } });
    fireEvent.click(screen.getByRole("button", { name: "预览" }));
    fireEvent.keyDown(window, { key: "Enter", ctrlKey: true });
    await waitFor(() =>
      expect(api.createIdeaDraft).toHaveBeenCalledWith(
        "item-1",
        "预览里保存",
        [],
      ),
    );

    fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
    expect(await screen.findByLabelText("编辑想法草稿")).toBeTruthy();
    fireEvent.click(
      screen.getAllByRole("button", { name: "预览" }).at(-1) as HTMLButtonElement,
    );
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByLabelText("编辑想法草稿")).toBeNull(),
    );
    expect(api.updateIdeaDraft).not.toHaveBeenCalled();
  });

  it("cancels editing a draft with Esc without saving", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue(detail());

    render(<IdeasPage onClose={() => {}} />);
    await screen.findByText("先定地板");
    fireEvent.click(screen.getByRole("button", { name: "编辑" }));
    const editor = (await screen.findByLabelText(
      "编辑想法草稿",
    )) as HTMLTextAreaElement;
    expect(editor.value).toBe("先定地板");
    fireEvent.change(editor, { target: { value: "改一下" } });
    fireEvent.keyDown(editor, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByLabelText("编辑想法草稿")).toBeNull(),
    );
    expect(api.updateIdeaDraft).not.toHaveBeenCalled();
  });

  it("transcribes speech into the composer and disables saving while recording", async () => {
    enableVoiceMocks();
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });
    vi.mocked(api.createIdeaDraft).mockResolvedValue(draft({ content: "t" }));
    vi.mocked(api.transcribeAudio).mockResolvedValue({
      text: "语音来的想法",
      duration_ms: 2000,
    });
    const nowSpy = vi.spyOn(Date, "now");

    render(<IdeasPage onClose={() => {}} />);
    const composer = (await screen.findByLabelText(
      "记一条想法草稿",
    )) as HTMLTextAreaElement;
    fireEvent.change(composer, { target: { value: "先说一句" } });
    const mic = await screen.findByLabelText("语音转文字");
    expect(
      (screen.getByRole("button", { name: "保存" }) as HTMLButtonElement).disabled,
    ).toBe(false);

    nowSpy.mockReturnValue(1000);
    fireEvent.click(mic);
    const stopButton = await screen.findByLabelText("停止录音并转写");
    expect(
      (screen.getByRole("button", { name: "保存" }) as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(screen.getByText(/0:00 \/ 2:00/)).toBeTruthy();

    nowSpy.mockReturnValue(3000);
    fireEvent.click(stopButton);
    expect(await screen.findByText("正在转写…")).toBeTruthy();
    await waitFor(() =>
      expect(
        (screen.getByLabelText("记一条想法草稿") as HTMLTextAreaElement).value,
      ).toBe("先说一句 语音来的想法"),
    );
    expect(api.transcribeAudio).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await waitFor(() =>
      expect(api.createIdeaDraft).toHaveBeenCalledWith(
        "item-1",
        "先说一句 语音来的想法",
        [],
      ),
    );
  });

  it("hides the microphone when speech recognition is disabled", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });

    render(<IdeasPage onClose={() => {}} />);
    await screen.findByLabelText("记一条想法草稿");
    await waitFor(() => expect(api.getAsrConfig).toHaveBeenCalled());
    expect(screen.queryByLabelText("语音转文字")).toBeNull();
  });
});
