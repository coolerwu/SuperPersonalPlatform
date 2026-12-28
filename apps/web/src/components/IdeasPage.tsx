import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { api, errorText } from "../api";
import { prepareImageForUpload } from "../imageUpload";
import { invalidatePageCache, peekPageCache, storePageCache } from "../pageCache";
import type { IdeaDraft, IdeaItem, IdeaItemDetail } from "../types";
import { ConfirmDialog } from "./ConfirmDialog";
import { IdeasComposer, type ComposerImage } from "./IdeasComposer";
import { Markdown } from "./Markdown";

const ITEMS_CACHE_KEY = "ideas:items";
const MAX_IMAGES = 10;
const IMAGE_LIMIT_PREFIX = `每条想法草稿最多 ${MAX_IMAGES} 张图片`;

function acceptWithinLimit(
  used: number,
  files: File[],
): { accepted: File[]; dropped: number } {
  const accepted = files.slice(0, Math.max(0, MAX_IMAGES - used));
  return { accepted, dropped: files.length - accepted.length };
}

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

function savedDay(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

function savedTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function fullSavedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function statusLabel(status: "open" | "done"): string {
  return status === "done" ? "已完成" : "进行中";
}

function useObjectUrls(files: File[]): string[] {
  const urls = useMemo(() => files.map((file) => URL.createObjectURL(file)), [files]);
  useEffect(() => () => urls.forEach((url) => URL.revokeObjectURL(url)), [urls]);
  return urls;
}

function useImageEntries(files: File[], keyPrefix: string): ComposerImage[] {
  const urls = useObjectUrls(files);
  return files.map((file, index) => ({
    key: `${keyPrefix}:${index}:${file.name}:${file.lastModified}`,
    name: file.name,
    previewUrl: urls[index],
  }));
}

async function prepareImages(raw: FileList | File[] | null | undefined): Promise<File[]> {
  const list = Array.from(raw ?? []).filter((file) => file.type.startsWith("image/"));
  const prepared: File[] = [];
  for (const file of list) prepared.push(await prepareImageForUpload(file));
  return prepared;
}

export function IdeasPage({ onClose }: { onClose: () => void }) {
  const [items, setItems] = useState<IdeaItem[]>(
    () => peekPageCache<IdeaItem[]>(ITEMS_CACHE_KEY) ?? [],
  );
  const [itemsLoading, setItemsLoading] = useState(
    () => peekPageCache<IdeaItem[]>(ITEMS_CACHE_KEY) === null,
  );
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<IdeaItemDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [asrEnabled, setAsrEnabled] = useState(false);

  const [newItemOpen, setNewItemOpen] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [creating, setCreating] = useState(false);

  const [renamingId, setRenamingId] = useState("");
  const [renameText, setRenameText] = useState("");
  const [savingRename, setSavingRename] = useState(false);

  const [draftText, setDraftText] = useState("");
  const [draftFiles, setDraftFiles] = useState<File[]>([]);
  const [savingDraft, setSavingDraft] = useState(false);

  const [editingId, setEditingId] = useState("");
  const [editText, setEditText] = useState("");
  const [editKeep, setEditKeep] = useState<string[]>([]);
  const [editNewFiles, setEditNewFiles] = useState<File[]>([]);
  const [savingEdit, setSavingEdit] = useState(false);

  const [itemToDelete, setItemToDelete] = useState<IdeaItem | null>(null);
  const [draftToDelete, setDraftToDelete] = useState<IdeaDraft | null>(null);
  const [lightbox, setLightbox] = useState<{ url: string; name: string } | null>(
    null,
  );

  // Mirrors of the image lists so concurrent async image preparation reads a
  // fresh count instead of a stale render snapshot.
  const draftFilesRef = useRef<File[]>([]);
  const editFilesRef = useRef<File[]>([]);
  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;

  function applyDraftFiles(next: File[]) {
    draftFilesRef.current = next;
    setDraftFiles(next);
  }

  function applyEditFiles(next: File[]) {
    editFilesRef.current = next;
    setEditNewFiles(next);
  }

  function resetNewComposer() {
    setDraftText("");
    applyDraftFiles([]);
  }

  const loadItems = useCallback(async () => {
    setItemsLoading(true);
    try {
      const response = await api.listIdeaItems();
      storePageCache(ITEMS_CACHE_KEY, response.items);
      setItems(response.items);
      setSelectedId((current) =>
        current && response.items.some((item) => item.id === current)
          ? current
          : (response.items[0]?.id ?? ""),
      );
      setError("");
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setItemsLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (itemId: string) => {
    setDetailLoading(true);
    try {
      const next = await api.getIdeaItem(itemId);
      if (selectedIdRef.current !== itemId) return;
      setDetail(next);
      setError("");
    } catch (exc) {
      if (selectedIdRef.current !== itemId) return;
      setError(errorText(exc));
      setDetail(null);
    } finally {
      if (selectedIdRef.current === itemId) setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  useEffect(() => {
    let cancelled = false;
    api
      .getAsrConfig()
      .then((config) => {
        if (!cancelled) setAsrEnabled(Boolean(config.enabled));
      })
      .catch(() => {
        if (!cancelled) setAsrEnabled(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    void loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  useEffect(() => {
    if (!lightbox) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setLightbox(null);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [lightbox]);

  function openItem(itemId: string) {
    if (itemId === selectedId) return;
    setSelectedId(itemId);
    setEditingId("");
    setRenamingId("");
    setNotice("");
    setError("");
    resetNewComposer();
  }

  async function refreshAll(itemId: string) {
    invalidatePageCache("ideas:");
    await Promise.all([loadItems(), loadDetail(itemId)]);
  }

  async function createItem() {
    const title = newTitle.trim();
    if (!title) {
      setError("请填写事项标题");
      return;
    }
    setCreating(true);
    try {
      const item = await api.createIdeaItem(title);
      setNewTitle("");
      setNewItemOpen(false);
      setNotice("事项已创建");
      invalidatePageCache("ideas:");
      await loadItems();
      setSelectedId(item.id);
      setEditingId("");
      setRenamingId("");
      resetNewComposer();
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setCreating(false);
    }
  }

  async function renameItem() {
    const item = selectedItem;
    if (!item) return;
    const title = renameText.trim();
    if (!title) {
      setError("请填写事项标题");
      return;
    }
    setSavingRename(true);
    try {
      await api.updateIdeaItem(item.id, { title });
      setRenamingId("");
      setRenameText("");
      setNotice("事项已改名");
      await refreshAll(item.id);
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setSavingRename(false);
    }
  }

  async function addImagesFor(
    target: "new" | "edit",
    raw: FileList | File[] | null | undefined,
  ) {
    const files = await prepareImages(raw);
    if (!files.length) return;
    const isEdit = target === "edit";
    const current = isEdit ? editFilesRef.current : draftFilesRef.current;
    const used = isEdit ? editKeep.length + current.length : current.length;
    const { accepted, dropped } = acceptWithinLimit(used, files);
    if (dropped > 0) {
      setError(`${IMAGE_LIMIT_PREFIX}，多出的 ${dropped} 张没有加入`);
    } else {
      setError((previous) =>
        previous.startsWith(IMAGE_LIMIT_PREFIX) ? "" : previous,
      );
    }
    if (!accepted.length) return;
    const next = [...current, ...accepted];
    if (isEdit) applyEditFiles(next);
    else applyDraftFiles(next);
  }

  function removeDraftImage(key: string) {
    const index = Number(key.split(":")[1]);
    if (!Number.isInteger(index)) return;
    applyDraftFiles(draftFilesRef.current.filter((_, i) => i !== index));
  }

  function removeEditImage(key: string) {
    if (key.startsWith("keep:")) {
      const name = key.slice("keep:".length);
      setEditKeep((current) => current.filter((item) => item !== name));
      return;
    }
    const index = Number(key.split(":")[1]);
    if (!Number.isInteger(index)) return;
    applyEditFiles(editFilesRef.current.filter((_, i) => i !== index));
  }

  async function saveDraft() {
    if (!selectedId) return;
    if (!draftText.trim() && draftFiles.length === 0) {
      setError("写点文字或加一张图片再保存");
      return;
    }
    setSavingDraft(true);
    try {
      await api.createIdeaDraft(selectedId, draftText, draftFiles);
      resetNewComposer();
      setNotice("已记下");
      await refreshAll(selectedId);
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setSavingDraft(false);
    }
  }

  function startEdit(draft: IdeaDraft) {
    setEditingId(draft.id);
    setEditText(draft.content);
    setEditKeep(draft.images.map((image) => image.name));
    applyEditFiles([]);
    setError("");
  }

  function cancelEdit() {
    setEditingId("");
    applyEditFiles([]);
  }

  async function saveEdit(draft: IdeaDraft) {
    if (!selectedId) return;
    if (!editText.trim() && editKeep.length === 0 && editNewFiles.length === 0) {
      setError("想法草稿至少要有文字或一张图片");
      return;
    }
    setSavingEdit(true);
    try {
      await api.updateIdeaDraft(draft.id, {
        content: editText,
        keepImages: editKeep,
        images: editNewFiles,
      });
      setEditingId("");
      applyEditFiles([]);
      setNotice("想法草稿已更新");
      await refreshAll(selectedId);
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setSavingEdit(false);
    }
  }

  async function confirmDeleteDraft() {
    const draft = draftToDelete;
    setDraftToDelete(null);
    if (!draft || !selectedId) return;
    try {
      await api.deleteIdeaDraft(draft.id);
      setNotice("想法草稿已删除");
      if (editingId === draft.id) cancelEdit();
      await refreshAll(selectedId);
    } catch (exc) {
      setError(errorText(exc));
    }
  }

  async function toggleStatus() {
    const item = selectedItem;
    if (!item) return;
    const nextStatus = item.status === "open" ? "done" : "open";
    try {
      await api.updateIdeaItem(item.id, { status: nextStatus });
      setNotice(nextStatus === "done" ? "事项已完成" : "事项已重新打开");
      await refreshAll(item.id);
    } catch (exc) {
      setError(errorText(exc));
    }
  }

  async function confirmDeleteItem() {
    const item = itemToDelete;
    setItemToDelete(null);
    if (!item) return;
    try {
      await api.deleteIdeaItem(item.id);
      setSelectedId("");
      setDetail(null);
      setEditingId("");
      setRenamingId("");
      setNotice("事项已删除");
      invalidatePageCache("ideas:");
      resetNewComposer();
      await loadItems();
    } catch (exc) {
      setError(errorText(exc));
    }
  }

  const draftImageEntries = useImageEntries(draftFiles, "new");
  const editNewEntries = useImageEntries(editNewFiles, "new");
  const editingDraft = detail?.drafts.find((draft) => draft.id === editingId) ?? null;
  const editKeepEntries: ComposerImage[] = editingDraft
    ? editingDraft.images
        .filter((image) => editKeep.includes(image.name))
        .map((image) => ({
          key: `keep:${image.name}`,
          name: image.name,
          previewUrl: image.url,
        }))
    : [];

  const detailForSelected = detail && detail.id === selectedId ? detail : null;
  const selectedItem: IdeaItem | null =
    detailForSelected ??
    items.find((item) => item.id === selectedId) ??
    null;
  const drafts = detailForSelected?.drafts ?? [];

  return (
    <main className="knowledge-page ideas-page">
      <header className="ideas-topbar">
        <button className="ghost-button" onClick={onClose}>
          返回对话
        </button>
      </header>
      <div className="ideas-scroll">
        <div className="ideas-lane">
          {error && (
            <div className="error-banner" role="alert">
              {error}
            </div>
          )}
          {notice && (
            <div className="ideas-notice" role="status">
              {notice}
            </div>
          )}
          {items.length > 0 || !itemsLoading ? (
            <div className="ideas-chips">
              {items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`ideas-chip ${item.id === selectedId ? "active" : ""}`}
                  aria-pressed={item.id === selectedId}
                  onClick={() => openItem(item.id)}
                >
                  <span
                    className={`ideas-chip-dot ${item.status}`}
                    aria-hidden="true"
                  />
                  <span className="ideas-chip-title">{item.title}</span>
                  <span className="ideas-chip-count">{item.draft_count}</span>
                </button>
              ))}
              <button
                type="button"
                className="ideas-chip ideas-chip-add"
                onClick={() => {
                  setNewItemOpen(true);
                  setNewTitle("");
                }}
              >
                ＋ 新事项
              </button>
            </div>
          ) : null}
          {newItemOpen && (
            <form
              className="ideas-new-item"
              onSubmit={(event) => {
                event.preventDefault();
                void createItem();
              }}
            >
              <input
                aria-label="新事项标题"
                placeholder="新事项标题…"
                value={newTitle}
                onChange={(event) => setNewTitle(event.target.value)}
                maxLength={200}
                autoFocus
              />
              <button
                type="submit"
                className="primary ideas-mini"
                disabled={creating || !newTitle.trim()}
              >
                {creating ? "创建中…" : "创建"}
              </button>
              <button
                type="button"
                className="ghost-button ideas-mini"
                onClick={() => {
                  setNewItemOpen(false);
                  setNewTitle("");
                }}
              >
                取消
              </button>
            </form>
          )}
          {itemsLoading && items.length === 0 ? (
            <div className="ideas-empty">正在加载事项…</div>
          ) : items.length === 0 ? (
            <div className="ideas-empty">
              还没有事项。新建一个事项，开始记下当时的想法。
            </div>
          ) : selectedItem ? (
            <>
              <section className="ideas-item-head">
                {renamingId === selectedItem.id ? (
                  <form
                    className="ideas-rename-form"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void renameItem();
                    }}
                  >
                    <input
                      aria-label="事项标题"
                      value={renameText}
                      onChange={(event) => setRenameText(event.target.value)}
                      maxLength={200}
                      autoFocus
                      onKeyDown={(event) => {
                        if (event.key === "Escape") {
                          event.preventDefault();
                          setRenamingId("");
                          setRenameText("");
                        }
                      }}
                    />
                    <button
                      type="submit"
                      className="primary ideas-mini"
                      disabled={savingRename}
                    >
                      {savingRename ? "保存中…" : "保存"}
                    </button>
                    <button
                      type="button"
                      className="ghost-button ideas-mini"
                      onClick={() => {
                        setRenamingId("");
                        setRenameText("");
                      }}
                    >
                      取消
                    </button>
                  </form>
                ) : (
                  <h2>{selectedItem.title}</h2>
                )}
                <span className={`ideas-pill ${selectedItem.status}`}>
                  {statusLabel(selectedItem.status)}
                </span>
                <span className="ideas-spacer" />
                <div className="ideas-item-actions">
                  {renamingId !== selectedItem.id && (
                    <button
                      type="button"
                      className="ghost-button ideas-mini"
                      onClick={() => {
                        setRenamingId(selectedItem.id);
                        setRenameText(selectedItem.title);
                      }}
                    >
                      改名
                    </button>
                  )}
                  <button
                    type="button"
                    className="ghost-button ideas-mini"
                    onClick={() => void toggleStatus()}
                  >
                    {selectedItem.status === "done" ? "重新打开" : "标记已完成"}
                  </button>
                  <button
                    type="button"
                    className="danger-button ideas-mini"
                    onClick={() => setItemToDelete(selectedItem)}
                  >
                    删除事项
                  </button>
                </div>
              </section>
              <IdeasComposer
                kind="new"
                value={draftText}
                onChange={setDraftText}
                images={draftImageEntries}
                onAddImages={(files) => void addImagesFor("new", files)}
                onRemoveImage={removeDraftImage}
                onSave={() => void saveDraft()}
                saving={savingDraft}
                placeholder="现在想到什么？写点 Markdown，或点「语音」说话转文字…"
                ariaLabel="记一条想法草稿"
                asrEnabled={asrEnabled}
                submitLabel="保存"
              />
              {detailLoading && !detailForSelected ? (
                <div className="ideas-empty">正在加载想法草稿…</div>
              ) : drafts.length === 0 ? (
                <div className="ideas-empty">还没有想法草稿。写下第一条想法吧。</div>
              ) : (
                <div className="ideas-feed">
                  {drafts.map((draft) =>
                    editingId === draft.id ? (
                      <article className="ideas-entry editing" key={draft.id}>
                        <div className="ideas-rail" aria-hidden="true" />
                        <div className="ideas-entry-body">
                          <IdeasComposer
                            key={draft.id}
                            kind="edit"
                            value={editText}
                            onChange={setEditText}
                            images={[...editKeepEntries, ...editNewEntries]}
                            onAddImages={(files) => void addImagesFor("edit", files)}
                            onRemoveImage={removeEditImage}
                            onSave={() => void saveEdit(draft)}
                            onCancel={cancelEdit}
                            saving={savingEdit}
                            placeholder="编辑这条想法草稿…"
                            ariaLabel="编辑想法草稿"
                            asrEnabled={asrEnabled}
                            submitLabel="保存修改"
                          />
                        </div>
                      </article>
                    ) : (
                      <article className="ideas-entry" key={draft.id}>
                        <div className="ideas-rail">
                          <time
                            dateTime={draft.created_at}
                            title={fullSavedAt(draft.created_at)}
                          >
                            <span className="ideas-rail-day">
                              {savedDay(draft.created_at)}
                            </span>
                            <span className="ideas-rail-time">
                              {savedTime(draft.created_at)}
                            </span>
                          </time>
                          {draft.edited ? (
                            <span className="ideas-edited">已编辑</span>
                          ) : null}
                        </div>
                        <div className="ideas-entry-body">
                          {draft.content.trim() ? (
                            <Markdown content={draft.content} />
                          ) : null}
                          {draft.images.length > 0 && (
                            <div className="ideas-image-row">
                              {draft.images.map((image) => (
                                <button
                                  key={image.name}
                                  type="button"
                                  className="ideas-image-chip"
                                  aria-label={`放大查看图片 ${image.name}`}
                                  onClick={() =>
                                    setLightbox({
                                      url: image.url,
                                      name: image.name,
                                    })
                                  }
                                >
                                  <img
                                    src={image.url}
                                    alt={`想法草稿图片 ${image.name}`}
                                    loading="lazy"
                                  />
                                </button>
                              ))}
                            </div>
                          )}
                          <div className="ideas-entry-tools">
                            <button
                              type="button"
                              className="ghost-button ideas-mini"
                              onClick={() => startEdit(draft)}
                            >
                              编辑
                            </button>
                            <button
                              type="button"
                              className="ghost-button ideas-mini"
                              onClick={() => setDraftToDelete(draft)}
                            >
                              删除
                            </button>
                          </div>
                        </div>
                      </article>
                    ),
                  )}
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
      <ConfirmDialog
        open={itemToDelete !== null}
        title="删除这个事项？"
        description={
          itemToDelete
            ? `「${itemToDelete.title}」连同它的 ${itemToDelete.draft_count} 条想法草稿和图片都会永久删除。`
            : undefined
        }
        confirmLabel="删除"
        danger
        onConfirm={() => void confirmDeleteItem()}
        onClose={() => setItemToDelete(null)}
      />
      <ConfirmDialog
        open={draftToDelete !== null}
        title="删除这条想法草稿？"
        description="文字和图片都会永久删除。"
        confirmLabel="删除"
        danger
        onConfirm={() => void confirmDeleteDraft()}
        onClose={() => setDraftToDelete(null)}
      />
      {lightbox && (
        <div
          className="ideas-lightbox"
          role="dialog"
          aria-modal="true"
          aria-label="图片预览"
          onClick={() => setLightbox(null)}
        >
          <img src={lightbox.url} alt={lightbox.name} />
        </div>
      )}
    </main>
  );
}
