import {
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { api, errorText } from "../api";
import {
  VOICE_MAX_SECONDS,
  VOICE_MESSAGES,
  VOICE_MIME_CANDIDATES,
  voiceClock,
} from "../voiceInput";
import type {
  Attachment,
  ContextUsage,
  FrozenLive,
  LiveRound,
  LiveSubagent,
  LiveTask,
  MessageArtifact,
  QueuedInfo,
  SessionTarget,
  SubagentHistory,
  TranscriptMessage,
} from "../types";
import {
  filterSlashCommands,
  formatBytes,
  isImageName,
  slashCommandQuery,
} from "../messageContent";
import { prepareImageForUpload } from "../imageUpload";
import { describeApiError } from "../errors";
import { useAutoFollow } from "../useAutoFollow";
import { useThrottledText } from "../useThrottledText";
import { MessageList } from "./MessageList";
import { SelectionQuote } from "./SelectionQuote";
import { SessionTaskPanel } from "./SessionTaskPanel";

type ChatPanelProps = {
  messages: TranscriptMessage[];
  queuedMessages: TranscriptMessage[];
  queuedInfo: Record<string, QueuedInfo>;
  cancellingQueued: Record<string, true>;
  onCancelQueued: (messageId: string) => void;
  loading: boolean;
  loadError: string;
  onReload: () => void;
  streamText: string;
  rounds: LiveRound[];
  subagents: Record<string, LiveSubagent>;
  canLoadEarlier: boolean;
  loadingEarlier: boolean;
  onLoadEarlier: () => void;
  tasks: Record<string, LiveTask>;
  historySubagents: Record<string, SubagentHistory>;
  contextUsage: ContextUsage;
  onRequestSubagents: () => void;
  onStopTask: (taskId: string) => void;
  liveArtifacts: MessageArtifact[];
  frozen: FrozenLive | null;
  sending: boolean;
  tracking: boolean;
  pendingSend: boolean;
  /** Automatic entry: routing runs inside the composer card as its own state. */
  routing?: boolean;
  onCancelRouting?: () => void;
  /** New-session entry: auto-route switch shown above the composer card. */
  autoRoute?: boolean;
  onToggleAutoRoute?: () => void;
  error: string;
  notice: string;
  commandReply: { command: string; text: string } | null;
  claudeCommands: string[];
  draft: string;
  quote: string;
  attachments: Attachment[];
  canSend: boolean;
  agentId: string;
  agentName: string;
  channelType: string;
  channelName: string;
  focusSignal: number;
  focusMessageId: string;
  focusMessageNonce: number;
  onDraftChange: (key: string, value: string) => void;
  onDraftAppend: (target: SessionTarget, text: string) => void;
  onClearQuote: () => void;
  onAddAttachment: (file: Attachment) => void;
  onRemoveAttachment: (path: string) => void;
  onSend: (
    target: SessionTarget,
    attachments: Attachment[],
    textOverride?: string,
  ) => Promise<boolean>;
  onVoiceSend: (
    target: SessionTarget,
    attachments: Attachment[],
    text: string,
  ) => Promise<boolean>;
  onVoiceCancelled: () => void;
  onCancel: () => void;
  onQuote: (text: string) => void;
  sessionId: string;
  draftKey: string;
  /** Automatic entry: no transcript history, no slash commands, custom hero. */
  autoEntry?: boolean;
  hero?: ReactNode;
  viaBanner?: string;
  composerExtras?: ReactNode;
  placeholder?: string;
};

type UploadItem = {
  id: string;
  name: string;
  size: number;
  percent: number;
  previewUrl?: string;
};


const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;

function StopButton(props: {
  onClick?: () => void;
  label: string;
  title: string;
}) {
  return (
    <button
      className="composer-send-button stop"
      type="button"
      onClick={props.onClick}
      aria-label={props.label}
      title={props.title}
    >
      <svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor" aria-hidden="true">
        <rect x="6" y="6" width="12" height="12" rx="2" />
      </svg>
    </button>
  );
}

export function ChatPanel(props: ChatPanelProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const contentRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const { atBottom, follow, pauseFollow } = useAutoFollow(scrollRef, contentRef);
  const onQuoteRef = useRef(props.onQuote);
  onQuoteRef.current = props.onQuote;
  const onReloadRef = useRef(props.onReload);
  onReloadRef.current = props.onReload;
  const onDraftChangeRef = useRef(props.onDraftChange);
  onDraftChangeRef.current = props.onDraftChange;
  const onDraftAppendRef = useRef(props.onDraftAppend);
  onDraftAppendRef.current = props.onDraftAppend;
  const onVoiceSendRef = useRef(props.onVoiceSend);
  onVoiceSendRef.current = props.onVoiceSend;
  const onVoiceCancelledRef = useRef(props.onVoiceCancelled);
  onVoiceCancelledRef.current = props.onVoiceCancelled;
  const attachmentsRef = useRef(props.attachments);
  attachmentsRef.current = props.attachments;
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const toolsRef = useRef<HTMLDivElement | null>(null);
  const uploadSeqRef = useRef(0);
  const [expanded, setExpanded] = useState(false);
  const expandedRef = useRef(false);
  expandedRef.current = expanded;
  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [attachError, setAttachError] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [commandIndex, setCommandIndex] = useState(0);
  const [commandMenuDismissed, setCommandMenuDismissed] = useState(false);
  const throttledStreamText = useThrottledText(props.streamText);
  // Only the newest round still streams; earlier rounds are complete, so
  // throttling the tail keeps Markdown re-renders bounded. Rounds only ever
  // grow (append a round, append tools), so length + per-round tool counts +
  // the throttled tail text cover everything the trace can display; depending
  // on the raw rounds array instead would rebuild it on every token.
  const lastReasoning = props.rounds.length
    ? props.rounds[props.rounds.length - 1].reasoning
    : "";
  const throttledReasoning = useThrottledText(lastReasoning);
  const roundsShape = props.rounds
    .map((round) => round.tools.length)
    .join(",");
  const liveRounds = useMemo(() => {
    if (props.rounds.length === 0) return props.rounds;
    // A new round resets the tail text before the throttle hook's effect
    // runs; never show the previous round's text under the new one.
    const reasoning = lastReasoning.startsWith(throttledReasoning)
      ? throttledReasoning
      : lastReasoning;
    const tail = {
      ...props.rounds[props.rounds.length - 1],
      reasoning,
    };
    return [...props.rounds.slice(0, -1), tail];
  }, [props.rounds.length, roundsShape, throttledReasoning]);
  const [asrEnabled, setAsrEnabled] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState<
    "idle" | "starting" | "recording" | "transcribing"
  >("idle");
  const [voiceSeconds, setVoiceSeconds] = useState(0);
  const [voiceNotice, setVoiceNotice] = useState("");
  const recorderRef = useRef<MediaRecorder | null>(null);
  const voiceStreamRef = useRef<MediaStream | null>(null);
  const voiceChunksRef = useRef<Blob[]>([]);
  const voiceTimerRef = useRef<number | null>(null);
  const voiceStartedAtRef = useRef(0);
  const voiceLimitRef = useRef(false);
  const voiceActionRef = useRef<"draft" | "send">("draft");
  // The conversation recording started in; switching chats must not re-route
  // the transcript, even after this panel unmounts.
  const voiceTargetRef = useRef<SessionTarget>({
    agentId: props.agentId,
    sessionId: props.sessionId,
  });
  const mountedRef = useRef(true);
  const waveformRef = useRef<HTMLCanvasElement | null>(null);
  const voiceAnalyserRef = useRef<AnalyserNode | null>(null);
  const voiceAudioContextRef = useRef<AudioContext | null>(null);
  const voiceStatusRef = useRef(voiceStatus);
  voiceStatusRef.current = voiceStatus;

  const uploading = uploads.length > 0;
  const commandQuery = slashCommandQuery(props.draft);
  const commandMatches =
    props.autoEntry || commandQuery === null
      ? []
      : filterSlashCommands(commandQuery, props.claudeCommands);
  const commandMenuOpen = commandMatches.length > 0 && !commandMenuDismissed;
  const activeCommandIndex =
    commandMatches.length > 0 ? Math.min(commandIndex, commandMatches.length - 1) : -1;
  const selectedCommand =
    activeCommandIndex >= 0 ? commandMatches[activeCommandIndex] : null;

  useEffect(() => {
    setCommandIndex(0);
  }, [commandQuery]);

  useEffect(() => {
    if (commandMenuOpen) setMenuOpen(false);
  }, [commandMenuOpen]);

  useEffect(() => {
    if (props.focusSignal > 0) textareaRef.current?.focus();
  }, [props.focusSignal]);

  useEffect(() => {
    let active = true;
    void api
      .getAsrConfig()
      .then((config) => {
        if (active) setAsrEnabled(config.enabled);
      })
      .catch(() => {
        if (active) setAsrEnabled(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (voiceTimerRef.current !== null) {
        window.clearInterval(voiceTimerRef.current);
        voiceTimerRef.current = null;
      }
      const recorder = recorderRef.current;
      if (recorder && recorder.state !== "inactive") {
        recorder.onstop = null;
        recorder.stop();
        // The composer is gone, so the tip must come from the app shell.
        onVoiceCancelledRef.current();
      }
      voiceStreamRef.current?.getTracks().forEach((track) => track.stop());
      voiceStreamRef.current = null;
      recorderRef.current = null;
      voiceChunksRef.current = [];
      voiceAnalyserRef.current = null;
      const audioContext = voiceAudioContextRef.current;
      voiceAudioContextRef.current = null;
      if (audioContext) void audioContext.close();
    };
  }, []);

  useEffect(() => {
    if (!voiceNotice || voiceStatus !== "idle") return;
    const timer = window.setTimeout(() => setVoiceNotice(""), 3200);
    return () => window.clearTimeout(timer);
  }, [voiceNotice, voiceStatus]);

  useEffect(() => {
    if (voiceStatus !== "recording") return;
    const canvas = waveformRef.current;
    const analyser = voiceAnalyserRef.current;
    if (!canvas || !analyser) return;
    const context = canvas.getContext("2d");
    if (!context) return;
    const data = new Uint8Array(analyser.fftSize);
    const accent = getComputedStyle(canvas).color || "#5b4bf0";
    let frame = 0;
    const render = () => {
      const dpr = window.devicePixelRatio || 1;
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (width === 0 || height === 0) {
        frame = window.requestAnimationFrame(render);
        return;
      }
      if (
        canvas.width !== Math.round(width * dpr) ||
        canvas.height !== Math.round(height * dpr)
      ) {
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
      }
      context.setTransform(dpr, 0, 0, dpr, 0, 0);
      context.clearRect(0, 0, width, height);
      const middle = height / 2;
      context.strokeStyle = "rgba(122, 108, 255, 0.18)";
      context.lineWidth = 1;
      context.beginPath();
      context.moveTo(0, middle);
      context.lineTo(width, middle);
      context.stroke();
      analyser.getByteTimeDomainData(data);
      context.strokeStyle = accent;
      context.lineWidth = 2;
      context.lineJoin = "round";
      context.lineCap = "round";
      context.beginPath();
      for (let x = 0; x <= width; x += 2) {
        const index = Math.min(
          data.length - 1,
          Math.floor((x / width) * data.length),
        );
        const value = (data[index] - 128) / 128;
        const y = middle + value * (height * 0.42);
        if (x === 0) context.moveTo(x, y);
        else context.lineTo(x, y);
      }
      context.stroke();
      frame = window.requestAnimationFrame(render);
    };
    render();
    return () => window.cancelAnimationFrame(frame);
  }, [voiceStatus]);

  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!toolsRef.current?.contains(event.target as Node)) setMenuOpen(false);
    };
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [menuOpen]);

  const syncHeight = useCallback((allowExpand: boolean) => {
    const element = textareaRef.current;
    if (!element) return;
    element.style.height = "auto";
    const height = Math.min(element.scrollHeight, 220);
    element.style.height = `${height}px`;
    if (!allowExpand) return;
    const hasContent = element.value.trim().length > 0;
    // Expanding changes the textarea's width, which changes how the text
    // wraps. Once expanded, keep that layout until the draft is cleared so a
    // boundary-length draft cannot flip between narrow/wide every keystroke.
    if (hasContent && element.scrollHeight > 50 && !expandedRef.current) {
      setExpanded(true);
    } else if (!hasContent && expandedRef.current) {
      setExpanded(false);
    }
  }, []);

  useLayoutEffect(() => {
    syncHeight(true);
  }, [props.draft, expanded, syncHeight]);

  useEffect(() => {
    const element = textareaRef.current;
    if (!element) return;
    const onInput = () => syncHeight(false);
    const onCompositionUpdate = () => syncHeight(false);
    const onCompositionEnd = () => syncHeight(true);
    const onResize = () => syncHeight(true);
    element.addEventListener("input", onInput);
    element.addEventListener("compositionupdate", onCompositionUpdate);
    element.addEventListener("compositionend", onCompositionEnd);
    window.addEventListener("resize", onResize);
    return () => {
      element.removeEventListener("input", onInput);
      element.removeEventListener("compositionupdate", onCompositionUpdate);
      element.removeEventListener("compositionend", onCompositionEnd);
      window.removeEventListener("resize", onResize);
    };
  }, [syncHeight]);

  function jumpToBottom() {
    follow();
  }

  const canSubmit =
    props.canSend &&
    !props.pendingSend &&
    !props.routing &&
    voiceStatus !== "recording" &&
    voiceStatus !== "transcribing" &&
    (props.draft.trim().length > 0 ||
      props.attachments.length > 0 ||
      props.quote.trim().length > 0);

  async function submit() {
    if (!canSubmit) return;
    // Sending always follows the newest message, even if the user had scrolled up.
    follow();
    const sent = await props.onSend(
      { agentId: props.agentId, sessionId: props.sessionId },
      props.attachments,
    );
    if (sent) {
      setAttachError("");
    }
  }

  async function uploadFiles(files: FileList | null) {
    if (props.routing) return;
    if (!files || files.length === 0) return;
    setAttachError("");
    for (const original of Array.from(files)) {
      const file = await prepareImageForUpload(original);
      if (file.size > MAX_ATTACHMENT_BYTES) {
        setAttachError(`${file.name} 超过 10 MB，未上传`);
        continue;
      }
      const id = `upload-${(uploadSeqRef.current += 1)}`;
      const previewUrl = file.type.startsWith("image/")
        ? URL.createObjectURL(file)
        : undefined;
      setUploads((current) => [
        ...current,
        { id, name: file.name, size: file.size, percent: 0, previewUrl },
      ]);
      try {
        const uploaded = await api.uploadAttachment(props.agentId, file, (percent) => {
          setUploads((current) =>
            current.map((item) => (item.id === id ? { ...item, percent } : item)),
          );
        });
        props.onAddAttachment(uploaded);
      } catch (exc) {
        setAttachError(describeApiError(exc));
      } finally {
        setUploads((current) => current.filter((item) => item.id !== id));
        if (previewUrl) URL.revokeObjectURL(previewUrl);
      }
    }
  }

  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const files = event.clipboardData?.files;
    if (!files || files.length === 0) return;
    event.preventDefault();
    void uploadFiles(files);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    if (event.dataTransfer.files.length === 0) return;
    event.preventDefault();
    void uploadFiles(event.dataTransfer.files);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (commandMenuOpen) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const delta = event.key === "ArrowDown" ? 1 : -1;
        setCommandIndex(
          (current) =>
            (current + delta + commandMatches.length) % commandMatches.length,
        );
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        setCommandMenuDismissed(true);
        return;
      }
      if (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey)) {
        if (event.nativeEvent.isComposing) return;
        const picked = selectedCommand;
        if (picked) {
          const exact = picked.command === props.draft.trim().toLowerCase();
          if (event.key === "Tab" || !exact) {
            event.preventDefault();
            applyCommand(picked.command);
            return;
          }
          // Enter on the exact command sends it instead of only filling it.
          setCommandMenuDismissed(true);
        }
      }
    }
    if (event.key !== "Enter" || event.shiftKey) return;
    if (event.nativeEvent.isComposing) return;
    event.preventDefault();
    void submit();
  }

  function applyCommand(command: string) {
    props.onDraftChange(props.draftKey, command);
    setCommandMenuDismissed(true);
    textareaRef.current?.focus();
  }

  const quoteFromMessage = useCallback((text: string) => {
    onQuoteRef.current(text);
    textareaRef.current?.focus();
  }, []);

  const applySuggestion = useCallback((text: string) => {
    onDraftChangeRef.current(props.draftKey, text);
    textareaRef.current?.focus();
  }, [props.draftKey]);

  const reloadSession = useCallback(() => onReloadRef.current(), []);

  function releaseVoiceStream() {
    if (voiceTimerRef.current !== null) {
      window.clearInterval(voiceTimerRef.current);
      voiceTimerRef.current = null;
    }
    voiceStreamRef.current?.getTracks().forEach((track) => track.stop());
    voiceStreamRef.current = null;
    recorderRef.current = null;
    voiceAnalyserRef.current = null;
    const audioContext = voiceAudioContextRef.current;
    voiceAudioContextRef.current = null;
    if (audioContext) void audioContext.close();
  }

  async function finishVoiceRecording(mimeType: string) {
    const chunks = voiceChunksRef.current;
    voiceChunksRef.current = [];
    releaseVoiceStream();
    const seconds = (Date.now() - voiceStartedAtRef.current) / 1000;
    if (seconds < 0.5) {
      setVoiceStatus("idle");
      setVoiceNotice(VOICE_MESSAGES.tooShort);
      return;
    }
    const type = mimeType || "audio/webm";
    const extension = type.includes("mp4")
      ? "mp4"
      : type.includes("ogg")
        ? "ogg"
        : "webm";
    const file = new File(chunks, `recording.${extension}`, { type });
    setVoiceStatus("transcribing");
    setVoiceNotice(
      voiceLimitRef.current
        ? VOICE_MESSAGES.limitTranscribing
        : VOICE_MESSAGES.transcribing,
    );
    try {
      const result = await api.transcribeAudio(file);
      const text = result.text.trim();
      if (!text) {
        setVoiceNotice(VOICE_MESSAGES.emptyResult);
        return;
      }
      const target = voiceTargetRef.current;
      if (voiceActionRef.current === "send") {
        const sent = await onVoiceSendRef.current(
          target,
          attachmentsRef.current,
          text,
        );
        if (sent) {
          setVoiceNotice("");
        } else {
          textareaRef.current?.focus();
          setVoiceNotice("已转写，但没能发送，内容已放回发起会话的输入框");
        }
      } else {
        onDraftAppendRef.current(target, text);
        textareaRef.current?.focus();
        setVoiceNotice(
          voiceLimitRef.current ? VOICE_MESSAGES.limitAppended : "",
        );
      }
    } catch (exc) {
      setVoiceNotice(errorText(exc));
    } finally {
      voiceLimitRef.current = false;
      setVoiceStatus("idle");
    }
  }

  function stopVoiceRecording(action: "draft" | "send" | "limit") {    const recorder = recorderRef.current;
    if (!recorder || recorder.state === "inactive") return;
    if (action === "limit") {
      voiceLimitRef.current = true;
      voiceActionRef.current = "draft";
      setVoiceNotice(VOICE_MESSAGES.limitTranscribing);
    } else {
      voiceActionRef.current = action;
    }
    recorder.stop();
  }

  function cancelVoiceRecording() {
    const recorder = recorderRef.current;
    if (recorder) {
      recorder.ondataavailable = null;
      recorder.onstop = null;
      if (recorder.state !== "inactive") recorder.stop();
    }
    voiceChunksRef.current = [];
    releaseVoiceStream();
    setVoiceStatus("idle");
    setVoiceNotice("");
  }

  async function startVoiceRecording() {
    if (voiceStatusRef.current !== "idle" || !props.canSend) return;
    if (
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setVoiceNotice(VOICE_MESSAGES.unsupported);
      return;
    }
    setVoiceNotice("");
    voiceLimitRef.current = false;
    voiceActionRef.current = "draft";
    voiceTargetRef.current = {
      agentId: props.agentId,
      sessionId: props.sessionId,
    };
    voiceStatusRef.current = "starting";
    setVoiceStatus("starting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
      if (!mountedRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      try {
        const AudioCtor =
          window.AudioContext ??
          (window as unknown as { webkitAudioContext?: typeof AudioContext })
            .webkitAudioContext;
        if (AudioCtor) {
          const context = new AudioCtor();
          const analyser = context.createAnalyser();
          analyser.fftSize = 2048;
          analyser.smoothingTimeConstant = 0.8;
          context.createMediaStreamSource(stream).connect(analyser);
          voiceAudioContextRef.current = context;
          voiceAnalyserRef.current = analyser;
          void context.resume();
        }
      } catch {
        // The waveform is cosmetic; recording still works without it.
      }
      const mimeType =
        VOICE_MIME_CANDIDATES.find((item) => MediaRecorder.isTypeSupported(item)) ??
        "";
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
      voiceChunksRef.current = [];
      voiceStreamRef.current = stream;
      recorderRef.current = recorder;
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) voiceChunksRef.current.push(event.data);
      };
      recorder.onstop = () => {
        void finishVoiceRecording(recorder.mimeType || mimeType);
      };
      voiceStartedAtRef.current = Date.now();
      setVoiceSeconds(0);
      setVoiceStatus("recording");
      recorder.start(1000);
      voiceTimerRef.current = window.setInterval(() => {
        const seconds = Math.floor(
          (Date.now() - voiceStartedAtRef.current) / 1000,
        );
        setVoiceSeconds(seconds);
        if (seconds >= VOICE_MAX_SECONDS) stopVoiceRecording("limit");
      }, 500);
    } catch {
      releaseVoiceStream();
      setVoiceStatus("idle");
      setVoiceNotice(VOICE_MESSAGES.microphoneDenied);
    }
  }

  return (
    <section className={props.autoEntry ? "chat-panel auto-entry-panel" : "chat-panel"}>
      <div className="message-scroll" ref={scrollRef}>
        <div className="message-flow" ref={contentRef}>
          {props.autoEntry ? (
            props.hero
          ) : (
            <>
              {props.viaBanner && (
                <div className="via-banner" role="status">
                  {props.viaBanner}
                </div>
              )}
              <MessageList
                messages={props.messages}
                queuedMessages={props.queuedMessages}
                queuedInfo={props.queuedInfo}
                cancellingQueued={props.cancellingQueued}
                onCancelQueued={props.onCancelQueued}
                loading={props.loading}
                loadError={props.loadError}
                onReload={reloadSession}
                onUseSuggestion={applySuggestion}
                streamText={throttledStreamText}
                rounds={liveRounds}
                subagents={props.subagents}
                canLoadEarlier={props.canLoadEarlier}
                loadingEarlier={props.loadingEarlier}
                onLoadEarlier={props.onLoadEarlier}
                historySubagents={props.historySubagents}
                onRequestSubagents={props.onRequestSubagents}
                liveArtifacts={props.liveArtifacts}
                frozen={props.frozen}
                sending={props.sending}
                tracking={props.tracking}
                error={props.error}
                commandReply={props.commandReply}
                agentId={props.agentId}
                agentName={props.agentName}
                onQuote={quoteFromMessage}
                scrollRef={scrollRef}
                pauseFollow={pauseFollow}
                focusMessageId={props.focusMessageId}
                focusMessageNonce={props.focusMessageNonce}
              />
            </>
          )}
        </div>
      </div>

      {!props.autoEntry && (
        <SelectionQuote scrollRef={scrollRef} onQuote={quoteFromMessage} />
      )}

      <div className="composer">
        {!atBottom && (props.sending || props.streamText) && (
          <button
            type="button"
            className="scroll-bottom-button"
            onClick={jumpToBottom}
            aria-label="回到最新消息"
            title="回到最新消息"
          >
            <span aria-hidden="true">↓</span>
            <span>回到最新</span>
          </button>
        )}
        {props.contextUsage &&
          typeof props.contextUsage.percentage === "number" && (
            <div
              className="context-usage"
              role="status"
              title={
                typeof props.contextUsage.totalTokens === "number" &&
                typeof props.contextUsage.maxTokens === "number"
                  ? `${props.contextUsage.totalTokens} / ${props.contextUsage.maxTokens} tokens${
                      props.contextUsage.model ? ` · ${props.contextUsage.model}` : ""
                    }`
                  : props.contextUsage.model ?? ""
              }
            >
              上下文已用 {Math.round(props.contextUsage.percentage)}%
            </div>
          )}
        <SessionTaskPanel tasks={props.tasks} onStop={props.onStopTask} />
        {props.notice && (
          <div className="composer-notice" role="status">
            {props.notice}
          </div>
        )}
        {props.channelType === "wechat" && (
          <div className="composer-channel-hint" role="note" title={props.channelName}>
            微信会话 · 网页里发送的消息不会发回微信
          </div>
        )}
        {props.quote && (
          <div className="composer-quote" role="note" aria-label="引用内容">
            <span className="composer-quote-label" aria-hidden="true">
              引用
            </span>
            <div className="composer-quote-text">{props.quote}</div>
            <button
              type="button"
              className="composer-quote-remove"
              aria-label="取消引用"
              title="取消引用"
              onClick={props.onClearQuote}
            >
              ×
            </button>
          </div>
        )}
        {asrEnabled && voiceStatus === "idle" && voiceNotice && (
          <div className="composer-voice-tip" role="status">
            {voiceNotice}
          </div>
        )}
        {props.autoEntry && props.onToggleAutoRoute && (
          <div className="composer-auto-route">
            <button
              type="button"
              role="switch"
              aria-checked={Boolean(props.autoRoute)}
              aria-label="自动路由"
              className={`auto-route-switch ${props.autoRoute ? "on" : ""}`}
              disabled={props.routing}
              onClick={props.onToggleAutoRoute}
              title={
                props.autoRoute
                  ? "自动路由开启：自动归到相关会话或新开一条；点击关闭"
                  : "自动路由关闭：直接新建一条会话；点击开启"
              }
            >
              <span className="auto-route-track" aria-hidden="true">
                <span className="auto-route-thumb" />
              </span>
              <span>自动路由</span>
            </button>
            <span className="auto-route-hint">
              {props.autoRoute
                ? "自动归到相关会话或新开一条"
                : "直接新建一条会话，不经过路由"}
            </span>
          </div>
        )}
        <div
          className={`composer-card ${expanded ? "expanded" : ""} ${
            props.attachments.length > 0 || uploading || attachError ? "has-files" : ""
          } ${voiceStatus === "recording" ? "recording" : ""} ${
            voiceStatus === "transcribing" ? "transcribing" : ""
          } ${props.routing ? "routing" : ""}`}
          onDrop={handleDrop}
          onDragOver={(event) => event.preventDefault()}
        >
          {commandMenuOpen && (
            <div
              className="composer-commands"
              id="composer-command-list"
              role="listbox"
              aria-label="可用命令"
            >
              <div className="composer-commands-head">输入 / 选择命令</div>
              {commandMatches.map((item, index) => (
                <button
                  key={item.command}
                  type="button"
                  role="option"
                  aria-selected={index === activeCommandIndex}
                  className={`composer-command ${index === activeCommandIndex ? "active" : ""}`}
                  onMouseDown={(event) => event.preventDefault()}
                  onMouseMove={() => setCommandIndex(index)}
                  onClick={() => applyCommand(item.command)}
                >
                  <span className="composer-command-name">{item.command}</span>
                  <span className="composer-command-label">{item.label}</span>
                  <span className="composer-command-desc">{item.description}</span>
                </button>
              ))}
              <div className="composer-commands-hint">
                ↑↓ 选择 · Enter/Tab 填入 · Esc 关闭
              </div>
            </div>
          )}
          {props.routing ? (
            <div className="composer-routing-status" role="status">
              <span className="composer-routing-glyph" aria-hidden="true">
                ✦
              </span>
              <span>正在判断去向…</span>
            </div>
          ) : (
            <div className="composer-tools" ref={toolsRef}>
              <button
                type="button"
                className={`composer-plus ${menuOpen ? "active" : ""}`}
                aria-label="添加附件"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                title="添加附件"
                onClick={() => {
                  setCommandMenuDismissed(true);
                  setMenuOpen((current) => !current);
                }}
              >
                <svg
                  viewBox="0 0 24 24"
                  width="16"
                  height="16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  <path d="M12 5v14M5 12h14" />
                </svg>
              </button>
              {menuOpen && (
                <div className="composer-menu" role="menu">
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      fileInputRef.current?.click();
                    }}
                  >
                    <span className="composer-menu-icon" aria-hidden="true">
                      <svg
                        viewBox="0 0 24 24"
                        width="15"
                        height="15"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.7"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      >
                        <path d="M21 11.5 12.5 20a5.5 5.5 0 0 1-7.8-7.8l8.5-8.5a3.7 3.7 0 0 1 5.2 5.2l-8.5 8.5a1.8 1.8 0 0 1-2.6-2.6l7.8-7.8" />
                      </svg>
                    </span>
                    <span className="composer-menu-text">
                      <strong>上传附件</strong>
                      <small>保存到当前 Agent 工作区</small>
                    </span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    disabled={!props.draft}
                    onClick={() => {
                      setMenuOpen(false);
                      props.onDraftChange(props.draftKey, "");
                    }}
                  >
                    <span className="composer-menu-icon" aria-hidden="true">
                      <svg
                        viewBox="0 0 24 24"
                        width="15"
                        height="15"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.7"
                        strokeLinecap="round"
                      >
                        <path d="M6 6l12 12M18 6 6 18" />
                      </svg>
                    </span>
                    <span className="composer-menu-text">
                      <strong>清空输入</strong>
                      <small>保留已上传的文件</small>
                    </span>
                  </button>
                </div>
              )}
              {asrEnabled && (
                <button
                  type="button"
                  className={`composer-voice ${
                    voiceStatus === "recording" ? "recording" : ""
                  }`}
                  aria-label={
                    voiceStatus === "recording"
                      ? "停止录音并转写"
                      : voiceStatus === "transcribing"
                        ? "正在转写"
                        : "语音输入"
                  }
                  title={
                    voiceStatus === "recording"
                      ? "停止录音并转写"
                      : voiceStatus === "transcribing"
                        ? "正在转写"
                        : "语音输入"
                  }
                  disabled={
                    !props.canSend ||
                    voiceStatus === "starting" ||
                    voiceStatus === "transcribing"
                  }
                  onClick={() => {
                    if (voiceStatus === "recording") stopVoiceRecording("draft");
                    else void startVoiceRecording();
                  }}
                >
                  <svg
                    viewBox="0 0 24 24"
                    width="16"
                    height="16"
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
                </button>
              )}
            </div>
          )}
          {props.attachments.length > 0 || uploading || attachError ? (
            <div className="composer-files">
              {uploads.map((item) => (
                <span className="composer-file uploading" key={item.id}>
                  {item.previewUrl && (
                    <img className="composer-file-thumb" src={item.previewUrl} alt="" />
                  )}
                  <span className="composer-file-name" title={item.name}>
                    {item.name}
                  </span>
                  <span className="composer-file-size">{formatBytes(item.size)}</span>
                  <span className="composer-file-progress">{item.percent}%</span>
                </span>
              ))}
              {props.attachments.map((file) => (
                <span className="composer-file" key={file.path}>
                  {isImageName(file.name) && (
                    <img
                      className="composer-file-thumb"
                      src={api.uploadUrl(props.agentId, file.path)}
                      alt=""
                    />
                  )}
                  <span className="composer-file-name" title={`${file.name} · ${file.path}`}>
                    {file.name}
                  </span>
                  <span className="composer-file-size">{formatBytes(file.size)}</span>
                  <button
                    type="button"
                    className="composer-file-remove"
                    aria-label={`移除 ${file.name}`}
                    title="移除附件"
                    onClick={() => {
                      setAttachError("");
                      props.onRemoveAttachment(file.path);
                    }}
                  >
                    ×
                  </button>
                </span>
              ))}
              {attachError && <span className="composer-upload-error">{attachError}</span>}
            </div>
          ) : null}
          {voiceStatus === "recording" && (
            <div className="composer-waveform-wrap">
              <span className="composer-waveform-dot" aria-hidden="true" />
              <canvas
                ref={waveformRef}
                className="composer-waveform"
                aria-hidden="true"
              />
              <span className="composer-waveform-time">
                {voiceClock(voiceSeconds)} / 2:00
              </span>
            </div>
          )}
          {voiceStatus === "transcribing" && (
            <div className="composer-voice-loading" role="status">
              <span className="composer-voice-spinner" aria-hidden="true" />
              <span>{voiceNotice || VOICE_MESSAGES.transcribing}</span>
            </div>
          )}
          <textarea
            ref={textareaRef}
            value={props.draft}
            onChange={(event) => {
              props.onDraftChange(props.draftKey, event.target.value);
              setCommandMenuDismissed(false);
              setCommandIndex(0);
            }}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            onFocus={() => setCommandMenuDismissed(false)}
            onBlur={() => setCommandMenuDismissed(true)}
            aria-autocomplete="list"
            aria-expanded={commandMenuOpen}
            aria-controls={commandMenuOpen ? "composer-command-list" : undefined}
            placeholder={
              props.placeholder
                ? props.placeholder
                : !props.canSend
                ? props.loadError
                  ? "会话加载失败，点击重试"
                  : props.loading
                    ? "会话加载中，请稍候"
                    : "先选择一个 Agent 和会话"
                : props.tracking
                  ? "继续追问，发送后会排队…"
                  : "给 Agent 发消息…"
            }
            rows={1}
            readOnly={props.routing}
            disabled={!props.canSend}
          />
          <div className="composer-actions">
            {voiceStatus === "recording" ? (
              <>
                <button
                  className="composer-send-button cancel"
                  type="button"
                  onClick={cancelVoiceRecording}
                  aria-label="取消录音"
                  title="取消录音"
                >
                  <svg
                    viewBox="0 0 24 24"
                    width="14"
                    height="14"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    aria-hidden="true"
                  >
                    <path d="M6 6l12 12M18 6 6 18" />
                  </svg>
                </button>
                <StopButton
                  onClick={() => stopVoiceRecording("draft")}
                  label="终止录音并转成文字"
                  title="终止录音并转成文字"
                />
                <button
                  className="composer-send-button"
                  type="button"
                  onClick={() => stopVoiceRecording("send")}
                  aria-label="停止录音并发送"
                  title="停止录音并发送"
                >
                  <svg
                    viewBox="0 0 24 24"
                    width="15"
                    height="15"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.9"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M22 2 11 13" />
                    <path d="M22 2 15 22l-4-9-9-4Z" />
                  </svg>
                </button>
              </>
            ) : voiceStatus === "transcribing" ? (
              <button
                className="composer-send-button"
                type="button"
                disabled
                aria-label="正在转写"
                title="正在转写"
              >
                <svg
                  viewBox="0 0 24 24"
                  width="15"
                  height="15"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.9"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M22 2 11 13" />
                  <path d="M22 2 15 22l-4-9-9-4Z" />
                </svg>
              </button>
            ) : props.routing ? (
              <StopButton
                onClick={props.onCancelRouting}
                label="取消判断"
                title="取消判断 · 消息留在输入框"
              />
            ) : (
              <>
                {props.tracking && (
                  <StopButton
                    onClick={props.onCancel}
                    label="停止生成"
                    title="停止生成"
                  />
                )}
                <button
                  className="composer-send-button"
                  type="button"
                  onClick={() => void submit()}
                  disabled={!canSubmit}
                  aria-label={props.tracking ? "排队追问" : "发送"}
                  title={props.tracking ? "排队追问" : "发送"}
                >
                  <svg
                    viewBox="0 0 24 24"
                    width="15"
                    height="15"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.9"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M22 2 11 13" />
                    <path d="M22 2 15 22l-4-9-9-4Z" />
                  </svg>
                </button>
              </>
            )}
          </div>
        </div>
        {props.composerExtras}
        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          onChange={(event) => {
            void uploadFiles(event.target.files);
            event.target.value = "";
          }}
        />
      </div>
    </section>
  );
}
