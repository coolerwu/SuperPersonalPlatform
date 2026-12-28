import {
  useEffect,
  useRef,
  useState,
  type ClipboardEvent,
  type DragEvent,
  type ReactNode,
} from "react";

import { voiceClock } from "../voiceInput";
import { Markdown } from "./Markdown";
import {
  IdeasMarkdownInput,
  type IdeasMarkdownInputHandle,
} from "./IdeasMarkdownInput";
import { mergeVoiceText, type MarkdownSyntaxOp } from "./ideasEditorOps";
import { useIdeasVoice } from "./useIdeasVoice";

export type ComposerImage = {
  key: string;
  name: string;
  previewUrl: string;
};

type Props = {
  kind: "new" | "edit";
  value: string;
  onChange: (value: string) => void;
  images: ComposerImage[];
  onAddImages: (files: FileList | File[]) => void;
  onRemoveImage: (key: string) => void;
  onSave: () => void;
  onCancel?: () => void;
  saving: boolean;
  placeholder: string;
  ariaLabel: string;
  asrEnabled: boolean;
  submitLabel: string;
};

const TOOLBAR: { op: MarkdownSyntaxOp; label: ReactNode; title: string }[] = [
  { op: "heading", label: "H", title: "标题" },
  { op: "bold", label: <b>B</b>, title: "加粗" },
  { op: "italic", label: <i>I</i>, title: "斜体" },
  { op: "list", label: "列表", title: "无序列表" },
  { op: "todo", label: "待办", title: "待办事项" },
  { op: "code", label: "代码", title: "行内代码 / 代码块" },
  { op: "quote", label: "引用", title: "引用" },
  { op: "link", label: "链接", title: "链接" },
];

function MicIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="14"
      height="14"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0" />
      <path d="M12 18v3" />
    </svg>
  );
}

