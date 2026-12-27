import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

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
  },
  errorText: (exc: unknown) => String(exc),
}));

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

function savedAt(value: string): string {
  return new Date(value).toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  invalidatePageCache("ideas:");
  URL.createObjectURL = vi.fn(() => "blob:test");
  URL.revokeObjectURL = vi.fn();
});

describe("IdeasPage", () => {
  it("creates an item and opens its empty draft list", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [] });
    vi.mocked(api.createIdeaItem).mockResolvedValue(item());
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });

    render(<IdeasPage onClose={() => {}} />);
    expect(await screen.findByText(/还没有事项/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText("事项标题"), {
      target: { value: "  装修  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "新建事项" }));

    await waitFor(() => expect(api.createIdeaItem).toHaveBeenCalledWith("装修"));
    expect(await screen.findByText("还没有想法草稿。写下第一条想法吧。")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "装修" })).toBeTruthy();
  });

  it("records a draft with an image, then edits it and keeps the saved time", async () => {
    const created = draft({
      content: "先定木地板",
      images: [{ name: "abc123def456.png", url: "/api/ideas/images/draft-1/abc123def456.png" }],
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
      .mockResolvedValueOnce({
        ...item({ draft_count: 1 }),
        drafts: [{ ...created, content: "改过的", edited: true }],
      });
    vi.mocked(api.createIdeaDraft).mockResolvedValue(created);
    vi.mocked(api.updateIdeaDraft).mockResolvedValue({ ...created, edited: true });

    render(<IdeasPage onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /装修/ }));

    const composer = await screen.findByLabelText("记一条想法草稿");
    fireEvent.change(composer, { target: { value: "先定地板" } });
    const file = new File(["png"], "shot.png", { type: "image/png" });
    const fileInput = document.querySelector(
      ".ideas-composer .ideas-file-input",
    ) as HTMLInputElement;
    fireEvent.change(fileInput, { target: { files: [file] } });
    expect(await screen.findByAltText("shot.png")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await waitFor(() =>
      expect(api.createIdeaDraft).toHaveBeenCalledWith("item-1", "先定地板", [file]),
    );

    expect(
      await screen.findByText(`保存于 ${savedAt(created.created_at)}`),
    ).toBeTruthy();
    expect(screen.getByText("先定木地板")).toBeTruthy();
    expect(screen.getByAltText("想法草稿图片 abc123def456.png")).toBeTruthy();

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
    expect(screen.getByText(`保存于 ${savedAt(created.created_at)}`)).toBeTruthy();
  });

  it("asks for confirmation before deleting a draft and an item", async () => {
    const existing = draft();
    vi.mocked(api.listIdeaItems).mockResolvedValue({
      items: [item({ draft_count: 1 })],
    });
    vi.mocked(api.getIdeaItem)
      .mockResolvedValueOnce(detail())
      .mockResolvedValueOnce({
        ...item(),
        drafts: [],
      });
    vi.mocked(api.deleteIdeaDraft).mockResolvedValue({ deleted: true });
    vi.mocked(api.deleteIdeaItem).mockResolvedValue({ deleted: true });

    render(<IdeasPage onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /装修/ }));
    expect(await screen.findByText(existing.content)).toBeTruthy();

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

  it("renders items in server order and drafts newest first", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({
      items: [
        item({ id: "a", title: "进行中的事", status: "open", draft_count: 1 }),
        item({ id: "b", title: "已完成的事", status: "done", draft_count: 2 }),
      ],
    });
    vi.mocked(api.getIdeaItem).mockResolvedValue({
      ...item({ id: "a", title: "进行中的事" }),
      drafts: [
        draft({ id: "new", content: "新的一条", created_at: "2026-12-27T11:00:00+00:00" }),
        draft({ id: "old", content: "旧的一条", created_at: "2026-12-27T10:00:00+00:00" }),
      ],
    });

    const { container } = render(<IdeasPage onClose={() => {}} />);
    await waitFor(() =>
      expect(container.querySelectorAll(".ideas-item-title").length).toBe(2),
    );
    expect(
      Array.from(container.querySelectorAll(".ideas-item-title")).map(
        (node) => node.textContent,
      ),
    ).toEqual(["进行中的事", "已完成的事"]);

    fireEvent.click(screen.getByRole("button", { name: /进行中的事/ }));
    await waitFor(() =>
      expect(container.querySelectorAll(".ideas-draft-text").length).toBe(2),
    );
    expect(
      Array.from(container.querySelectorAll(".ideas-draft-text")).map(
        (node) => node.textContent,
      ),
    ).toEqual(["新的一条", "旧的一条"]);
  });

  it("tells the user when picked images exceed the per-draft limit", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });
    const { container } = render(<IdeasPage onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /装修/ }));
    await screen.findByLabelText("记一条想法草稿");

    const files = Array.from(
      { length: 11 },
      (_, index) => new File(["x"], `shot-${index}.png`, { type: "image/png" }),
    );
    const input = document.querySelector(
      ".ideas-composer .ideas-file-input",
    ) as HTMLInputElement;
    fireEvent.change(input, { target: { files } });

    expect(await screen.findByText(/最多 10 张图片/)).toBeTruthy();
    expect(container.querySelectorAll(".ideas-composer .ideas-image-chip").length).toBe(10);
  });

  it("accepts pasted images on the whole composer card", async () => {
    vi.mocked(api.listIdeaItems).mockResolvedValue({ items: [item()] });
    vi.mocked(api.getIdeaItem).mockResolvedValue({ ...item(), drafts: [] });
    const { container } = render(<IdeasPage onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /装修/ }));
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
    fireEvent.click(await screen.findByRole("button", { name: /装修/ }));
    fireEvent.click(await screen.findByRole("button", { name: "标记已完成" }));
    await waitFor(() =>
      expect(api.updateIdeaItem).toHaveBeenCalledWith("item-1", { status: "done" }),
    );
  });
});
