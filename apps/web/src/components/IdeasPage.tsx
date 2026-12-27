import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ClipboardEvent,
} from "react";

import { api, errorText } from "../api";
import { prepareImageForUpload } from "../imageUpload";
import { invalidatePageCache, peekPageCache, storePageCache } from "../pageCache";
import type { IdeaDraft, IdeaItem, IdeaItemDetail } from "../types";
import { ConfirmDialog } from "./ConfirmDialog";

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

function formatSavedAt(value: string | null | undefined): string {
  if (!value) return "";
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

function RemovableImageChip({
  src,
  alt,
  onRemove,
}: {
  src: string;
  alt: string;
  onRemove: () => void;
}) {
  return (
    <div className="ideas-image-chip">
      <img src={src} alt={alt} />
      <button type="button" aria-label={`移除图片 ${alt}`} onClick={onRemove}>
        ×
      </button>
    </div>
  );
}

function LocalImages({
  files,
  onRemove,
}: {
  files: File[];
  onRemove: (index: number) => void;
}) {
  const urls = useObjectUrls(files);
  if (!files.length) return null;
  return (
    <div className="ideas-image-row">
      {files.map((file, index) => (
        <RemovableImageChip
          key={`${file.name}-${file.lastModified}-${index}`}
          src={urls[index]}
          alt={file.name}
          onRemove={() => onRemove(index)}
        />
      ))}
    </div>
  );
}

function ImagePicker({ onFiles }: { onFiles: (files: FileList) => void }) {
  return (
    <label className="ghost-button ideas-file-label">
      添加图片
      <input
        type="file"
        accept="image/*"
        multiple
        className="ideas-file-input"
        onChange={(event) => {
          const files = event.target.files;
          if (files && files.length) onFiles(files);
          event.target.value = "";
        }}
      />
    </label>
  );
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

  const [newTitle, setNewTitle] = useState("");
  const [creating, setCreating] = useState(false);

  const [draftText, setDraftText] = useState("");
  const [draftImages, setDraftImages] = useState<File[]>([]);
  const [savingDraft, setSavingDraft] = useState(false);

  const [editingId, setEditingId] = useState("");
  const [editText, setEditText] = useState("");
  const [editKeep, setEditKeep] = useState<string[]>([]);
  const [editNewImages, setEditNewImages] = useState<File[]>([]);
  const [savingEdit, setSavingEdit] = useState(false);

  const [itemToDelete, setItemToDelete] = useState<IdeaItem | null>(null);
  const [draftToDelete, setDraftToDelete] = useState<IdeaDraft | null>(null);
  // Mirrors of the image lists so concurrent async image preparation reads a
  // fresh count instead of a stale render snapshot.
  const draftImagesRef = useRef<File[]>([]);
  const editImagesRef = useRef<File[]>([]);

  function applyDraftImages(next: File[]) {
    draftImagesRef.current = next;
    setDraftImages(next);
  }

  function applyEditImages(next: File[]) {
    editImagesRef.current = next;
    setEditNewImages(next);
  }

  const loadItems = useCallback(async () => {
    setItemsLoading(true);
    try {
      const response = await api.listIdeaItems();
      storePageCache(ITEMS_CACHE_KEY, response.items);
      setItems(response.items);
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
      setDetail(next);
      setError("");
    } catch (exc) {
      setError(errorText(exc));
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  function openItem(itemId: string) {
    setSelectedId(itemId);
    setDetail(null);
    setEditingId("");
    setDraftText("");
    applyDraftImages([]);
    setNotice("");
    setError("");
    void loadDetail(itemId);
  }

  function backToList() {
    setSelectedId("");
    setDetail(null);
    setEditingId("");
    setError("");
    void loadItems();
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
      setNotice("事项已创建");
      invalidatePageCache("ideas:");
      await loadItems();
      openItem(item.id);
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setCreating(false);
    }
  }

  async function addDraftImages(raw: FileList | File[] | null | undefined) {
    const files = await prepareImages(raw);
    if (!files.length) return;
    const current = draftImagesRef.current;
    const { accepted, dropped } = acceptWithinLimit(current.length, files);
    if (dropped > 0) {
      setError(`${IMAGE_LIMIT_PREFIX}，多出的 ${dropped} 张没有加入`);
    } else {
      setError((previous) =>
        previous.startsWith(IMAGE_LIMIT_PREFIX) ? "" : previous,
      );
    }
    if (accepted.length) applyDraftImages([...current, ...accepted]);
  }

  async function addEditImages(raw: FileList | File[] | null | undefined) {
    const files = await prepareImages(raw);
    if (!files.length) return;
    const current = editImagesRef.current;
    const { accepted, dropped } = acceptWithinLimit(
      editKeep.length + current.length,
      files,
    );
    if (dropped > 0) {
      setError(`${IMAGE_LIMIT_PREFIX}，多出的 ${dropped} 张没有加入`);
    } else {
      setError((previous) =>
        previous.startsWith(IMAGE_LIMIT_PREFIX) ? "" : previous,
      );
    }
    if (accepted.length) applyEditImages([...current, ...accepted]);
  }

  function handleDraftPaste(event: ClipboardEvent<HTMLElement>) {
    const files = event.clipboardData.files;
    if (!files || files.length === 0) return;
    event.preventDefault();
    void addDraftImages(files);
  }

  async function saveDraft() {
    if (!selectedId) return;
    if (!draftText.trim() && draftImages.length === 0) {
      setError("写点文字或加一张图片再保存");
      return;
    }
    setSavingDraft(true);
    try {
      await api.createIdeaDraft(selectedId, draftText, draftImages);
      setDraftText("");
      applyDraftImages([]);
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
    applyEditImages([]);
    setError("");
  }

  async function saveEdit(draft: IdeaDraft) {
    if (!selectedId) return;
    if (!editText.trim() && editKeep.length === 0 && editNewImages.length === 0) {
      setError("想法草稿至少要有文字或一张图片");
      return;
    }
    setSavingEdit(true);
    try {
      await api.updateIdeaDraft(draft.id, {
        content: editText,
        keepImages: editKeep,
        images: editNewImages,
      });
      setEditingId("");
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
      await refreshAll(selectedId);
    } catch (exc) {
      setError(errorText(exc));
    }
  }

  async function toggleStatus() {
    if (!detail) return;
    const nextStatus = detail.status === "open" ? "done" : "open";
    try {
      await api.updateIdeaItem(detail.id, { status: nextStatus });
      setNotice(nextStatus === "done" ? "事项已完成" : "事项已重新打开");
      await refreshAll(detail.id);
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
      setNotice("事项已删除");
      invalidatePageCache("ideas:");
      await loadItems();
    } catch (exc) {
      setError(errorText(exc));
    }
  }

  const selectedItem = detail ?? items.find((item) => item.id === selectedId) ?? null;
  const editImageCount = editKeep.length + editNewImages.length;

  return (
    <main className="knowledge-page ideas-page">
      <header className="settings-header">
        <div>
          <div className="eyebrow">IDEAS</div>
          <h1>想法</h1>
          <p>把当时冒出来的想法随手记在事项下；Agent 在对话里可以随时读取你的想法草稿。</p>
        </div>
        <div className="settings-card-actions">
          <button className="ghost-button" onClick={onClose}>
            返回对话
          </button>
        </div>
      </header>
      <div className="settings-scroll">
        <div className="settings-lane">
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
          {selectedId === "" ? (
            <>
              <section className="settings-card ideas-new-item">
                <input
                  value={newTitle}
                  onChange={(event) => setNewTitle(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                      event.preventDefault();
                      if (!creating) void createItem();
                    }
                  }}
                  placeholder="新建事项：一个有明确主题的项目或事情"
                  aria-label="事项标题"
                  maxLength={200}
                />
                <button
                  className="primary"
                  disabled={creating || !newTitle.trim()}
                  onClick={() => void createItem()}
                >
                  {creating ? "创建中…" : "新建事项"}
                </button>
              </section>
              {itemsLoading && items.length === 0 ? (
                <div className="ideas-empty">正在加载事项…</div>
              ) : items.length === 0 ? (
                <div className="ideas-empty">
                  还没有事项。新建一个事项，开始记下当时的想法。
                </div>
              ) : (
                <div className="ideas-item-list">
                  {items.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`ideas-item-card ${item.status === "done" ? "done" : ""}`}
                      onClick={() => openItem(item.id)}
                    >
                      <span className="ideas-item-title">{item.title}</span>
                      <span className={`ideas-status ${item.status}`}>
                        {statusLabel(item.status)}
                      </span>
                      <span className="ideas-item-meta">
                        {item.draft_count} 条想法草稿 ·{" "}
                        {item.last_draft_at
                          ? `最近记录 ${formatSavedAt(item.last_draft_at)}`
                          : `创建于 ${formatSavedAt(item.created_at)}`}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </>
          ) : (
            <>
              <div className="ideas-detail-head">
                <button className="ghost-button" onClick={backToList}>
                  ← 全部事项
                </button>
                <div className="settings-card-actions">
                  <button className="ghost-button" onClick={() => void toggleStatus()}>
                    {selectedItem?.status === "done" ? "重新打开" : "标记已完成"}
                  </button>
                  <button
                    className="danger-button"
                    onClick={() => {
                      if (selectedItem) setItemToDelete(selectedItem);
                    }}
                  >
                    删除事项
                  </button>
                </div>
              </div>
              <section className="ideas-detail-title">
                <div>
                  <h2>{selectedItem?.title ?? "…"}</h2>
                  {selectedItem && (
                    <span className={`ideas-status ${selectedItem.status}`}>
                      {statusLabel(selectedItem.status)}
                    </span>
                  )}
                </div>
                {selectedItem && (
                  <span className="ideas-item-meta">{selectedItem.draft_count} 条想法草稿</span>
                )}
              </section>
              <section
                className="settings-card ideas-composer"
                onPaste={handleDraftPaste}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  void addDraftImages(event.dataTransfer.files);
                }}
              >
                <textarea
                  value={draftText}
                  onChange={(event) => setDraftText(event.target.value)}
                  onKeyDown={(event) => {
                    if (
                      event.key === "Enter" &&
                      !event.shiftKey &&
                      !event.nativeEvent.isComposing
                    ) {
                      event.preventDefault();
                      if (!savingDraft) void saveDraft();
                    }
                  }}
                  placeholder="现在想到什么？写一条，回车保存（Shift+Enter 换行，可粘贴或拖入图片）"
                  aria-label="记一条想法草稿"
                  rows={3}
                />
                <LocalImages
                  files={draftImages}
                  onRemove={(index) =>
                    applyDraftImages(
                      draftImagesRef.current.filter((_, i) => i !== index),
                    )
                  }
                />
                <div className="ideas-composer-actions">
                  <ImagePicker onFiles={(files) => void addDraftImages(files)} />
                  <span className="ideas-spacer" />
                  <button
                    className="primary"
                    disabled={savingDraft || (!draftText.trim() && draftImages.length === 0)}
                    onClick={() => void saveDraft()}
                  >
                    {savingDraft ? "保存中…" : "保存"}
                  </button>
                </div>
              </section>
              {detailLoading && !detail ? (
                <div className="ideas-empty">正在加载想法草稿…</div>
              ) : detail && detail.drafts.length === 0 ? (
                <div className="ideas-empty">还没有想法草稿。写下第一条想法吧。</div>
              ) : (
                <div className="ideas-draft-list">
                  {(detail?.drafts ?? []).map((draft) => (
                    <article className="ideas-draft" key={draft.id}>
                      {editingId === draft.id ? (
                        <>
                          <textarea
                            value={editText}
                            onChange={(event) => setEditText(event.target.value)}
                            aria-label="编辑想法草稿"
                            rows={3}
                          />
                          {editKeep.length > 0 && (
                            <div className="ideas-image-row">
                              {draft.images
                                .filter((image) => editKeep.includes(image.name))
                                .map((image) => (
                                  <RemovableImageChip
                                    key={image.name}
                                    src={image.url}
                                    alt={image.name}
                                    onRemove={() =>
                                      setEditKeep((current) =>
                                        current.filter((name) => name !== image.name),
                                      )
                                    }
                                  />
                                ))}
                            </div>
                          )}
                          <LocalImages
                            files={editNewImages}
                            onRemove={(index) =>
                              applyEditImages(
                                editImagesRef.current.filter((_, i) => i !== index),
                              )
                            }
                          />
                          <div className="ideas-composer-actions">
                            <ImagePicker onFiles={(files) => void addEditImages(files)} />
                            <span className="ideas-spacer" />
                            <button
                              className="ghost-button"
                              onClick={() => setEditingId("")}
                            >
                              取消
                            </button>
                            <button
                              className="primary"
                              disabled={
                                savingEdit ||
                                editImageCount > MAX_IMAGES ||
                                (!editText.trim() &&
                                  editKeep.length === 0 &&
                                  editNewImages.length === 0)
                              }
                              onClick={() => void saveEdit(draft)}
                            >
                              {savingEdit ? "保存中…" : "保存修改"}
                            </button>
                          </div>
                        </>
                      ) : (
                        <>
                          <header className="ideas-draft-head">
                            <time dateTime={draft.created_at}>
                              保存于 {formatSavedAt(draft.created_at)}
                            </time>
                            {draft.edited ? <span className="ideas-edited">已编辑</span> : null}
                            <span className="ideas-spacer" />
                            <button
                              className="ghost-button ideas-mini"
                              onClick={() => startEdit(draft)}
                            >
                              编辑
                            </button>
                            <button
                              className="ghost-button ideas-mini"
                              onClick={() => setDraftToDelete(draft)}
                            >
                              删除
                            </button>
                          </header>
                          {draft.content ? (
                            <p className="ideas-draft-text">{draft.content}</p>
                          ) : null}
                          {draft.images.length > 0 && (
                            <div className="ideas-image-row">
                              {draft.images.map((image) => (
                                <a
                                  key={image.name}
                                  className="ideas-image-chip"
                                  href={image.url}
                                  target="_blank"
                                  rel="noreferrer"
                                >
                                  <img
                                    src={image.url}
                                    alt={`想法草稿图片 ${image.name}`}
                                    loading="lazy"
                                  />
                                </a>
                              ))}
                            </div>
                          )}
                        </>
                      )}
                    </article>
                  ))}
                </div>
              )}
            </>
          )}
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
    </main>
  );
}