export function IdeasComposer({
  kind,
  value,
  onChange,
  images,
  onAddImages,
  onRemoveImage,
  onSave,
  onCancel,
  saving,
  placeholder,
  ariaLabel,
  asrEnabled,
  submitLabel,
}: Props) {
  const [preview, setPreview] = useState(false);
  const [focusEndTick, setFocusEndTick] = useState(0);
  const inputRef = useRef<IdeasMarkdownInputHandle | null>(null);
  const valueRef = useRef(value);
  valueRef.current = value;

  const voice = useIdeasVoice({
    enabled: asrEnabled,
    onTranscribed: (text) => {
      onChange(mergeVoiceText(valueRef.current, text));
      setFocusEndTick((tick) => tick + 1);
    },
  });

  const busy = voice.status !== "idle";
  const canSave = !saving && !busy && (value.trim().length > 0 || images.length > 0);

  function save() {
    if (!canSave) return;
    onSave();
  }

  // Keep the save / cancel shortcuts alive while the editor is swapped for
  // the preview pane.
  const saveRef = useRef(save);
  saveRef.current = save;
  const cancelRef = useRef(onCancel);
  cancelRef.current = onCancel;
  useEffect(() => {
    if (!preview) return;
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
        event.preventDefault();
        saveRef.current();
      } else if (event.key === "Escape" && cancelRef.current) {
        event.preventDefault();
        cancelRef.current();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [preview]);

  const voiceLabel =
    voice.status === "recording"
      ? "停止录音并转写"
      : voice.status === "transcribing"
        ? "正在转写"
        : "语音转文字";
  const voiceText =
    voice.status === "recording"
      ? "停止并转写"
      : voice.status === "transcribing"
        ? "转写中…"
        : "语音";

  function handlePaste(event: ClipboardEvent<HTMLElement>) {
    const files = event.clipboardData.files;
    if (!files || files.length === 0) return;
    event.preventDefault();
    onAddImages(files);
  }

  function handleDrop(event: DragEvent<HTMLElement>) {
    event.preventDefault();
    if (event.dataTransfer.files.length) onAddImages(event.dataTransfer.files);
  }

  function togglePreview() {
    setPreview((current) => {
      if (current) setFocusEndTick((tick) => tick + 1);
      return !current;
    });
  }

  return (
    <section
      className={`ideas-composer ${preview ? "is-preview" : ""}`}
      data-composer={kind}
      onPaste={handlePaste}
      onDragOver={(event) => event.preventDefault()}
      onDrop={handleDrop}
    >
      <div className="ideas-toolbar">
        {!preview &&
          TOOLBAR.map((item) => (
            <button
              key={item.op}
              type="button"
              className="ideas-tool-btn"
              aria-label={item.title}
              title={item.title}
              onClick={() => inputRef.current?.insertSyntax(item.op)}
            >
              {item.label}
            </button>
          ))}
        <span className="ideas-spacer" />
        <button
          type="button"
          className={`ideas-tool-btn ${preview ? "active" : ""}`}
          onClick={togglePreview}
        >
          {preview ? "继续编辑" : "预览"}
        </button>
      </div>
      {preview ? (
        <div className="ideas-preview markdown">
          {value.trim() ? (
            <Markdown content={value} />
          ) : (
            <p className="ideas-preview-empty">（还没有内容）</p>
          )}
        </div>
      ) : (
        <div className="ideas-editor">
          <IdeasMarkdownInput
            ref={inputRef}
            value={value}
            onChange={onChange}
            onSubmitShortcut={save}
            onEscape={kind === "edit" ? onCancel : undefined}
            placeholder={placeholder}
            ariaLabel={ariaLabel}
            focusEndTick={focusEndTick}
          />
        </div>
      )}
      {images.length > 0 && (
        <div className="ideas-image-row">
          {images.map((image) => (
            <div className="ideas-image-chip" key={image.key}>
              <img src={image.previewUrl} alt={image.name} />
              <button
                type="button"
                aria-label={`移除图片 ${image.name}`}
                onClick={() => onRemoveImage(image.key)}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}
      {voice.status === "recording" && (
        <div className="ideas-voice-bar">
          <span className="ideas-voice-dot" aria-hidden="true" />
          <span className="ideas-voice-wave" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
            <i />
          </span>
          <span className="ideas-voice-time">
            {voiceClock(voice.seconds)} / 2:00
          </span>
          <span className="ideas-voice-hint">
            正在录音，再点一次停止并转写
          </span>
        </div>
      )}
      {voice.status === "transcribing" && (
        <div className="ideas-voice-bar" role="status">
          <span className="ideas-voice-spinner" aria-hidden="true" />
          <span>{voice.notice || "正在转写…"}</span>
        </div>
      )}
      <div className="ideas-composer-actions">
        <label className="ghost-button ideas-file-label">
          添加图片
          <input
            type="file"
            accept="image/*"
            multiple
            className="ideas-file-input"
            aria-label="添加图片"
            onChange={(event) => {
              const files = event.target.files;
              if (files && files.length) onAddImages(files);
              event.target.value = "";
            }}
          />
        </label>
        {asrEnabled && (
          <button
            type="button"
            className={`ghost-button ideas-voice-btn ${
              voice.status === "recording" ? "recording" : ""
            }`}
            aria-label={voiceLabel}
            title={voiceLabel}
            disabled={voice.status === "starting" || voice.status === "transcribing"}
            onClick={voice.toggle}
          >
            <MicIcon />
            <span>{voiceText}</span>
          </button>
        )}
        <span className="ideas-spacer" />
        {voice.status === "idle" && voice.notice && (
          <span className="ideas-voice-notice" role="status">
            {voice.notice}
          </span>
        )}
        <span className="ideas-kbd-hint">⌘/Ctrl + Enter 保存</span>
        {onCancel && (
          <button type="button" className="ghost-button ideas-mini" onClick={onCancel}>
            取消
          </button>
        )}
        <button
          type="button"
          className="primary ideas-mini"
          disabled={!canSave}
          onClick={save}
        >
          {saving ? "保存中…" : submitLabel}
        </button>
      </div>
    </section>
  );
}
