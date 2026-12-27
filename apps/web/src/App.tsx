import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { api, ApiError, setUnauthorizedHandler } from "./api";
import type {
  Agent,
  AgentSavePayload,
  Attachment,
  ContextUsage,
  FrozenLive,
  LiveRound,
  LiveSubagent,
  LiveTask,
  MessageArtifact,
  Provider,
  QueuedInfo,
  RandomNote,
  SessionSummary,
  SessionTarget,
  SessionTaskEvent,
  SettingsTab,
  SkillInfo,
  SubagentHistory,
  TranscriptMessage,
  TurnStreamEvent,
} from "./types";
import { isBareSlashCommand } from "./messageContent";
import { resolveSend, sessionKey } from "./composerSend";
import { describeApiError } from "./errors";
import { noteQuote } from "./noteQuote";
import { applyTaskEvent, sessionTaskToLive } from "./taskFormat";
import { parsePath, pathForView, type View } from "./routes";
import { sessionSummariesEqual } from "./sessionSummary";
import { ChatPanel } from "./components/ChatPanel";
import { ConfirmDialog } from "./components/ConfirmDialog";
import { Login } from "./components/Login";
import { NewAgentDialog } from "./components/NewAgentDialog";
import { RenameSessionDialog } from "./components/RenameSessionDialog";
import { Sidebar } from "./components/Sidebar";

const FEATURES_VIEWS = new Set<View>([
  "settings",
  "knowledge",
  "ideas",
  "backtest",
  "journal",
  "chan",
  "allocation",
]);

function isFeaturesView(next: View): boolean {
  return FEATURES_VIEWS.has(next);
}

const PAGE_LOADERS = {
  settings: () =>
    import("./components/SettingsPage").then((module) => ({
      default: module.SettingsPage,
    })),
  memory: () =>
    import("./components/MemoryPage").then((module) => ({
      default: module.MemoryPage,
    })),
  knowledge: () =>
    import("./components/RandomNotesPage").then((module) => ({
      default: module.RandomNotesPage,
    })),
  ideas: () =>
    import("./components/IdeasPage").then((module) => ({
      default: module.IdeasPage,
    })),
  skills: () =>
    import("./components/SkillsPage").then((module) => ({
      default: module.SkillsPage,
    })),
  tools: () =>
    import("./components/ToolsPage").then((module) => ({
      default: module.ToolsPage,
    })),
  plugins: () =>
    import("./components/PluginsPage").then((module) => ({
      default: module.PluginsPage,
    })),
  channels: () =>
    import("./components/ChannelsPage").then((module) => ({
      default: module.ChannelsPage,
    })),
  cron: () =>
    import("./components/CronPage").then((module) => ({
      default: module.CronPage,
    })),
  backtest: () =>
    import("./components/BacktestPage").then((module) => ({
      default: module.BacktestPage,
    })),
  journal: () =>
    import("./components/TradeJournalPage").then((module) => ({
      default: module.TradeJournalPage,
    })),
  chan: () =>
    import("./components/ChanPage").then((module) => ({
      default: module.ChanPage,
    })),
  allocation: () =>
    import("./components/AllocationPage").then((module) => ({
      default: module.AllocationPage,
    })),
} as const;

const SettingsPage = lazy(PAGE_LOADERS.settings);
const MemoryPage = lazy(PAGE_LOADERS.memory);
const RandomNotesPage = lazy(PAGE_LOADERS.knowledge);
const IdeasPage = lazy(PAGE_LOADERS.ideas);
const SkillsPage = lazy(PAGE_LOADERS.skills);
const ToolsPage = lazy(PAGE_LOADERS.tools);
const PluginsPage = lazy(PAGE_LOADERS.plugins);
const ChannelsPage = lazy(PAGE_LOADERS.channels);
const CronPage = lazy(PAGE_LOADERS.cron);
const BacktestPage = lazy(PAGE_LOADERS.backtest);
const TradeJournalPage = lazy(PAGE_LOADERS.journal);
const ChanPage = lazy(PAGE_LOADERS.chan);
const AllocationPage = lazy(PAGE_LOADERS.allocation);

function PageFallback() {
  return (
    <div className="page-loading" role="status" aria-label="页面加载中">
      正在打开…
    </div>
  );
}

/** A slash-command reply shown once in the current chat lane, never persisted. */
type CommandReply = {
  key: string;
  command: string;
  text: string;
};

type CommandOutcome =
  | { outcome: "handled" }
  | { outcome: "forward"; command: string }
  | { outcome: "error" };

/** Live turn state is kept per session so switching away never drops it. */
type SessionLive = FrozenLive & {
  notice: string;
  tracking: boolean;
  frozen: FrozenLive | null;
};

const EMPTY_LIVE: SessionLive = {
  streamText: "",
  rounds: [],
  subagents: {},
  artifacts: [],
  notice: "",
  tracking: false,
  frozen: null,
};

const EMPTY_SUBAGENTS: Record<string, SubagentHistory> = {};

function emptySubagent(parent: string): LiveSubagent {
  return { parent, text: "", tools: [] };
}

/** Append to the newest round, creating one if the stream skipped round_start. */
function withLastRound(
  rounds: LiveRound[],
  update: (round: LiveRound) => LiveRound,
): LiveRound[] {
  if (rounds.length === 0) return [update({ reasoning: "", tools: [] })];
  const last = update(rounds[rounds.length - 1]);
  return [...rounds.slice(0, -1), last];
}

function mergeArtifact(
  list: MessageArtifact[],
  artifact: MessageArtifact,
): MessageArtifact[] {
  const index = list.findIndex((item) => item.path === artifact.path);
  if (index < 0) return [...list, artifact];
  const next = list.slice();
  next[index] = artifact;
  return next;
}

type FocusTarget = {
  sessionId: string;
  messageId: string;
  nonce: number;
};

/** A user message sent by this tab that has not reached the transcript yet. */
type PendingUser = {
  id: string;
  content: string;
  turnId: string | null;
  /** True while another turn is still streaming in this session. */
  queued: boolean;
};

const QUEUED_NOTICE = "已排队，前面的任务完成后会自动执行";
const RECONNECT_NOTICE = "连接中断，正在重连…";
const RECONNECT_LOST_NOTICE = "连接已断开，已刷新为最新历史";
const MAX_STREAM_RETRIES = 8;
const SIDEBAR_POLL_MS = 5000;

function queuedNotice(count: number): string {
  return count > 0
    ? `已排队 ${count} 条，前面的任务完成后依次执行`
    : QUEUED_NOTICE;
}

const AGENT_STORAGE_KEY = "acc.selectedAgent";
const AUTO_PENDING_KEY = "acc.autoEntryPending";

type ViaBannerKind = "joined" | "created" | "direct" | "manual";

const VIA_BANNER_TEXT: Record<ViaBannerKind, string> = {
  joined: "自动路由 · 已归入本会话",
  created: "自动路由 · 已新建会话",
  direct: "已新建会话",
  manual: "已归入本会话",
};

const PENDING_AUTO_TTL_MS = 10 * 60 * 1000;

type PendingAutoRoute = {
  agentId: string;
  requestId: string;
  content: string;
  text: string;
  attachments: Attachment[];
  createdAt: number;
};

function readStoredAgent(): string {
  try {
    return window.localStorage.getItem(AGENT_STORAGE_KEY) ?? "";
  } catch {
    return "";
  }
}

function storeAgent(id: string): void {
  if (!id) return;
  try {
    window.localStorage.setItem(AGENT_STORAGE_KEY, id);
  } catch {
    // Private mode or full storage: routing still works without the hint.
  }
}

function readPendingAutoRoute(): PendingAutoRoute | null {
  try {
    const raw = window.sessionStorage.getItem(AUTO_PENDING_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<PendingAutoRoute>;
    if (
      typeof parsed.agentId !== "string" ||
      typeof parsed.requestId !== "string" ||
      typeof parsed.content !== "string" ||
      typeof parsed.text !== "string" ||
      typeof parsed.createdAt !== "number"
    ) {
      return null;
    }
    const attachments = Array.isArray(parsed.attachments)
      ? parsed.attachments.filter(
          (file): file is Attachment =>
            Boolean(file) &&
            typeof file.name === "string" &&
            typeof file.path === "string" &&
            typeof file.size === "number",
        )
      : [];
    return {
      agentId: parsed.agentId,
      requestId: parsed.requestId,
      content: parsed.content,
      text: parsed.text,
      attachments,
      createdAt: parsed.createdAt,
    };
  } catch {
    return null;
  }
}

function storePendingAutoRoute(pending: PendingAutoRoute | null): void {
  try {
    if (pending === null) {
      window.sessionStorage.removeItem(AUTO_PENDING_KEY);
    } else {
      window.sessionStorage.setItem(AUTO_PENDING_KEY, JSON.stringify(pending));
    }
  } catch {
    // Private mode or full storage: the route still works, only reload
    // recovery is lost.
  }
}

/** `crypto.randomUUID` needs a secure context; LAN HTTP still needs ids. */
function newSessionId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
    const value = (Math.random() * 16) | 0;
    const nibble = char === "x" ? value : (value & 0x3) | 0x8;
    return nibble.toString(16);
  });
}

function transcriptMessage(
  role: "user" | "assistant",
  content: string,
  id: string,
): TranscriptMessage {
  return { id, role, content, blocks: [] };
}

/** Whether the transcript contains a non-empty assistant reply after the last user question. */
function transcriptHasReply(list: TranscriptMessage[]): boolean {
  for (let index = list.length - 1; index >= 0; index -= 1) {
    const message = list[index];
    if (message.role === "user") return false;
    if (message.role === "assistant" && message.content.trim()) return true;
  }
  return false;
}

/** Whether the interrupted partial already landed in the transcript. */
function frozenReplyPersisted(
  list: TranscriptMessage[],
  frozen: FrozenLive,
): boolean {
  const text = frozen.streamText.trim();
  if (!text) return transcriptHasReply(list);
  const normalize = (value: string) => value.replace(/\s+/g, "");
  const head = normalize(text).slice(0, 120);
  return list.some((message) => {
    if (message.role !== "assistant") return false;
    const content = normalize(message.content);
    if (!content) return false;
    return (
      content.startsWith(head) ||
      (content.length >= 20 && head.startsWith(content))
    );
  });
}

export default function App() {
  const [initialRoute] = useState(() => parsePath(window.location.pathname));
  const [auth, setAuth] = useState<boolean | null>(null);
  const [loginNotice, setLoginNotice] = useState("");
  const [agents, setAgents] = useState<Agent[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  const [skillsErrors, setSkillsErrors] = useState<string[]>([]);
  const [agentId, setAgentId] = useState(initialRoute?.agentId ?? "");
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionId, setSessionId] = useState(initialRoute?.sessionId ?? "");
  const [messagesBySession, setMessagesBySession] = useState<Record<string, TranscriptMessage[]>>({});
  const [loadingBySession, setLoadingBySession] = useState<Record<string, boolean>>({});
  const [draft, setDraft] = useState("");
  const [claudeCommands, setClaudeCommands] = useState<string[]>([]);
  const [commandReply, setCommandReply] = useState<CommandReply | null>(null);
  const [attachmentsByKey, setAttachmentsByKey] = useState<Record<string, Attachment[]>>({});
  const [quotesByKey, setQuotesByKey] = useState<Record<string, string>>({});
  const [pendingSessions, setPendingSessions] = useState<Record<string, true>>({});
  const [pendingUserBySession, setPendingUserBySession] = useState<
    Record<string, PendingUser[]>
  >({});
  const [loadedSessions, setLoadedSessions] = useState<Record<string, true>>({});
  const [loadErrorBySession, setLoadErrorBySession] = useState<Record<string, string>>({});
  const [liveBySession, setLiveBySession] = useState<Record<string, SessionLive>>({});
  const [tasksBySession, setTasksBySession] = useState<
    Record<string, Record<string, LiveTask>>
  >({});
  const [subagentsBySession, setSubagentsBySession] = useState<
    Record<string, Record<string, SubagentHistory>>
  >({});
  const [contextUsageBySession, setContextUsageBySession] = useState<
    Record<string, ContextUsage>
  >({});
  const [error, setError] = useState("");
  const [appTip, setAppTip] = useState("");
  const [view, setView] = useState<View>(initialRoute?.view ?? "chat");
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("provider");
  const [lastFeaturesView, setLastFeaturesView] = useState<View>(() => {
    const start = initialRoute?.view ?? "chat";
    return isFeaturesView(start) ? start : "backtest";
  });
  const [focusSignal, setFocusSignal] = useState(0);
  const [newAgentOpen, setNewAgentOpen] = useState(false);
  const [creatingAgent, setCreatingAgent] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sessionToDelete, setSessionToDelete] = useState<SessionSummary | null>(null);
  const [sessionToRename, setSessionToRename] = useState<SessionSummary | null>(
    null,
  );
  const [focus, setFocus] = useState<FocusTarget | null>(null);
  const [cancellingQueued, setCancellingQueued] = useState<Record<string, true>>({});
  const [unreadBySession, setUnreadBySession] = useState<
    Record<string, "done" | "failed">
  >({});
  /** Pre-compaction history loads once per open page: "loading" then "done". */
  const [earlierBySession, setEarlierBySession] = useState<
    Record<string, "loading" | "done">
  >({});
  // Automatic entry (empty session id = auto entry) state.
  const [autoEntryRouting, setAutoEntryRouting] = useState(false);
  const [autoEntryError, setAutoEntryError] = useState("");
  const [autoEntryDirectError, setAutoEntryDirectError] = useState("");
  const [autoEntryPickerOpen, setAutoEntryPickerOpen] = useState(false);
  const [autoRouteEnabled, setAutoRouteEnabled] = useState(true);
  const [viaBanner, setViaBanner] = useState<{
    sessionId: string;
    kind: ViaBannerKind;
  } | null>(null);

  const streamsRef = useRef<Map<string, EventSource>>(new Map());
  const retryTimersRef = useRef<Map<string, number>>(new Map());
  const deferredRefreshRef = useRef<Map<string, number>>(new Map());
  const transcriptRetryRef = useRef<Map<string, number>>(new Map());
  const sessionsRef = useRef<SessionSummary[]>([]);
  const sessionAgentRef = useRef<Record<string, string>>({});
  const transcriptRequestRef = useRef<Record<string, number>>({});
  const skipRefreshRef = useRef<Set<string>>(new Set());
  const followUpRef = useRef<Set<string>>(new Set());
  const pendingUsersRef = useRef<Record<string, PendingUser[]>>({});
  const consumedUsersRef = useRef<Record<string, Record<string, number>>>({});
  // Explicit queued turn ids make the next subscription deterministic instead
  // of racing the registry with a no-turn-id attach.
  const queuedTurnsRef = useRef<Record<string, string[]>>({});
  const activeTurnRef = useRef<Record<string, string>>({});
  const loadedSessionsRef = useRef<Set<string>>(new Set());
  // Last loaded transcript counts, kept across agent switches so a new send of
  // text that already exists in history gets a correct matching baseline.
  const transcriptUserCountsRef = useRef<Record<string, Record<string, number>>>({});
  const sessionIdRef = useRef("");
  const sessionsRequestRef = useRef(0);
  const agentIdRef = useRef(initialRoute?.agentId ?? "");
  // The popstate listener is registered once; it needs the current agent list
  // to reject a stale agent id coming from browser history.
  const agentsRef = useRef<Agent[]>([]);
  const draftsRef = useRef<Record<string, string>>({});
  const draftKeyRef = useRef("");
  const appTipTimerRef = useRef<number | null>(null);
  const pendingSessionsRef = useRef<Record<string, true>>({});
  const commandPendingRef = useRef(false);
  // A /chat/<id> deep link is applied once the agent's sessions load.
  const restoreSessionRef = useRef(initialRoute?.sessionId ?? "");
  // Mirrors `auth` for the 401 hook, which fires outside React's render.
  const authedRef = useRef(false);
  // Set when an expiry bounce remembers the session, so the address-bar sync
  // waits for the post-login session list to land on it.
  const loginRestoreRef = useRef(false);
  const lastEventIndexRef = useRef<Record<string, number>>({});
  const reconnectAttemptsRef = useRef<Record<string, number>>({});
  const tasksBySessionRef = useRef<Record<string, Record<string, LiveTask>>>({});
  const subagentsLoadedRef = useRef<Record<string, true>>({});
  const sessionEventsRef = useRef<Record<string, EventSource>>({});
  const sessionEventRetryRef = useRef<Record<string, number>>({});
  const streamGenerationRef = useRef(0);
  const autoEntryRequestRef = useRef("");
  const autoEntryResumedRef = useRef(false);
  const autoEntryRoutingRef = useRef(false);
  const autoEntryAbortRef = useRef<AbortController | null>(null);
  const autoEntryPickingRef = useRef(false);
  const viaBannerTimerRef = useRef<number | null>(null);
  const cancelQueuedRef = useRef(cancelQueued);
  cancelQueuedRef.current = cancelQueued;
  const cancelQueuedMessage = useCallback((messageId: string) => {
    void cancelQueuedRef.current(sessionIdRef.current, messageId);
  }, []);

  const activeKey = sessionKey(agentId, sessionId);
  const visibleCommandReply =
    commandReply && commandReply.key === activeKey ? commandReply : null;
  const attachments = attachmentsByKey[activeKey] ?? [];
  const currentSession = sessions.find((item) => item.id === sessionId) ?? null;
  const agent = agents.find((item) => item.id === agentId);
  const live = liveBySession[sessionId] ?? EMPTY_LIVE;
  const pendingHere = Boolean(pendingSessions[activeKey]);
  const tracking = live.tracking;
  const chatSending = pendingHere || tracking;
  const sessionLoaded = !sessionId || Boolean(loadedSessions[sessionId]);
  const messages = useMemo(
    () => [
      ...(messagesBySession[sessionId] ?? []),
      ...(pendingUserBySession[sessionId] ?? [])
        .filter((item) => !item.queued)
        .map((item) => transcriptMessage("user", item.content, item.id)),
    ],
    [messagesBySession, pendingUserBySession, sessionId],
  );
  const queuedMessages = useMemo(
    () =>
      (pendingUserBySession[sessionId] ?? [])
        .filter((item) => item.queued)
        .map((item) => transcriptMessage("user", item.content, item.id)),
    [pendingUserBySession, sessionId],
  );
  const queuedInfo = useMemo(() => {
    const items = (pendingUserBySession[sessionId] ?? []).filter(
      (item) => item.queued,
    );
    const info: Record<string, QueuedInfo> = {};
    items.forEach((item, index) => {
      info[item.id] = {
        index: index + 1,
        total: items.length,
        canCancel: Boolean(item.turnId),
      };
    });
    return info;
  }, [pendingUserBySession, sessionId]);
  const messagesLoading = loadingBySession[sessionId] ?? false;
  const viewTitle =
    view === "settings"
      ? "配置"
      : view === "memory"
        ? "记忆"
        : view === "knowledge"
          ? "随机笔记"
          : view === "ideas"
            ? "想法"
          : view === "skills"
            ? "技能"
            : view === "tools"
            ? "工具"
            : view === "plugins"
              ? "插件"
              : view === "channels"
              ? "渠道"
              : view === "cron"
                ? "定时"
                : view === "backtest"
                  ? "回测"
                  : view === "journal"
                    ? "交易记录"
                    : view === "chan"
                      ? "缠论图"
                      : view === "allocation"
                        ? "资产配置"
                        : (agent?.name ?? "Agent");
  const featuresWorkspace = isFeaturesView(view);

  function setAgentError(message: string, forAgent: string) {
    if (forAgent !== agentIdRef.current) return;
    setError(message);
  }

  function setSessionError(message: string, forSession: string | null | undefined) {
    if (forSession && forSession !== sessionIdRef.current) return;
    setError(message);
  }

  function updateLive(id: string, patch: (current: SessionLive) => SessionLive) {
    if (!id) return;
    setLiveBySession((current) => ({ ...current, [id]: patch(current[id] ?? EMPTY_LIVE) }));
  }

  function updateTasks(
    id: string,
    patch: (current: Record<string, LiveTask>) => Record<string, LiveTask>,
  ) {
    const current = tasksBySessionRef.current[id] ?? {};
    const next = patch(current);
    if (next === current) return;
    tasksBySessionRef.current = {
      ...tasksBySessionRef.current,
      [id]: next,
    };
    setTasksBySession(tasksBySessionRef.current);
  }

  function replaceTasks(id: string, next: Record<string, LiveTask>) {
    tasksBySessionRef.current = {
      ...tasksBySessionRef.current,
      [id]: next,
    };
    setTasksBySession(tasksBySessionRef.current);
  }

  function removeTask(id: string, taskId: string) {
    updateTasks(id, (current) => {
      if (!current[taskId]) return current;
      const next = { ...current };
      delete next[taskId];
      return next;
    });
  }

  function forgetTasks(id: string) {
    if (!tasksBySessionRef.current[id]) return;
    const next = { ...tasksBySessionRef.current };
    delete next[id];
    tasksBySessionRef.current = next;
    setTasksBySession(next);
  }

  function clearLiveNotice(id: string) {
    if (!id) return;
    setLiveBySession((current) => {
      const session = current[id];
      if (!session?.notice) return current;
      return { ...current, [id]: { ...session, notice: "" } };
    });
  }

  function applySessions(list: SessionSummary[]) {
    sessionsRef.current = list;
    setSessions((current) =>
      sessionSummariesEqual(current, list) ? current : list,
    );
  }

  function markUnread(id: string, status: "done" | "failed") {
    setUnreadBySession((current) =>
      current[id] === status ? current : { ...current, [id]: status },
    );
  }

  function clearUnread(id: string) {
    setUnreadBySession((current) => {
      if (!(id in current)) return current;
      const next = { ...current };
      delete next[id];
      return next;
    });
  }

  function shouldMarkUnread(id: string): boolean {
    return (
      id !== sessionIdRef.current ||
      document.visibilityState !== "visible" ||
      !document.hasFocus()
    );
  }

  function setMessagesFor(id: string, list: TranscriptMessage[]) {
    setMessagesBySession((current) => ({ ...current, [id]: list }));
  }

  /**
   * Load the conversation a compaction hid, on demand from the compaction
   * note. The SDK chain starts at the summary; the backend rebuilds the
   * earlier segments from the raw transcript.
   */
  async function loadEarlier(forSession: string) {
    if (earlierBySession[forSession]) return;
    const current = messagesBySession[forSession] ?? [];
    const boundary = current.find((message) => message.variant === "compaction");
    if (!boundary) return;
    const owner = sessionAgentRef.current[forSession] ?? agentIdRef.current;
    const anchor = current[0]?.id ?? "";
    setEarlierBySession((state) => ({ ...state, [forSession]: "loading" }));
    try {
      const earlier = await api.listSessionMessages(
        forSession,
        owner,
        boundary.id,
      );
      setMessagesBySession((state) => {
        const existing = state[forSession] ?? [];
        const seen = new Set(existing.map((message) => message.id));
        const fresh = earlier.filter((message) => !seen.has(message.id));
        if (fresh.length === 0) return state;
        return { ...state, [forSession]: [...fresh, ...existing] };
      });
      setEarlierBySession((state) => ({ ...state, [forSession]: "done" }));
      if (anchor) {
        // Keep the user's place: centre the row that was on top before the
        // prepend instead of leaving the viewport at the new top.
        setFocus({ sessionId: forSession, messageId: anchor, nonce: Date.now() });
      }
    } catch (exc) {
      setEarlierBySession((state) => {
        const next = { ...state };
        delete next[forSession];
        return next;
      });
      setSessionError(describeApiError(exc), forSession);
    }
  }

  function updatePendingUsers(next: Record<string, PendingUser[]>) {
    pendingUsersRef.current = next;
    setPendingUserBySession(next);
  }

  function pushPendingUser(id: string, item: PendingUser) {
    // Baseline the match counter on what the transcript already contains: a
    // reloaded history with the same text must not swallow the new message.
    const known =
      transcriptUserCountsRef.current[id]?.[item.content] ??
      (messagesBySession[id] ?? []).filter(
        (message) => message.role === "user" && message.content === item.content,
      ).length;
    const consumed = { ...(consumedUsersRef.current[id] ?? {}) };
    consumed[item.content] = Math.max(consumed[item.content] ?? 0, known);
    consumedUsersRef.current[id] = consumed;
    updatePendingUsers({
      ...pendingUsersRef.current,
      [id]: [...(pendingUsersRef.current[id] ?? []), item],
    });
  }

  function bindPendingTurn(id: string, messageId: string, turnId: string) {
    const list = pendingUsersRef.current[id];
    if (!list) return;
    updatePendingUsers({
      ...pendingUsersRef.current,
      [id]: list.map((item) =>
        item.id === messageId ? { ...item, turnId } : item,
      ),
    });
  }

  function setPendingQueued(id: string, messageId: string, queued: boolean) {
    const list = pendingUsersRef.current[id];
    if (!list) return;
    let changed = false;
    const nextList = list.map((item) => {
      if (item.id !== messageId || item.queued === queued) return item;
      changed = true;
      return { ...item, queued };
    });
    if (changed) updatePendingUsers({ ...pendingUsersRef.current, [id]: nextList });
  }

  /** Its turn is now the live one: render the question before the answer. */
  function markPendingTurnActive(id: string, turnId: string) {
    const list = pendingUsersRef.current[id];
    if (!list) return;
    let changed = false;
    const nextList = list.map((item) => {
      if (item.turnId !== turnId || !item.queued) return item;
      changed = true;
      return { ...item, queued: false };
    });
    if (changed) updatePendingUsers({ ...pendingUsersRef.current, [id]: nextList });
  }

  /** A failed/cancelled turn will never write its row; remove the ghost. */
  function dropPendingForTurn(id: string, turnId: string) {
    const list = pendingUsersRef.current[id];
    if (!list) return;
    const remaining = list.filter((item) => item.turnId !== turnId);
    if (remaining.length === list.length) return;
    const next = { ...pendingUsersRef.current };
    if (remaining.length > 0) next[id] = remaining;
    else delete next[id];
    updatePendingUsers(next);
  }

  function removePendingUser(id: string, messageId: string) {
    const list = pendingUsersRef.current[id];
    if (!list) return;
    const remaining = list.filter((item) => item.id !== messageId);
    const next = { ...pendingUsersRef.current };
    if (remaining.length > 0) next[id] = remaining;
    else delete next[id];
    updatePendingUsers(next);
  }

  function dropPendingUsers(id: string) {
    if (!pendingUsersRef.current[id]) return;
    const next = { ...pendingUsersRef.current };
    delete next[id];
    updatePendingUsers(next);
  }

  /** The session is gone; drop both pending rows and the match counters. */
  function forgetPendingUsers(id: string) {
    delete consumedUsersRef.current[id];
    delete transcriptUserCountsRef.current[id];
    dropPendingUsers(id);
    forgetQueuedTurns(id);
    unmarkSessionLoaded(id);
    clearTranscriptRetry(id);
  }

  function markSessionLoaded(id: string) {
    loadedSessionsRef.current.add(id);
    setLoadedSessions((current) => (current[id] ? current : { ...current, [id]: true }));
  }

  function setLoadErrorFor(id: string, message: string) {
    setLoadErrorBySession((current) => {
      if (!message) {
        if (!(id in current)) return current;
        const next = { ...current };
        delete next[id];
        return next;
      }
      if (current[id] === message) return current;
      return { ...current, [id]: message };
    });
  }

  function unmarkSessionLoaded(id: string) {
    loadedSessionsRef.current.delete(id);
    setLoadedSessions((current) => {
      if (!current[id]) return current;
      const next = { ...current };
      delete next[id];
      return next;
    });
  }

  function sessionQueueKey(id: string): string {
    return sessionKey(sessionAgentRef.current[id] ?? agentIdRef.current, id);
  }

  function enqueueTurn(id: string, turnId: string) {
    const key = sessionQueueKey(id);
    queuedTurnsRef.current = {
      ...queuedTurnsRef.current,
      [key]: [...(queuedTurnsRef.current[key] ?? []), turnId],
    };
  }

  function shiftQueuedTurn(id: string): string | null {
    const key = sessionQueueKey(id);
    const list = queuedTurnsRef.current[key];
    if (!list?.length) return null;
    const [next, ...rest] = list;
    const queued = { ...queuedTurnsRef.current };
    if (rest.length > 0) queued[key] = rest;
    else delete queued[key];
    queuedTurnsRef.current = queued;
    return next;
  }

  function clearQueuedTurns(id: string) {
    const key = sessionQueueKey(id);
    if (!queuedTurnsRef.current[key]) return;
    const queued = { ...queuedTurnsRef.current };
    delete queued[key];
    queuedTurnsRef.current = queued;
  }

  async function cancelQueued(sessionId: string, messageId: string) {
    const item = (pendingUsersRef.current[sessionId] ?? []).find(
      (entry) => entry.id === messageId,
    );
    if (!item?.turnId) return;
    const turnId = item.turnId;
    setCancellingQueued((current) => ({ ...current, [messageId]: true }));
    try {
      const result = await api.cancelQueuedTurn(sessionId, turnId);
      if (result.cancelled) {
        removePendingUser(sessionId, messageId);
        const key = sessionQueueKey(sessionId);
        const remaining = (queuedTurnsRef.current[key] ?? []).filter(
          (id) => id !== turnId,
        );
        if (remaining.length > 0) {
          queuedTurnsRef.current = {
            ...queuedTurnsRef.current,
            [key]: remaining,
          };
        } else {
          clearQueuedTurns(sessionId);
        }
        const pending = pendingUsersRef.current[sessionId] ?? [];
        const waiting = pending.filter((entry) => entry.queued).length;
        updateLive(sessionId, (current) => ({
          ...current,
          notice:
            current.notice && !current.notice.startsWith("已排队")
              ? current.notice
              : waiting > 0
                ? queuedNotice(waiting)
                : "",
        }));
        void refreshSessions();
      } else {
        await refreshTranscript(sessionId);
        updateLive(sessionId, (current) => ({
          ...current,
          notice:
            current.notice && !current.notice.startsWith("已排队")
              ? current.notice
              : "这条已经开始或已经结束，队列已刷新",
        }));
      }
    } catch (exc) {
      setSessionError(describeApiError(exc), sessionId);
    } finally {
      setCancellingQueued((current) => {
        const next = { ...current };
        delete next[messageId];
        return next;
      });
    }
  }

  function forgetQueuedTurns(id: string) {
    const queued = { ...queuedTurnsRef.current };
    for (const key of Object.keys(queued)) {
      if (key.endsWith(`:${id}`)) delete queued[key];
    }
    queuedTurnsRef.current = queued;
    delete activeTurnRef.current[id];
  }

  async function loadSessionSubagents(forSession: string) {
    if (!forSession || subagentsLoadedRef.current[forSession]) return;
    const owner =
      sessionAgentRef.current[forSession] ?? agentIdRef.current ?? "";
    if (!owner) return;
    subagentsLoadedRef.current[forSession] = true;
    try {
      const { subagents } = await api.getSessionSubagents(forSession, owner);
      const byParent: Record<string, SubagentHistory> = {};
      for (const item of subagents) {
        if (item.parent_tool_use_id) byParent[item.parent_tool_use_id] = item;
      }
      setSubagentsBySession((current) => ({
        ...current,
        [forSession]: byParent,
      }));
    } catch {
      delete subagentsLoadedRef.current[forSession];
    }
  }

  async function refreshContextUsage(forSession: string) {
    const owner =
      sessionAgentRef.current[forSession] ?? agentIdRef.current ?? "";
    if (!forSession || !owner) return;
    try {
      const { usage } = await api.getContextUsage(forSession, owner);
      setContextUsageBySession((current) => ({
        ...current,
        [forSession]: usage,
      }));
    } catch {
      // Usage is decorative; a failed read hides the capsule.
    }
  }

  async function stopSessionTask(taskId: string) {
    const forSession = sessionIdRef.current;
    const owner =
      sessionAgentRef.current[forSession] ?? agentIdRef.current ?? "";
    if (!forSession || !owner) return;
    try {
      await api.stopSessionTask(forSession, taskId, owner);
    } catch (exc) {
      setSessionError(describeApiError(exc), forSession);
    }
  }

  /**
   * A queued turn's user message only reaches the transcript when that turn
   * starts, so keep unmatched sends visible until their text appears. A turn
   * that reaches a terminal state retires its row by turn id in finishTurn,
   * which also covers text that can never appear (transcript compaction).
   *
   * Known edge: a queued turn cancelled outside this tab (another client or a
   * command path we do not observe) can leave an unmatched pending row until a
   * later transcript refresh or session reopen reconciles it.
   */
  function settlePendingUsers(id: string, transcript: TranscriptMessage[]) {
    const pending = pendingUsersRef.current[id];
    if (!pending?.length) return;
    const counts: Record<string, number> = {};
    for (const message of transcript) {
      if (message.role === "user") {
        counts[message.content] = (counts[message.content] ?? 0) + 1;
      }
    }
    const consumed = { ...(consumedUsersRef.current[id] ?? {}) };
    const remaining: PendingUser[] = [];
    for (const item of pending) {
      const total = counts[item.content] ?? 0;
      const used = consumed[item.content] ?? 0;
      if (total > used) {
        consumed[item.content] = used + 1;
        continue;
      }
      remaining.push(item);
    }
    consumedUsersRef.current[id] = consumed;
    const next = { ...pendingUsersRef.current };
    if (remaining.length > 0) next[id] = remaining;
    else delete next[id];
    updatePendingUsers(next);
  }

  function setLoadingFor(id: string, value: boolean) {
    setLoadingBySession((current) => {
      if ((current[id] ?? false) === value) return current;
      return { ...current, [id]: value };
    });
  }

  /** Keep a freshly created session in the sidebar until its transcript lands. */
  function mergeLiveSession(list: SessionSummary[]): SessionSummary[] {
    const current = sessionIdRef.current;
    if (!current) return list;
    if (list.some((item) => item.id === current)) return list;
    if (!streamsRef.current.has(current)) return list;
    const known = sessionsRef.current.find((item) => item.id === current);
    const placeholder: SessionSummary = known ?? {
      id: current,
      title: "新会话",
      last_modified: Date.now(),
      channel_type: null,
      channel_name: null,
      busy: true,
      archived: false,
    };
    return [{ ...placeholder, busy: true }, ...list];
  }

  function changeDraft(key: string, value: string) {
    setDraftFor(key, value);
  }

  function mergeDraft(current: string, text: string): string {
    if (!current.trim()) return text;
    return /\s$/.test(current) ? current + text : `${current} ${text}`;
  }

  function sessionTitleFor(target: SessionTarget): string {
    return (
      sessionsRef.current.find((item) => item.id === target.sessionId)?.title ||
      "原会话"
    );
  }

  function showAppTip(message: string) {
    setAppTip(message);
    if (appTipTimerRef.current !== null) {
      window.clearTimeout(appTipTimerRef.current);
    }
    appTipTimerRef.current = window.setTimeout(() => {
      appTipTimerRef.current = null;
      setAppTip("");
    }, 3200);
  }

  /** Append spoken text to its origin session's draft, wherever the user is now. */
  function appendDraftFor(target: SessionTarget, text: string) {
    const key = sessionKey(target.agentId, target.sessionId);
    setDraftFor(key, mergeDraft(draftsRef.current[key] ?? "", text));
    if (key !== draftKeyRef.current) {
      showAppTip(`语音文字已放入「${sessionTitleFor(target)}」的草稿`);
    }
  }

  async function sendVoice(
    target: SessionTarget,
    attachments: Attachment[],
    text: string,
  ): Promise<boolean> {
    const key = sessionKey(target.agentId, target.sessionId);
    const combined = mergeDraft(draftsRef.current[key] ?? "", text);
    const sent = await send(target, attachments, combined);
    if (!sent) {
      // A send can bail before touching the draft; keep the spoken text.
      setDraftFor(key, combined);
      if (key !== draftKeyRef.current) {
        showAppTip("语音消息未能发送，内容已放入原会话的草稿");
      }
    } else if (key !== draftKeyRef.current) {
      showAppTip(`语音消息已发送到「${sessionTitleFor(target)}」`);
    }
    return sent;
  }

  function setDraftFor(key: string, value: string) {
    draftsRef.current[key] = value;
    if (draftKeyRef.current === key) setDraft(value);
  }

  function composeAutoEntryContent(text: string, attachments: Attachment[]): string {
    const attachmentBlock = attachments
      .map(
        (file) =>
          `- ${file.name}（工作区路径：${file.path}，大小：${file.size} 字节）`,
      )
      .join("\n");
    if (!attachments.length) return text;
    return `附件已上传到工作区：\n${attachmentBlock}${text ? `\n\n${text}` : ""}`;
  }

  function setViaBannerFor(sessionId: string, kind: ViaBannerKind | null) {
    if (viaBannerTimerRef.current !== null) {
      window.clearTimeout(viaBannerTimerRef.current);
      viaBannerTimerRef.current = null;
    }
    if (!kind) {
      setViaBanner(null);
      return;
    }
    setViaBanner({ sessionId, kind });
    viaBannerTimerRef.current = window.setTimeout(() => {
      viaBannerTimerRef.current = null;
      setViaBanner(null);
    }, 5000);
  }

  /** Show the routed session immediately and attach its streaming turn. */
  function jumpToSession(
    forAgent: string,
    target: string,
    turnId: string,
    banner: ViaBannerKind | null,
  ) {
    if (forAgent !== agentIdRef.current) return;
    sessionAgentRef.current[target] = forAgent;
    setView("chat");
    setSidebarOpen(false);
    setFocus(null);
    setCommandReply(null);
    sessionIdRef.current = target;
    setSessionId(target);
    if (streamsRef.current.has(target)) {
      // Another turn is still streaming in this lane; its turn_end will pick
      // up the queued turn, matching the normal send path.
      enqueueTurn(target, turnId);
      const waiting = (pendingUsersRef.current[target] ?? []).filter(
        (item) => item.queued,
      ).length;
      if (waiting > 0) {
        updateLive(target, (current) => ({
          ...current,
          notice: queuedNotice(waiting),
        }));
      }
    } else {
      markPendingTurnActive(target, turnId);
      openStream(target, turnId);
    }
    void refreshTranscript(target);
    void refreshSessions();
    setViaBannerFor(target, banner);
  }

  function optimisticUser(
    target: string,
    content: string,
    turnId: string,
    queued: boolean,
  ) {
    const optimisticId = `local-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    pushPendingUser(target, { id: optimisticId, content, turnId, queued });
  }

  async function submitAutoEntry(pending: PendingAutoRoute): Promise<boolean> {
    if (autoEntryRoutingRef.current) return false;
    const sendAgentId = pending.agentId;
    const sendKey = sessionKey(sendAgentId, "");
    const requestId = pending.requestId;
    const controller = new AbortController();
    autoEntryRequestRef.current = requestId;
    autoEntryAbortRef.current = controller;
    autoEntryRoutingRef.current = true;
    setAutoEntryRouting(true);
    setAutoEntryError("");
    setAutoEntryPickerOpen(false);
    setError("");
    storePendingAutoRoute(pending);
    try {
      const response = await api.sendAutoMessage(
        {
          agent_id: sendAgentId,
          content: pending.content,
          request_id: requestId,
          route_text: pending.text,
        },
        controller.signal,
      );
      if (autoEntryRequestRef.current !== requestId) return false;
      autoEntryRequestRef.current = "";
      autoEntryAbortRef.current = null;
      autoEntryRoutingRef.current = false;
      setAutoEntryRouting(false);
      storePendingAutoRoute(null);
      setDraftFor(sendKey, "");
      clearAttachmentsFor(sendKey);
      clearQuoteFor(sendKey);
      clearLiveNotice(response.session_id);
      optimisticUser(
        response.session_id,
        pending.content,
        response.turn_id,
        streamsRef.current.has(response.session_id),
      );
      jumpToSession(
        sendAgentId,
        response.session_id,
        response.turn_id,
        response.created ? "created" : "joined",
      );
      return true;
    } catch (exc) {
      if (autoEntryRequestRef.current !== requestId) return false;
      autoEntryRequestRef.current = "";
      autoEntryAbortRef.current = null;
      autoEntryRoutingRef.current = false;
      setAutoEntryRouting(false);
      if (exc instanceof DOMException && exc.name === "AbortError") {
        storePendingAutoRoute(null);
        return false;
      }
      // A definitive server answer means the attempt is over. A transport
      // failure keeps the pending record: the server may still be routing,
      // so retrying or reloading must reuse the same request_id.
      if (exc instanceof ApiError) {
        storePendingAutoRoute(null);
        // The server-side cancellation is the only 409 that means "cancelled";
        // other conflicts (e.g. session being deleted) stay visible.
        if (exc.status === 409 && exc.detail === "路由已取消") return false;
      }
      setAutoEntryError(describeApiError(exc));
      return false;
    }
  }

  async function sendFromAutoEntry(
    target: SessionTarget | null,
    attachments: Attachment[] = [],
    textOverride?: string,
  ): Promise<boolean> {
    if (autoEntryRoutingRef.current) return false;
    const resolved = resolveSend(
      target,
      { agentId: agentIdRef.current || agentId, sessionId: "" },
      draftsRef.current,
      textOverride,
    );
    const sendAgentId = resolved.agentId;
    const text = resolved.text;
    if (!sendAgentId || (!text && attachments.length === 0)) return false;
    if (sendAgentId !== (agentIdRef.current || agentId)) return false;
    const existing = readPendingAutoRoute();
    if (existing && existing.agentId === sendAgentId) {
      const sameMessage =
        existing.text === text &&
        JSON.stringify(existing.attachments) === JSON.stringify(attachments);
      if (sameMessage) return submitAutoEntry(existing);
      storePendingAutoRoute(null);
      void api.cancelAutoMessage(existing.requestId).catch(() => undefined);
    }
    // The auto entry never interprets slash commands; `/...` is plain text.
    const content = composeAutoEntryContent(text, attachments);
    return submitAutoEntry({
      agentId: sendAgentId,
      requestId: newSessionId(),
      content,
      text,
      attachments,
      createdAt: Date.now(),
    });
  }

  function resumePendingAutoRoute() {
    const pending = readPendingAutoRoute();
    if (!pending) return;
    const forAgent = agentIdRef.current || agentId;
    const key = sessionKey(pending.agentId, "");
    if (!forAgent || pending.agentId !== forAgent) {
      // The route belongs to another Agent; drop the message back into that
      // Agent's draft and make sure it is not delivered from the background.
      setDraftFor(key, pending.text);
      setAttachmentsFor(key, pending.attachments);
      storePendingAutoRoute(null);
      void api.cancelAutoMessage(pending.requestId).catch(() => undefined);
      showAppTip("上次判断的消息已放回对应 Agent 的输入框");
      return;
    }
    if (Date.now() - pending.createdAt > PENDING_AUTO_TTL_MS) {
      setDraftFor(key, pending.text);
      setAttachmentsFor(key, pending.attachments);
      storePendingAutoRoute(null);
      showAppTip("上次判断已超时，消息已放回输入框");
      return;
    }
    setDraftFor(key, pending.text);
    setAttachmentsFor(key, pending.attachments);
    void submitAutoEntry(pending);
  }

  function setAttachmentsFor(key: string, list: Attachment[]) {
    setAttachmentsByKey((current) => {
      if (list.length === 0) {
        if (!current[key]) return current;
        const next = { ...current };
        delete next[key];
        return next;
      }
      return { ...current, [key]: list };
    });
  }

  async function sendFromNewSession(
    target: SessionTarget | null,
    attachments: Attachment[] = [],
    textOverride?: string,
  ): Promise<boolean> {
    if (!autoRouteEnabled) return sendNewSessionDirect(attachments, textOverride);
    return sendFromAutoEntry(target, attachments, textOverride);
  }

  function cancelStalePendingRoute(agent: string) {
    const existing = readPendingAutoRoute();
    if (!existing || existing.agentId !== agent) return;
    storePendingAutoRoute(null);
    void api.cancelAutoMessage(existing.requestId).catch(() => undefined);
  }

  async function sendToNewSessionEntry(
    forAgent: string,
    key: string,
    targetSessionId: string,
    content: string,
    banner: ViaBannerKind,
  ) {
    const response = await api.sendMessage({
      agent_id: forAgent,
      session_id: targetSessionId,
      content,
    });
    setDraftFor(key, "");
    clearAttachmentsFor(key);
    clearQuoteFor(key);
    clearLiveNotice(response.session_id);
    optimisticUser(
      response.session_id,
      content,
      response.turn_id,
      streamsRef.current.has(response.session_id),
    );
    jumpToSession(forAgent, response.session_id, response.turn_id, banner);
  }

  async function sendNewSessionDirect(
    attachments: Attachment[] = [],
    textOverride?: string,
  ): Promise<boolean> {
    if (autoEntryRoutingRef.current || autoEntryPickingRef.current) return false;
    const forAgent = agentIdRef.current || agentId;
    if (!forAgent) return false;
    const resolved = resolveSend(
      { agentId: forAgent, sessionId: "" },
      { agentId: forAgent, sessionId: "" },
      draftsRef.current,
      textOverride,
    );
    const key = resolved.key;
    const text = resolved.text;
    if (!text && attachments.length === 0) return false;
    cancelStalePendingRoute(forAgent);
    const content = composeAutoEntryContent(text, attachments);
    autoEntryPickingRef.current = true;
    setAutoEntryError("");
    setAutoEntryDirectError("");
    setAutoEntryPickerOpen(false);
    try {
      await sendToNewSessionEntry(
        forAgent,
        key,
        newSessionId(),
        content,
        "direct",
      );
      return true;
    } catch (exc) {
      setAutoEntryDirectError(describeApiError(exc));
      return false;
    } finally {
      autoEntryPickingRef.current = false;
    }
  }

  async function sendVoiceFromAutoEntry(
    target: SessionTarget,
    attachments: Attachment[],
    text: string,
  ): Promise<boolean> {
    const key = sessionKey(target.agentId, target.sessionId);
    const combined = mergeDraft(draftsRef.current[key] ?? "", text);
    const sent = await sendFromNewSession(target, attachments, combined);
    if (!sent && !autoEntryRoutingRef.current) {
      setDraftFor(key, combined);
    }
    return sent;
  }

  function cancelAutoEntryRouting() {
    const requestId = autoEntryRequestRef.current;
    if (!requestId) return;
    autoEntryRequestRef.current = "";
    autoEntryAbortRef.current?.abort();
    autoEntryAbortRef.current = null;
    autoEntryRoutingRef.current = false;
    setAutoEntryRouting(false);
    storePendingAutoRoute(null);
    setAutoEntryError("");
    setAutoEntryPickerOpen(false);
    void api.cancelAutoMessage(requestId).catch(() => undefined);
    showAppTip("已取消：本次路由丢弃，消息还在输入框里");
  }

  function retryAutoEntryRoute() {
    const forAgent = agentIdRef.current || agentId;
    if (!forAgent || autoEntryRoutingRef.current) return;
    // A transport failure left the server-side attempt possibly running;
    // resubmitting the same request_id reattaches instead of duplicating it.
    const pending = readPendingAutoRoute();
    if (pending && pending.agentId === forAgent) {
      void submitAutoEntry(pending);
      return;
    }
    void sendFromAutoEntry(
      { agentId: forAgent, sessionId: "" },
      attachmentsByKey[sessionKey(forAgent, "")] ?? [],
    );
  }

  async function pickAutoEntryDestination(destination: string | null) {
    if (autoEntryRoutingRef.current || autoEntryPickingRef.current) return;
    const forAgent = agentIdRef.current || agentId;
    if (!forAgent) return;
    const key = sessionKey(forAgent, "");
    const text = (draftsRef.current[key] ?? "").trim();
    const files = attachmentsByKey[key] ?? [];
    if (!text && files.length === 0) return;
    cancelStalePendingRoute(forAgent);
    const content = composeAutoEntryContent(text, files);
    const newSession = destination === null;
    const targetSessionId = destination ?? newSessionId();
    autoEntryPickingRef.current = true;
    setAutoEntryError("");
    setAutoEntryPickerOpen(false);
    try {
      await sendToNewSessionEntry(
        forAgent,
        key,
        targetSessionId,
        content,
        newSession ? "direct" : "manual",
      );
    } catch (exc) {
      setAutoEntryError(describeApiError(exc));
    } finally {
      autoEntryPickingRef.current = false;
    }
  }

  function openAutoEntry() {
    if (!agentId) return;
    setView("chat");
    setSidebarOpen(false);
    setCommandReply(null);
    setFocus(null);
    setError("");
    setAutoRouteEnabled(true);
    setAutoEntryError("");
    setAutoEntryDirectError("");
    setAutoEntryPickerOpen(false);
    sessionIdRef.current = "";
    setSessionId("");
    pushPath(pathForView("chat", "", agentIdRef.current));
  }

  // A send request is pending per session, so turns in other sessions (and in
  // other agents' view of the same "new chat" lane) never lock this composer.
  function markPending(key: string) {
    if (pendingSessionsRef.current[key]) return;
    pendingSessionsRef.current = { ...pendingSessionsRef.current, [key]: true };
    setPendingSessions(pendingSessionsRef.current);
  }

  function clearPending(key: string) {
    if (!pendingSessionsRef.current[key]) return;
    const next = { ...pendingSessionsRef.current };
    delete next[key];
    pendingSessionsRef.current = next;
    setPendingSessions(next);
  }

  function addAttachmentFor(key: string, file: Attachment) {
    setAttachmentsByKey((current) => {
      const list = current[key] ?? [];
      if (list.some((item) => item.path === file.path)) return current;
      return { ...current, [key]: [...list, file] };
    });
  }

  function removeAttachmentFor(key: string, path: string) {
    setAttachmentsByKey((current) => {
      const list = current[key];
      if (!list) return current;
      return { ...current, [key]: list.filter((item) => item.path !== path) };
    });
  }

  function clearAttachmentsFor(key: string) {
    setAttachmentsFor(key, []);
  }

  function clearRetryTimer(id: string) {
    const timer = retryTimersRef.current.get(id);
    if (timer === undefined) return;
    window.clearTimeout(timer);
    retryTimersRef.current.delete(id);
  }

  function clearTranscriptRetry(id: string) {
    const timer = transcriptRetryRef.current.get(id);
    if (timer === undefined) return;
    window.clearTimeout(timer);
    transcriptRetryRef.current.delete(id);
  }

  function closeStream(id: string) {
    clearRetryTimer(id);
    const deferred = deferredRefreshRef.current.get(id);
    if (deferred !== undefined) {
      window.clearTimeout(deferred);
      deferredRefreshRef.current.delete(id);
    }
    const source = streamsRef.current.get(id);
    if (!source) return;
    streamsRef.current.delete(id);
    source.close();
    // The live stream was this session's active turn.
    delete activeTurnRef.current[id];
  }

  function closeAllStreams() {
    streamGenerationRef.current += 1;
    lastEventIndexRef.current = {};
    reconnectAttemptsRef.current = {};
    const ids = new Set([
      ...streamsRef.current.keys(),
      ...retryTimersRef.current.keys(),
      ...deferredRefreshRef.current.keys(),
      ...transcriptRetryRef.current.keys(),
    ]);
    for (const id of Array.from(ids)) {
      closeStream(id);
      clearTranscriptRetry(id);
    }
  }

  function attachIfBusy(id: string) {
    if (!id || streamsRef.current.has(id)) return;
    const row = sessionsRef.current.find((item) => item.id === id);
    if (row?.busy) openStream(id);
  }

  function applyStreamEvent(
    forSession: string,
    source: EventSource,
    event: TurnStreamEvent,
  ) {
    switch (event.type) {
      case "assistant_delta":
        updateLive(forSession, (current) => ({
          ...current,
          streamText: current.streamText + event.delta,
          notice: "",
        }));
        break;
      case "round_start":
        updateLive(forSession, (current) => ({
          ...current,
          rounds: [...current.rounds, { reasoning: "", tools: [] }],
          notice: "",
        }));
        break;
      case "reasoning_delta":
        updateLive(forSession, (current) => ({
          ...current,
          rounds: withLastRound(current.rounds, (round) => ({
            ...round,
            reasoning: round.reasoning + event.delta,
          })),
          notice: "",
        }));
        break;
      case "tool_call":
        updateLive(forSession, (current) => ({
          ...current,
          rounds: withLastRound(current.rounds, (round) => ({
            ...round,
            tools: [
              ...round.tools,
              {
                id: event.id ?? "",
                name: event.name,
                input: event.input ?? null,
              },
            ],
          })),
          artifacts: event.artifact
            ? mergeArtifact(current.artifacts, event.artifact)
            : current.artifacts,
          notice: "",
        }));
        break;
      case "subagent_text": {
        const parent = event.parent_tool_use_id;
        updateLive(forSession, (current) => {
          const existing = current.subagents[parent] ?? emptySubagent(parent);
          return {
            ...current,
            subagents: {
              ...current.subagents,
              [parent]: { ...existing, text: existing.text + event.text },
            },
            notice: "",
          };
        });
        break;
      }
      case "subagent_tool_call": {
        const parent = event.parent_tool_use_id;
        updateLive(forSession, (current) => {
          const existing = current.subagents[parent] ?? emptySubagent(parent);
          return {
            ...current,
            subagents: {
              ...current.subagents,
              [parent]: {
                ...existing,
                tools: [
                  ...existing.tools,
                  {
                    id: event.id ?? "",
                    name: event.name,
                    input: event.input ?? null,
                  },
                ],
              },
            },
            artifacts: event.artifact
              ? mergeArtifact(current.artifacts, event.artifact)
              : current.artifacts,
            notice: "",
          };
        });
        break;
      }
      case "task_started":
      case "task_progress":
      case "task_updated":
      case "task_notification": {
        // The session event stream is authoritative; the turn stream only
        // fills in while that stream is disconnected.
        if (sessionEventsRef.current[forSession]) break;
        updateTasks(forSession, (current) =>
          applyTaskEvent(current, event),
        );
        break;
      }
      case "turn_end": {
        if (streamsRef.current.get(forSession) !== source) return;
        const endedTurnId = activeTurnRef.current[forSession] ?? null;
        const singleTurnCancel = event.scope === "turn";
        delete activeTurnRef.current[forSession];
        closeStream(forSession);
        if (event.status === "failed") {
          updateLive(forSession, (current) => ({
            ...current,
            notice: event.error || "本轮执行失败。",
          }));
        } else if (event.status === "cancelled") {
          updateLive(forSession, (current) => ({
            ...current,
            notice: singleTurnCancel ? "已撤回排队消息。" : "已停止当前任务。",
          }));
        }
        void finishTurn(
          forSession,
          event.status ?? null,
          endedTurnId,
          singleTurnCancel,
        );
        const owner = sessionAgentRef.current[forSession] ?? agentIdRef.current;
        if (owner) refreshClaudeCommands(owner);
        break;
      }
    }
  }

  function bindStreamSource(forSession: string, source: EventSource) {
    source.onmessage = (message) => {
      let event: TurnStreamEvent;
      try {
        event = JSON.parse(message.data) as TurnStreamEvent;
      } catch {
        return;
      }
      if (message.lastEventId !== "") {
        const index = Number(message.lastEventId);
        if (Number.isFinite(index)) {
          lastEventIndexRef.current[forSession] = index;
          reconnectAttemptsRef.current[forSession] = 0;
        }
      }
      applyStreamEvent(forSession, source, event);
    };
    source.onopen = () => {
      updateLive(forSession, (current) =>
        current.notice === RECONNECT_NOTICE ||
        current.notice === RECONNECT_LOST_NOTICE
          ? { ...current, notice: "" }
          : current,
      );
    };
  }

  function openStream(forSession: string, turnId?: string, after = 0) {
    // One subscription per turn: re-subscribing replays the stream buffer and
    // would append the same deltas twice.
    if (streamsRef.current.has(forSession)) return;
    closeStream(forSession);
    if (!sessionAgentRef.current[forSession]) {
      sessionAgentRef.current[forSession] = agentIdRef.current;
    }
    const resuming = after > 0;
    lastEventIndexRef.current[forSession] = resuming ? after - 1 : -1;
    const source = new EventSource(
      api.sessionStreamUrl(forSession, turnId, after),
    );
    streamsRef.current.set(forSession, source);
    if (turnId) activeTurnRef.current[forSession] = turnId;
    else delete activeTurnRef.current[forSession];
    updateLive(forSession, (current) =>
      resuming
        ? { ...current, tracking: true }
        : {
            ...current,
            tracking: true,
            streamText: "",
            rounds: [],
            subagents: {},
            artifacts: [],
          },
    );
    bindStreamSource(forSession, source);

    source.onerror = () => {
      if (streamsRef.current.get(forSession) !== source) return;
      const reconnectTurnId = activeTurnRef.current[forSession] ?? null;
      const attachMode = reconnectTurnId === null;
      const attempt = (reconnectAttemptsRef.current[forSession] ?? 0) + 1;
      reconnectAttemptsRef.current[forSession] = attempt;
      closeStream(forSession);
      void reconnectStream(forSession, reconnectTurnId, attachMode, attempt);
    };
  }

  function applySessionTaskEvent(
    forSession: string,
    event: SessionTaskEvent,
  ) {
    if (event.type === "tasks_snapshot") {
      const next: Record<string, LiveTask> = {};
      for (const task of event.tasks) {
        next[task.task_id] = sessionTaskToLive(task);
      }
      replaceTasks(forSession, next);
      return;
    }
    if (event.type === "task_removed") {
      removeTask(forSession, event.task_id);
      return;
    }
    updateTasks(forSession, (current) => applyTaskEvent(current, event));
  }

  function closeSessionEvents(forSession: string) {
    const source = sessionEventsRef.current[forSession];
    if (source) {
      source.close();
      delete sessionEventsRef.current[forSession];
    }
    delete sessionEventRetryRef.current[forSession];
  }

  function closeAllSessionEvents() {
    for (const id of Object.keys(sessionEventsRef.current)) {
      closeSessionEvents(id);
    }
    sessionEventRetryRef.current = {};
  }

  function openSessionEvents(forSession: string) {
    if (sessionEventsRef.current[forSession]) return;
    const source = new EventSource(api.sessionEventsUrl(forSession));
    sessionEventsRef.current[forSession] = source;
    source.onopen = () => {
      if (sessionEventsRef.current[forSession] === source) {
        delete sessionEventRetryRef.current[forSession];
      }
    };
    source.onmessage = (message) => {
      let event: SessionTaskEvent;
      try {
        event = JSON.parse(message.data) as SessionTaskEvent;
      } catch {
        return;
      }
      applySessionTaskEvent(forSession, event);
    };
    source.onerror = () => {
      if (sessionEventsRef.current[forSession] !== source) return;
      source.close();
      delete sessionEventsRef.current[forSession];
      const attempt = (sessionEventRetryRef.current[forSession] ?? 0) + 1;
      sessionEventRetryRef.current[forSession] = attempt;
      const delay = Math.min(1000 * 2 ** Math.min(attempt, 4), 15000);
      window.setTimeout(() => {
        if (authedRef.current && sessionIdRef.current === forSession) {
          openSessionEvents(forSession);
        }
      }, delay);
    };
  }

  async function reconnectStream(
    forSession: string,
    turnId: string | null,
    attachMode: boolean,
    attempt: number,
  ) {
    if (streamsRef.current.has(forSession)) return;
    let status: {
      turn_id: string | null;
      busy: boolean;
      alive: boolean;
    } | null = null;
    const generation = streamGenerationRef.current;
    try {
      status = await api.getSessionTurn(forSession, turnId ?? undefined);
    } catch {
      status = null;
    }
    if (generation !== streamGenerationRef.current) return;
    // A send, attach, or queued-turn handoff may have opened a stream while
    // the probe was in flight; never let a stale probe clobber that stream.
    if (streamsRef.current.has(forSession)) return;
    if (status && attachMode) {
      if (status.busy) {
        if (attempt > MAX_STREAM_RETRIES) {
          abandonStream(forSession);
          return;
        }
        scheduleStreamAttach(forSession, attempt);
      } else {
        reconnectAttemptsRef.current[forSession] = 0;
        updateLive(forSession, (current) => ({
          ...current,
          tracking: false,
          notice:
            current.notice === RECONNECT_NOTICE ||
            current.notice === RECONNECT_LOST_NOTICE
              ? ""
              : current.notice,
        }));
        void refreshTranscript(forSession);
      }
      return;
    }
    if (status && turnId && status.alive) {
      if (attempt > MAX_STREAM_RETRIES) {
        abandonStream(forSession);
        return;
      }
      scheduleStreamReconnect(forSession, turnId, attempt);
      return;
    }
    if (status && turnId) {
      // The turn ended (or its stream was evicted) while disconnected.
      reconnectAttemptsRef.current[forSession] = 0;
      updateLive(forSession, (current) => ({
        ...current,
        tracking: false,
        notice: current.notice === RECONNECT_NOTICE ? "" : current.notice,
      }));
      void refreshTranscript(forSession).then(() => {
        if (generation !== streamGenerationRef.current) return;
        // No turn_end reached this tab; retire its optimistic question here so
        // it cannot linger after the refreshed answer (see finishTurn).
        dropPendingForTurn(forSession, turnId);
        if (status?.busy && !streamsRef.current.has(forSession)) {
          scheduleStreamAttach(forSession, attempt);
        }
      });
      return;
    }
    if (attempt > MAX_STREAM_RETRIES) {
      abandonStream(forSession);
      return;
    }
    scheduleStreamProbe(forSession, turnId, attachMode, attempt + 1);
  }

  function clearStreamRetry(forSession: string) {
    const timer = retryTimersRef.current.get(forSession);
    if (timer === undefined) return;
    window.clearTimeout(timer);
    retryTimersRef.current.delete(forSession);
  }

  function scheduleStreamRetry(
    forSession: string,
    attempt: number,
    run: () => void,
  ) {
    updateLive(forSession, (current) => ({
      ...current,
      notice: RECONNECT_NOTICE,
    }));
    clearStreamRetry(forSession);
    const delay = Math.min(500 * 2 ** Math.min(attempt, 4), 5000);
    const timer = window.setTimeout(() => {
      if (retryTimersRef.current.get(forSession) === timer) {
        retryTimersRef.current.delete(forSession);
      }
      if (streamsRef.current.has(forSession)) return;
      run();
    }, delay);
    retryTimersRef.current.set(forSession, timer);
  }

  function scheduleStreamAttach(forSession: string, attempt: number) {
    scheduleStreamRetry(forSession, attempt, () => openStream(forSession));
  }

  function scheduleStreamReconnect(
    forSession: string,
    turnId: string,
    attempt: number,
  ) {
    scheduleStreamRetry(forSession, attempt, () => {
      const after = (lastEventIndexRef.current[forSession] ?? -1) + 1;
      openStream(forSession, turnId, after);
    });
  }

  function scheduleStreamProbe(
    forSession: string,
    turnId: string | null,
    attachMode: boolean,
    attempt: number,
  ) {
    scheduleStreamRetry(forSession, attempt, () => {
      void reconnectStream(forSession, turnId, attachMode, attempt);
    });
  }

  function abandonStream(forSession: string) {
    reconnectAttemptsRef.current[forSession] = 0;
    updateLive(forSession, (current) => ({
      ...current,
      tracking: false,
      notice: RECONNECT_LOST_NOTICE,
    }));
    void refreshTranscript(forSession);
  }

  /**
   * A queued turn may not be the registry's current turn the instant the
   * previous one ends, so attaching without a turn id can 409. Retry briefly
   * while keeping the lane marked as tracking.
   */
  function openStreamWithRetry(forSession: string, attempts = 10) {
    if (streamsRef.current.has(forSession)) return;
    closeStream(forSession);
    if (!sessionAgentRef.current[forSession]) {
      sessionAgentRef.current[forSession] = agentIdRef.current;
    }
    updateLive(forSession, (current) => ({ ...current, tracking: true }));
    let remaining = attempts - 1;

    const connect = () => {
      if (streamsRef.current.has(forSession)) return;
      const source = new EventSource(api.sessionStreamUrl(forSession));
      streamsRef.current.set(forSession, source);
      // Keep the lane marked as tracking across retry gaps.
      updateLive(forSession, (current) => ({ ...current, tracking: true }));
      let opened = false;
      // A listener (not `onopen`) so bindStreamSource's own open handler keeps
      // working alongside this one.
      source.addEventListener("open", () => {
        opened = true;
      });
      bindStreamSource(forSession, source);
      source.onerror = () => {
        if (streamsRef.current.get(forSession) !== source) return;
        closeStream(forSession);
        if (opened) {
          void refreshTranscript(forSession);
          return;
        }
        if (remaining <= 0) {
          updateLive(forSession, (current) => ({ ...current, tracking: false }));
          void refreshTranscript(forSession);
          return;
        }
        remaining -= 1;
        updateLive(forSession, (current) => ({ ...current, tracking: true }));
        const timer = window.setTimeout(() => {
          retryTimersRef.current.delete(forSession);
          connect();
        }, 500);
        retryTimersRef.current.set(forSession, timer);
      };
    };

    connect();
  }

  async function refreshTranscript(forSession: string, attempt = 0): Promise<void> {
    if (!forSession) return;
    // A manual reload supersedes any pending automatic transcript retry.
    clearTranscriptRetry(forSession);
    const requestId = (transcriptRequestRef.current[forSession] ?? 0) + 1;
    transcriptRequestRef.current[forSession] = requestId;
    setLoadingFor(forSession, true);
    let failure = "";
    let loaded: TranscriptMessage[] | null = null;
    try {
      const owner = sessionAgentRef.current[forSession] ?? agentIdRef.current;
      const list = await api.listSessionMessages(forSession, owner);
      if (transcriptRequestRef.current[forSession] !== requestId) return;
      const counts: Record<string, number> = {};
      for (const message of list) {
        if (message.role === "user") {
          counts[message.content] = (counts[message.content] ?? 0) + 1;
        }
      }
      transcriptUserCountsRef.current[forSession] = counts;
      settlePendingUsers(forSession, list);
      loaded = list;
      setMessagesFor(forSession, list);
      // The reloaded list is the SDK chain again; any earlier history the
      // user had loaded is gone, so the compaction note offers it once more.
      setEarlierBySession((state) => {
        if (!state[forSession]) return state;
        const next = { ...state };
        delete next[forSession];
        return next;
      });
      setLoadErrorFor(forSession, "");
      // Only a session owned by this agent (new, opened from its list, or
      // confirmed by that list) counts as loaded; an unknown deep link is not.
      const recordedOwner = sessionAgentRef.current[forSession];
      if (
        recordedOwner === agentIdRef.current ||
        sessionsRef.current.some((item) => item.id === forSession)
      ) {
        markSessionLoaded(forSession);
      }
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        // Session expired: the login screen is about to replace this lane, so
        // neither retry the request nor surface a load error.
      } else if (transcriptRequestRef.current[forSession] === requestId && attempt === 0) {
        // One quick automatic retry; a persistent failure exposes a manual
        // reload action instead of leaving the composer locked forever.
        const timer = window.setTimeout(() => {
          transcriptRetryRef.current.delete(forSession);
          void refreshTranscript(forSession, 1);
        }, 1000);
        transcriptRetryRef.current.set(forSession, timer);
      } else {
        failure = describeApiError(exc);
        setLoadErrorFor(forSession, failure);
      }
    } finally {
      if (transcriptRequestRef.current[forSession] !== requestId) return;
      setLoadingFor(forSession, false);
      const streaming = streamsRef.current.has(forSession);
      const followUp = followUpRef.current.has(forSession);
      updateLive(forSession, (current) => ({
        ...current,
        // A live stream owns these fields; reopening a busy session must not
        // wipe text the stream has already accumulated.
        streamText: streaming ? current.streamText : "",
        rounds: streaming ? current.rounds : [],
        subagents: streaming ? current.subagents : {},
        artifacts: streaming ? current.artifacts : [],
        notice: failure || current.notice,
        // Keep the lane marked while a queued turn is about to be attached.
        tracking: streaming || followUp,
        frozen:
          current.frozen && loaded && frozenReplyPersisted(loaded, current.frozen)
            ? null
            : current.frozen,
      }));
    }
  }

  async function finishTurn(
    forSession: string,
    status: "completed" | "failed" | "cancelled" | null,
    endedTurnId: string | null,
    singleTurnCancel = false,
  ) {
    const pending = pendingUsersRef.current[forSession] ?? [];
    const hasQueuedTurn =
      (queuedTurnsRef.current[sessionQueueKey(forSession)] ?? []).length > 0;
    if (pending.length > 0 || hasQueuedTurn) followUpRef.current.add(forSession);
    try {
      await refreshTranscript(forSession);
      await refreshSessions();
    } finally {
      followUpRef.current.delete(forSession);
    }
    // The turn may have spawned subagents and moved the context window.
    delete subagentsLoadedRef.current[forSession];
    setSubagentsBySession((current) => {
      if (!(forSession in current)) return current;
      const next = { ...current };
      delete next[forSession];
      return next;
    });
    void refreshContextUsage(forSession);
    if (endedTurnId) {
      // A failed/cancelled turn never wrote a transcript row; a completed turn
      // normally did, and the refresh above already dropped its pending copy by
      // content. The exception is a transcript compaction: history then starts
      // at the compact boundary, so the question's row falls out of the list
      // and content matching cannot retire the optimistic row — it would keep
      // rendering after the answer. Terminal turns must leave no ghost either
      // way; the error itself stays in the notice.
      dropPendingForTurn(forSession, endedTurnId);
      // Known edge: a no-turn-id fallback attach cannot attribute its pending
      // rows here; they are reconciled by a later transcript refresh.
    }
    if (status === "cancelled" && !singleTurnCancel) {
      // Interrupt drains queued turns too, so their ids will never run. A
      // single queued-turn cancel (`scope: "turn"`) leaves the rest queued;
      // its own pending row was already removed above.
      const key = sessionQueueKey(forSession);
      for (const queuedId of queuedTurnsRef.current[key] ?? []) {
        dropPendingForTurn(forSession, queuedId);
      }
      clearQueuedTurns(forSession);
    }
    const nextTurnId = shiftQueuedTurn(forSession);
    if (nextTurnId) {
      markPendingTurnActive(forSession, nextTurnId);
      openStream(forSession, nextTurnId);
      return;
    }
    const stillQueued = (pendingUsersRef.current[forSession] ?? []).some(
      (item) => item.queued,
    );
    if (stillQueued && status !== "failed" && status !== "cancelled") {
      // A queued send whose POST response (and turn id) has not landed yet.
      openStreamWithRetry(forSession);
      return;
    }
    if (!streamsRef.current.has(forSession)) {
      // A poll/attach may have opened the next stream while this function was
      // awaiting; never mark that live lane as not tracking.
      updateLive(forSession, (current) => ({ ...current, tracking: false }));
    }
    if (
      (status === "completed" || status === "failed") &&
      shouldMarkUnread(forSession)
    ) {
      markUnread(forSession, status === "completed" ? "done" : "failed");
    }
    if (forSession === sessionIdRef.current) attachIfBusy(forSession);
  }

  useEffect(() => {
    if (!sessionId) return;
    if (document.visibilityState === "visible" && document.hasFocus()) {
      clearUnread(sessionId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  useEffect(() => {
    if (!sessionId || !agentId) return;
    openSessionEvents(sessionId);
    return () => closeSessionEvents(sessionId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agentId, sessionId]);

  useEffect(() => {
    if (!sessionId || !agentId) return;
    void refreshContextUsage(sessionId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agentId, sessionId]);

  useEffect(() => {
    const clearActive = () => {
      const id = sessionIdRef.current;
      if (id) clearUnread(id);
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") clearActive();
    };
    window.addEventListener("focus", clearActive);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.removeEventListener("focus", clearActive);
      document.removeEventListener("visibilitychange", onVisible);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const count = sessions.reduce(
      (total, session) => total + (unreadBySession[session.id] ? 1 : 0),
      0,
    );
    document.title =
      count > 0 ? `(${count}) Agent Command Center` : "Agent Command Center";
  }, [sessions, unreadBySession]);

  useEffect(() => {
    const key = sessionKey(agentId, sessionId);
    draftKeyRef.current = key;
    setDraft(draftsRef.current[key] ?? "");
  }, [agentId, sessionId]);

  useEffect(() => {
    if (view !== "chat" || sessionId) return;
    setAutoRouteEnabled(true);
    setAutoEntryError("");
    setAutoEntryDirectError("");
    setAutoEntryPickerOpen(false);
  }, [agentId, sessionId, view]);

  useEffect(() => {
    if (autoEntryResumedRef.current) return;
    if (!auth || !agentId || view !== "chat" || sessionId) return;
    autoEntryResumedRef.current = true;
    resumePendingAutoRoute();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth, agentId, view, sessionId]);

  useEffect(() => {
    if (!sidebarOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSidebarOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [sidebarOpen]);

  useEffect(() => {
    const isEditable = (el: Element | null): boolean =>
      el instanceof HTMLElement &&
      (el.isContentEditable ||
        ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
    // iOS 26 can leave the page scrolled and the visual viewport stuck at the
    // keyboard size after dismissal. Scrolling back forces the browser to
    // settle the viewport again.
    const resetViewport = () => {
      window.scrollTo(0, 0);
      window.setTimeout(() => window.scrollTo(0, 0), 120);
      window.setTimeout(() => window.scrollTo(0, 0), 400);
    };
    // 点输入框以外的地方收起键盘并复位视口。
    const onPointerDown = (event: PointerEvent) => {
      const active = document.activeElement;
      if (!(active instanceof HTMLElement) || !isEditable(active)) return;
      const composer = active.closest(".composer");
      if (!composer) return;
      const target = event.target as Node | null;
      if (target && composer.contains(target)) return;
      active.blur();
      resetViewport();
    };
    const onFocusOut = () => {
      window.setTimeout(() => {
        if (!isEditable(document.activeElement)) resetViewport();
      }, 0);
    };
    const onVisibilityChange = () => {
      if (
        document.visibilityState === "visible" &&
        !isEditable(document.activeElement)
      ) {
        resetViewport();
      }
    };
    document.addEventListener("pointerdown", onPointerDown, true);
    document.addEventListener("focusout", onFocusOut);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown, true);
      document.removeEventListener("focusout", onFocusOut);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  function pushPath(path: string) {
    if (window.location.pathname !== path) {
      window.history.pushState(null, "", path);
    }
  }

  function navigate(next: View, nextSessionId: string = sessionIdRef.current) {
    setView(next);
    setSessionId(nextSessionId);
    setSidebarOpen(false);
    pushPath(pathForView(next, nextSessionId, agentIdRef.current));
  }

  function openView(next: View) {
    navigate(next);
  }

  /** Switch agents without ever pairing an old session id with the new agent. */
  function changeAgent(next: string) {
    if (!next || next === agentId) return;
    sessionIdRef.current = "";
    setSessionId("");
    setFocus(null);
    setCommandReply(null);
    setAgentId(next);
  }

  // Keep the address bar in step with derived state (agent choice, session
  // auto-selection, deep-link fallback) without stacking a history entry for
  // every change.
  useEffect(() => {
    if (!auth || !agentId) return;
    // After an expiry bounce the remembered session decides the address bar;
    // don't strip it before the post-login session list lands on it.
    if (loginRestoreRef.current && !sessionId) return;
    const path = pathForView(view, sessionId, agentId);
    if (window.location.pathname !== path) {
      window.history.replaceState(null, "", path);
    }
  }, [auth, agentId, view, sessionId]);

  useEffect(() => {
    if (isFeaturesView(view)) {
      setLastFeaturesView(view);
    }
  }, [view]);

  useEffect(() => {
    agentsRef.current = agents;
  }, [agents]);

  useEffect(() => {
    const onPopState = () => {
      const route = parsePath(window.location.pathname);
      if (!route) {
        window.history.replaceState(
          null,
          "",
          pathForView("chat", "", agentIdRef.current),
        );
        setView("chat");
        setSessionId("");
        return;
      }
      setSidebarOpen(false);
      if (route.view === "chat") {
        setFocus(null);
        setCommandReply(null);
      }
      const switchingAgent =
        Boolean(route.agentId) &&
        route.agentId !== agentIdRef.current &&
        agentsRef.current.some((item) => item.id === route.agentId);
      if (switchingAgent) {
        // The agent effect clears the session; hand the URL's session to the
        // session-list load so it can reopen under the agent it belongs to.
        restoreSessionRef.current = route.view === "chat" ? route.sessionId : "";
        sessionIdRef.current = "";
        setSessionId("");
        setAgentId(route.agentId);
      } else if (route.view === "chat") {
        setSessionId(route.sessionId);
      }
      setView(route.view);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  function reloadSession(id: string) {
    if (!id) return;
    void refreshTranscript(id).then(() => {
      if (sessionIdRef.current === id) attachIfBusy(id);
    });
  }

  function refreshClaudeCommands(forAgent: string) {
    void api
      .getSlashCommands(forAgent)
      .then((result) => {
        if (agentIdRef.current === forAgent) setClaudeCommands(result.commands);
      })
      .catch(() => {
        // The palette keeps the platform commands; commands fill in after a turn.
      });
  }

  function openSession(id: string) {
    clearUnread(id);
    setLiveBySession((current) => {
      const session = current[id];
      if (!session?.frozen) return current;
      return { ...current, [id]: { ...session, frozen: null } };
    });
    setFocus(null);
    setCommandReply(null);
    if (!id) {
      navigate("chat", "");
      void refreshSessions();
      return;
    }
    // The cron page can open a session the sidebar has not listed yet.
    sessionAgentRef.current[id] = agentId;
    if (id === sessionIdRef.current && view === "chat") {
      // Clicking the current session is the retry affordance for a transcript
      // that failed to load (setSessionId would be a no-op).
      reloadSession(id);
    } else {
      navigate("chat", id);
    }
    void refreshSessions();
  }

  useEffect(() => {
    setUnauthorizedHandler(handleUnauthorized);
    void bootstrap().catch((exc) => {
      authedRef.current = false;
      setError(describeApiError(exc));
      setAuth(false);
    });
    return () => {
      setUnauthorizedHandler(null);
      closeAllStreams();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    agentIdRef.current = agentId;
    storeAgent(agentId);
    // Drop the previous agent's session before its view can appear under the
    // new agent. Live turns of other sessions keep streaming in the background.
    sessionIdRef.current = "";
    setSessionId("");
    setSessions([]);
    sessionsRef.current = [];
    setMessagesBySession({});
    setLoadingBySession({});
    setError("");
    setCommandReply(null);
    setFocus(null);
    pendingSessionsRef.current = {};
    setPendingSessions({});
    if (!auth || !agentId) {
      sessionsRequestRef.current += 1;
      setClaudeCommands([]);
      return;
    }
    setClaudeCommands([]);
    void loadSessions(agentId).catch((exc) => {
      loginRestoreRef.current = false;
      setAgentError(describeApiError(exc), agentId);
    });
    refreshClaudeCommands(agentId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth, agentId]);

  useEffect(() => {
    sessionIdRef.current = sessionId;
    setError("");
    if (!agentId || !sessionId) return;
    if (
      !sessionAgentRef.current[sessionId] &&
      sessionsRef.current.some((item) => item.id === sessionId)
    ) {
      // Only record ownership once the agent's session list confirms it; a
      // deep link can name a session of another agent.
      sessionAgentRef.current[sessionId] = agentId;
    }
    const owner = sessionAgentRef.current[sessionId];
    if (owner && owner !== agentId) return;
    if (skipRefreshRef.current.delete(sessionId)) {
      // A brand-new turn already streams; keep its optimistic user message
      // rather than replacing the lane with a possibly empty transcript.
      setLoadingFor(sessionId, false);
      return;
    }
    void refreshTranscript(sessionId).then(() => {
      if (sessionIdRef.current === sessionId) attachIfBusy(sessionId);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId, agentId]);

  async function bootstrap() {
    const me = await api.me();
    if (!me.authenticated) {
      authedRef.current = false;
      loginRestoreRef.current = false;
      setAuth(false);
      return;
    }
    authedRef.current = true;
    setLoginNotice("");
    setAuth(true);
    await loadWorkspace();
    await loadSkills().catch(() => undefined);
  }

  function handleUnauthorized() {
    if (!authedRef.current) return;
    authedRef.current = false;
    // Remember the session so the post-login bootstrap lands back on it.
    if (sessionIdRef.current) {
      restoreSessionRef.current = sessionIdRef.current;
      loginRestoreRef.current = true;
    }
    closeAllStreams();
    closeAllSessionEvents();
    setLoginNotice("登录已过期，请重新登录");
    setAuth(false);
  }

  async function loadSkills() {
    try {
      const catalog = await api.listSkills();
      setSkills(catalog.skills);
      setSkillsErrors(catalog.errors);
    } catch (exc) {
      setSkillsErrors([describeApiError(exc)]);
      throw exc;
    }
  }

  function refreshSkills() {
    return Promise.all([
      loadSkills().catch(() => undefined),
      loadWorkspace().catch(() => undefined),
    ]).then(() => undefined);
  }

  async function loadWorkspace() {
    const [agentList, providerList] = await Promise.all([api.listAgents(), api.listProviders()]);
    setAgents(agentList);
    setProviders(providerList);
    if (agentList.length === 0) {
      setNewAgentOpen(true);
      return;
    }
    const storedAgent = readStoredAgent();
    setAgentId((current) => {
      if (current && agentList.some((item) => item.id === current)) return current;
      if (storedAgent && agentList.some((item) => item.id === storedAgent)) return storedAgent;
      return agentList[0].id;
    });
  }

  function registerSessionOwner(list: SessionSummary[], forAgent: string) {
    const current = sessionIdRef.current;
    if (current && list.some((item) => item.id === current)) {
      sessionAgentRef.current[current] = forAgent;
    }
  }

  async function loadSessions(forAgent: string) {
    const requestId = ++sessionsRequestRef.current;
    const list = await api.listSessions(forAgent);
    if (requestId !== sessionsRequestRef.current || forAgent !== agentIdRef.current) return;
    loginRestoreRef.current = false;
    registerSessionOwner(list, forAgent);
    applySessions(mergeLiveSession(list));
    if (list.length === 0) {
      restoreSessionRef.current = "";
      sessionIdRef.current = "";
      setSessionId("");
      return;
    }
    if (list.some((item) => item.id === sessionIdRef.current)) {
      restoreSessionRef.current = "";
      return;
    }
    const restore = restoreSessionRef.current;
    restoreSessionRef.current = "";
    // A fresh open (no session in the URL) lands on the auto entry; only an
    // explicit restore target re-opens a session automatically.
    if (!sessionIdRef.current && !restore) return;
    const target = restore && list.some((item) => item.id === restore) ? restore : "";
    if (!target) {
      sessionIdRef.current = "";
      setSessionId("");
      return;
    }
    sessionAgentRef.current[target] = forAgent;
    sessionIdRef.current = target;
    setSessionId(target);
  }

  async function refreshSessions() {
    const forAgent = agentIdRef.current;
    if (!forAgent) return;
    try {
      const list = await api.listSessions(forAgent);
      if (forAgent !== agentIdRef.current) return;
      registerSessionOwner(list, forAgent);
      applySessions(mergeLiveSession(list));
    } catch {
      // Keep the current list on a transient refresh failure.
    }
  }

  useEffect(() => {
    if (!auth || !agentId) return;
    let cancelled = false;
    let inFlight = false;

    const tick = async () => {
      if (cancelled || inFlight || document.visibilityState === "hidden") return;
      const forAgent = agentIdRef.current;
      if (!forAgent) return;
      inFlight = true;
      try {
        const list = await api.listSessions(forAgent);
        if (cancelled || forAgent !== agentIdRef.current) return;
        const current = sessionIdRef.current;
        const wasBusy = sessionsRef.current.find((item) => item.id === current)?.busy ?? false;
        registerSessionOwner(list, forAgent);
        applySessions(mergeLiveSession(list));
        if (!current) return;
        const row = list.find((item) => item.id === current);
        if (row?.busy) {
          attachIfBusy(current);
        } else if (wasBusy && !streamsRef.current.has(current)) {
          // The turn finished while this tab was not attached; sync the lane.
          void refreshTranscript(current);
        }
      } catch {
        // A transient failure keeps the existing sidebar and live view.
      } finally {
        inFlight = false;
      }
    };

    const timer = window.setInterval(() => void tick(), SIDEBAR_POLL_MS);
    const onVisible = () => {
      if (document.visibilityState === "visible") void tick();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auth, agentId]);

  // Warm the lazy page chunks after the chat is interactive so switching
  // pages does not wait on a download.
  useEffect(() => {
    if (!auth) return;
    const connection = (
      navigator as Navigator & { connection?: { saveData?: boolean } }
    ).connection;
    if (connection?.saveData) return;
    const prefetch = () => {
      for (const load of Object.values(PAGE_LOADERS)) {
        void load().catch(() => undefined);
      }
    };
    if (typeof window.requestIdleCallback === "function") {
      const id = window.requestIdleCallback(prefetch, { timeout: 3000 });
      return () => window.cancelIdleCallback(id);
    }
    const timer = window.setTimeout(prefetch, 2000);
    return () => window.clearTimeout(timer);
  }, [auth]);

  async function runCommand(
    command: string,
    sendKey: string,
  ): Promise<CommandOutcome> {
    if (commandPendingRef.current) return { outcome: "error" };
    const targetAgentId = agentId;
    const targetSessionId = sessionIdRef.current;
    commandPendingRef.current = true;
    setError("");
    clearLiveNotice(targetSessionId);
    setCommandReply(null);
    setDraftFor(sendKey, "");
    try {
      const response = await api.runChatCommand({
        agent_id: targetAgentId,
        session_id: targetSessionId || null,
        command,
      });
      if (targetAgentId !== agentIdRef.current) return { outcome: "error" };
      if (response.forward) {
        return { outcome: "forward", command: response.command };
      }
      const startsNew = response.command === "/new" || response.command === "/clear";
      if (startsNew) newSession();
      setCommandReply({
        key: sessionKey(targetAgentId, startsNew ? "" : targetSessionId),
        command: response.command,
        text: response.reply,
      });
      if (response.command === "/stop") {
        // The runtime drops queued turns; their optimistic user rows and ids
        // must go too.
        if (targetSessionId) {
          dropPendingUsers(targetSessionId);
          clearQueuedTurns(targetSessionId);
        }
        void refreshSessions();
      }
      return { outcome: "handled" };
    } catch (exc) {
      setSessionError(describeApiError(exc), targetSessionId);
      setDraftFor(sendKey, command);
      return { outcome: "error" };
    } finally {
      commandPendingRef.current = false;
    }
  }

  async function send(
    target: SessionTarget | null,
    attachments: Attachment[] = [],
    textOverride?: string,
  ): Promise<boolean> {
    const resolvedSend = resolveSend(
      target,
      { agentId: agentIdRef.current || agentId, sessionId: sessionIdRef.current },
      draftsRef.current,
      textOverride,
    );
    const sendAgentId = resolvedSend.agentId;
    const sendSessionId = resolvedSend.sessionId;
    const isCurrentLane =
      sendAgentId === (agentIdRef.current || agentId) &&
      sendSessionId === sessionIdRef.current;
    const sendKey = resolvedSend.key;
    let text = resolvedSend.text;
    const quoteText = (quotesByKey[sendKey] ?? "").trim();
    if ((!text && attachments.length === 0 && !quoteText) || !sendAgentId) {
      return false;
    }
    if (isBareSlashCommand(text)) {
      const result = await runCommand(text, sendKey);
      if (result.outcome !== "forward") return result.outcome === "handled";
      // Use Claude Code's canonical command spelling for the turn.
      text = result.command;
    }
    const wasNew = !sendSessionId;
    if (!wasNew && !loadedSessionsRef.current.has(sendSessionId)) {
      // A send before the first transcript load would baseline at 0 and let a
      // same-text history row swallow the new pending message.
      setError("会话加载中，请稍候");
      return false;
    }
    if (pendingSessionsRef.current[sendKey]) return false;
    setCommandReply(null);
    const attachmentBlock = attachments
      .map((file) => `- ${file.name}（工作区路径：${file.path}，大小：${file.size} 字节）`)
      .join("\n");
    const quoteBlock = quoteText
      ? quoteText.split("\n").map((line) => `> ${line}`).join("\n")
      : "";
    // The attachment header must stay first so the UI can parse files on reload.
    const body = [quoteBlock, text].filter(Boolean).join("\n\n");
    const content = attachmentBlock
      ? `附件已上传到工作区：\n${attachmentBlock}${body ? `\n\n${body}` : ""}`
      : body;
    const targetSessionId = sendSessionId || newSessionId();
    const newKey = sessionKey(sendAgentId, targetSessionId);
    const alreadyStreaming = streamsRef.current.has(targetSessionId);
    sessionAgentRef.current[targetSessionId] = sendAgentId;
    setError("");
    clearLiveNotice(targetSessionId);
    markPending(sendKey);
    if (wasNew) markPending(newKey);
    setDraftFor(sendKey, "");
    const optimisticId = `local-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    pushPendingUser(targetSessionId, {
      id: optimisticId,
      content,
      turnId: null,
      queued: alreadyStreaming,
    });
    if (wasNew) {
      // A background send (an origin session the user has left) must not yank
      // the view to the new session; only show it when it is the current lane.
      if (isCurrentLane) {
        // Show the new session, its URL and its optimistic question immediately;
        // the POST only fills in the turn id.
        skipRefreshRef.current.add(targetSessionId);
        markSessionLoaded(targetSessionId);
        sessionIdRef.current = targetSessionId;
        setSessionId(targetSessionId);
        applySessions([
          {
            id: targetSessionId,
            title: "新会话",
            last_modified: Date.now(),
            channel_type: null,
            channel_name: null,
            busy: true,
            archived: false,
          },
          ...sessionsRef.current.filter((item) => item.id !== targetSessionId),
        ]);
      }
    }
    if (!alreadyStreaming) {
      updateLive(targetSessionId, () => ({ ...EMPTY_LIVE, tracking: true }));
    }
    try {
      const response = await api.sendMessage({
        agent_id: sendAgentId,
        session_id: targetSessionId,
        content,
      });
      bindPendingTurn(targetSessionId, optimisticId, response.turn_id);
      clearAttachmentsFor(sendKey);
      clearQuoteFor(sendKey);
      const stillCurrentAgent = sendAgentId === agentIdRef.current;
      if (!stillCurrentAgent) {
        // The user switched agents while this send was in flight. The turn
        // belongs to the original agent; never surface it in the new view.
        skipRefreshRef.current.delete(targetSessionId);
        if (streamsRef.current.has(targetSessionId)) {
          enqueueTurn(targetSessionId, response.turn_id);
        }
        return true;
      }
      if (streamsRef.current.has(targetSessionId)) {
        // Another turn is still streaming in this lane; its turn_end will
        // subscribe to this explicit turn id, so keep the current stream.
        setPendingQueued(targetSessionId, optimisticId, true);
        enqueueTurn(targetSessionId, response.turn_id);
        const waiting = (pendingUsersRef.current[targetSessionId] ?? []).filter(
          (item) => item.queued,
        ).length;
        updateLive(targetSessionId, (current) => ({
          ...current,
          notice: queuedNotice(waiting),
        }));
      } else {
        markPendingTurnActive(targetSessionId, response.turn_id);
        openStream(targetSessionId, response.turn_id);
      }
      void refreshSessions();
      return true;
    } catch (exc) {
      removePendingUser(targetSessionId, optimisticId);
      setDraftFor(sendKey, text);
      skipRefreshRef.current.delete(targetSessionId);
      if (!alreadyStreaming) {
        updateLive(targetSessionId, (current) => ({ ...current, tracking: false }));
      }
      if (wasNew && sessionIdRef.current === targetSessionId) {
        // Roll back only if this new session is still the one on screen.
        if (restoreSessionRef.current === targetSessionId) {
          // The server never created this session; don't send the post-login
          // restore chasing an optimistic id.
          restoreSessionRef.current = "";
          loginRestoreRef.current = false;
        }
        sessionIdRef.current = "";
        setSessionId("");
        delete sessionAgentRef.current[targetSessionId];
        forgetPendingUsers(targetSessionId);
        setLiveBySession((current) => {
          if (!current[targetSessionId]) return current;
          const next = { ...current };
          delete next[targetSessionId];
          return next;
        });
        applySessions(
          sessionsRef.current.filter((item) => item.id !== targetSessionId),
        );
      }
      setAgentError(describeApiError(exc), sendAgentId);
      return false;
    } finally {
      clearPending(sendKey);
      if (wasNew) clearPending(newKey);
    }
  }

  async function cancel() {
    const id = sessionIdRef.current;
    if (!id) return;
    try {
      const result = await api.interruptSession(id);
      if (result.interrupted) {
        updateLive(id, (current) => ({
          ...current,
          tracking: false,
          notice: "已请求停止当前任务。",
          frozen: {
            streamText: current.streamText,
            rounds: current.rounds,
            subagents: current.subagents,
            artifacts: current.artifacts,
          },
          streamText: "",
          rounds: [],
          subagents: {},
          artifacts: [],
        }));
      }
      closeStream(id);
      delete activeTurnRef.current[id];
      if (result.interrupted) {
        // Drop only the questions whose turns the server really cancelled.
        // A turn that raced in after the queue drain keeps running; its
        // message must stay visible, so the lane keeps following it.
        const cancelled = new Set(result.cancelled_turn_ids ?? []);
        for (const item of pendingUsersRef.current[id] ?? []) {
          if (item.turnId && cancelled.has(item.turnId)) {
            dropPendingForTurn(id, item.turnId);
          }
        }
        const key = sessionQueueKey(id);
        const surviving = (queuedTurnsRef.current[key] ?? []).filter(
          (turnId) => !cancelled.has(turnId),
        );
        if (surviving.length > 0) {
          queuedTurnsRef.current = { ...queuedTurnsRef.current, [key]: surviving };
        } else {
          clearQueuedTurns(id);
        }
      }
      void refreshSessions();
      // The idle path reconciles the frozen partial against history; when a
      // queued turn survives, its finishTurn refresh does that instead.
      // Let the server publish terminal events and flush the transcript
      // before the lane is rebuilt from history.
      const timer = window.setTimeout(() => {
        deferredRefreshRef.current.delete(id);
        if (
          sessionIdRef.current === id &&
          sessionsRef.current.some((item) => item.id === id)
        ) {
          void refreshTranscript(id);
        }
      }, 600);
      deferredRefreshRef.current.set(id, timer);
      // A surviving queued turn keeps the lane: subscribe to it and let its
      // turn_end hand off to anything queued after it.
      const nextTurnId = shiftQueuedTurn(id);
      if (nextTurnId) {
        markPendingTurnActive(id, nextTurnId);
        updateLive(id, (current) => ({
          ...EMPTY_LIVE,
          tracking: true,
          notice: "已请求停止当前任务。",
          frozen: current.frozen,
        }));
        openStream(id, nextTurnId);
        return;
      }
      updateLive(id, (current) => ({
        ...current,
        tracking: false,
        notice: result.interrupted ? "已请求停止当前任务。" : "当前没有正在执行的任务。",
      }));
    } catch (exc) {
      setSessionError(describeApiError(exc), id);
    }
  }

  function quote(text: string) {
    const value = text.trim();
    if (!value) return;
    const key = draftKeyRef.current;
    setQuotesByKey((current) => ({ ...current, [key]: value }));
    setFocusSignal((current) => current + 1);
  }

  function clearQuoteFor(key: string) {
    setQuotesByKey((current) => {
      if (!(key in current)) return current;
      const next = { ...current };
      delete next[key];
      return next;
    });
  }

  async function deleteAgentPermanently(id: string) {
    const result = await api.deleteAgentPermanently(id);
    const ownedSessions = new Set(
      Object.entries(sessionAgentRef.current)
        .filter(([, owner]) => owner === id)
        .map(([session]) => session),
    );
    if (id === agentId) {
      for (const session of sessionsRef.current) ownedSessions.add(session.id);
    }
    for (const session of ownedSessions) {
      closeSessionEvents(session);
      forgetTasks(session);
    }
    for (const key of Object.keys(draftsRef.current)) {
      if (key.startsWith(`${id}:`)) delete draftsRef.current[key];
    }
    for (const [session, owner] of Object.entries(sessionAgentRef.current)) {
      if (owner !== id) continue;
      closeStream(session);
      forgetPendingUsers(session);
      setLoadErrorFor(session, "");
      delete sessionAgentRef.current[session];
      clearUnread(session);
    }
    setAttachmentsByKey((current) => {
      const next = { ...current };
      for (const key of Object.keys(next)) {
        if (key.startsWith(`${id}:`)) delete next[key];
      }
      return next;
    });
    await loadWorkspace();
    if (id === agentId) {
      closeAllStreams();
      setLiveBySession({});
      pendingSessionsRef.current = {};
      setPendingSessions({});
      setSessionId("");
      setMessagesBySession({});
      setLoadingBySession({});
    }
    return result;
  }

  /** Create an explicit empty session (e.g. /new or note follow-up); it takes part in routing later. */
  function newSession(): string {
    if (!agentId) return "";
    const id = newSessionId();
    const forAgent = agentIdRef.current || agentId;
    sessionAgentRef.current[id] = forAgent;
    setView("chat");
    setSidebarOpen(false);
    setCommandReply(null);
    setFocus(null);
    sessionIdRef.current = id;
    setSessionId(id);
    markSessionLoaded(id);
    setError("");
    pushPath(pathForView("chat", id, forAgent));
    return id;
  }

  /** Ask about a random note in a fresh chat with the note quoted. */
  function askAboutNote(note: RandomNote) {
    if (!agentId) {
      openView("chat");
      return;
    }
    const id = newSession();
    const key = sessionKey(agentId, id);
    setQuotesByKey((current) => ({ ...current, [key]: noteQuote(note) }));
    setDraftFor(key, "");
    clearAttachmentsFor(key);
    setFocusSignal((current) => current + 1);
  }

  async function renameSession(sessionId: string, title: string) {
    const owner = sessionAgentRef.current[sessionId] ?? agentId;
    await api.renameSession(sessionId, owner, title);
    applySessions(
      sessionsRef.current.map((item) =>
        item.id === sessionId ? { ...item, title } : item,
      ),
    );
    setSessionToRename((current) => (current?.id === sessionId ? null : current));
    void refreshSessions();
  }

  async function archiveSession(id: string, archived: boolean) {
    const owner = sessionAgentRef.current[id] ?? agentId;
    if (archived && sessionsRef.current.find((item) => item.id === id)?.busy) {
      return;
    }
    try {
      await api.setSessionArchived(id, owner, archived);
      applySessions(
        sessionsRef.current.map((item) =>
          item.id === id ? { ...item, archived } : item,
        ),
      );
      void refreshSessions();
    } catch (exc) {
      setAgentError(describeApiError(exc), owner);
    }
  }

  async function deleteSession(id: string) {
    const forAgent = agentId;
    const key = sessionKey(forAgent, id);
    try {
      await api.deleteSession(id, forAgent);
      closeStream(id);
      closeSessionEvents(id);
      forgetTasks(id);
      delete draftsRef.current[key];
      delete sessionAgentRef.current[id];
      forgetPendingUsers(id);
      setLoadErrorFor(id, "");
      clearUnread(id);
      setAttachmentsByKey((current) => {
        if (!current[key]) return current;
        const next = { ...current };
        delete next[key];
        return next;
      });
      setLiveBySession((current) => {
        if (!current[id]) return current;
        const next = { ...current };
        delete next[id];
        return next;
      });
      setMessagesBySession((current) => {
        if (!current[id]) return current;
        const next = { ...current };
        delete next[id];
        return next;
      });
      setLoadingBySession((current) => {
        if (!(id in current)) return current;
        const next = { ...current };
        delete next[id];
        return next;
      });
      if (forAgent !== agentIdRef.current) return;
      const list = await api.listSessions(forAgent);
      if (forAgent !== agentIdRef.current) return;
      applySessions(list);
      if (id === sessionIdRef.current) {
        const target = list[0]?.id ?? "";
        sessionIdRef.current = target;
        setSessionId(target);
      }
    } catch (exc) {
      setAgentError(describeApiError(exc), forAgent);
    }
  }

  async function createAgent(payload: { name: string; instructions: string; provider_id: string }) {
    setCreatingAgent(true);
    try {
      const created = await api.createAgent(payload);
      await loadWorkspace();
      changeAgent(created.id);
      setNewAgentOpen(false);
    } finally {
      setCreatingAgent(false);
    }
  }

  async function saveAgent(payload: AgentSavePayload) {
    if (!agent) return;
    const updated = await api.updateAgent(agent.id, payload);
    setAgents((current) => current.map((item) => (item.id === updated.id ? updated : item)));
  }

  async function saveProvider(
    providerId: string,
    payload: { name: string; base_url: string; model: string; api_key?: string },
  ) {
    const updated = await api.updateProvider(providerId, payload);
    setProviders((current) => current.map((item) => (item.id === updated.id ? updated : item)));
    await loadWorkspace();
  }

  async function createProvider(payload: {
    name: string;
    base_url: string;
    model: string;
    api_key?: string;
  }): Promise<Provider> {
    const created = await api.createProvider(payload);
    setProviders((current) => [...current, created]);
    await loadWorkspace();
    return created;
  }

  async function logout() {
    authedRef.current = false;
    loginRestoreRef.current = false;
    setLoginNotice("");
    restoreSessionRef.current = "";
    closeAllStreams();
    closeAllSessionEvents();
    tasksBySessionRef.current = {};
    setTasksBySession({});
    await api.logout().catch(() => undefined);
    setAuth(false);
    setAgents([]);
    setProviders([]);
    setSkills([]);
    setSkillsErrors([]);
    setSessions([]);
    sessionsRef.current = [];
    setMessagesBySession({});
    setLoadingBySession({});
    setLiveBySession({});
    pendingSessionsRef.current = {};
    setPendingSessions({});
    pendingUsersRef.current = {};
    consumedUsersRef.current = {};
    transcriptUserCountsRef.current = {};
    queuedTurnsRef.current = {};
    activeTurnRef.current = {};
    loadedSessionsRef.current.clear();
    setLoadedSessions({});
    setLoadErrorBySession({});
    setPendingUserBySession({});
    setUnreadBySession({});
    followUpRef.current.clear();
    draftsRef.current = {};
    sessionAgentRef.current = {};
    setAttachmentsByKey({});
    setAgentId("");
    setSessionId("");
    setDraft("");
    setCommandReply(null);
    setSidebarOpen(false);
    setView("chat");
  }

  if (auth === null) {
    return <div className="loading-screen">Loading Agent Command Center…</div>;
  }

  const autoEntryMode = !sessionId;
  const viaBannerText =
    viaBanner && viaBanner.sessionId === sessionId
      ? VIA_BANNER_TEXT[viaBanner.kind]
      : "";

  const autoEntryHero = (
    <div className="auto-entry-hero">
      <span className="auto-entry-kicker">✦ 新建会话</span>
      <h1>问我就行</h1>
      <p>
        默认自动路由：自动归到相关的会话或新开一条；关掉输入框上的「自动路由」就直接新建一条会话，不经过判断。发送后跳进那个会话，之后就在里面接着问。
      </p>
    </div>
  );

  const autoEntryExtras = (
    <>
      {!autoRouteEnabled && autoEntryDirectError && (
        <div className="auto-entry-route-error" role="alert">
          <div className="auto-entry-route-error-title">
            ⚠ {autoEntryDirectError}
          </div>
        </div>
      )}
      {autoRouteEnabled && autoEntryError && (
        <div className="auto-entry-route-error" role="alert">
          <div className="auto-entry-route-error-title">⚠ {autoEntryError}</div>
          <div className="auto-entry-route-error-note">
            没有兜底——不会自动替你新开或续接会话。
          </div>
          <div className="auto-entry-route-error-actions">
            <button
              type="button"
              className="primary"
              onClick={retryAutoEntryRoute}
            >
              重试路由
            </button>
            <button
              type="button"
              onClick={() => setAutoEntryPickerOpen((open) => !open)}
            >
              改到指定会话 / 新开会话…
            </button>
          </div>
          {autoEntryPickerOpen && (
            <div className="auto-entry-picker">
              <div className="auto-entry-picker-label">
                把这条消息发到（你亲自指定，不经过路由）：
              </div>
              <button
                type="button"
                onClick={() => void pickAutoEntryDestination(null)}
              >
                <span>＋ 新开会话</span>
              </button>
              {sessions
                .filter((item) => !item.archived)
                .map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void pickAutoEntryDestination(item.id)}
                  >
                    <span>{item.title || "新会话"}</span>
                  </button>
                ))}
            </div>
          )}
        </div>
      )}
    </>
  );

  if (!auth) {
    return <Login onLogin={() => void bootstrap()} notice={loginNotice} />;
  }

  return (
    <div className="app-shell pearl">
      <header className="mobile-bar">
        <button
          type="button"
          className="mobile-bar-button"
          onClick={() => setSidebarOpen(true)}
          aria-label="打开菜单"
          aria-expanded={sidebarOpen}
          aria-controls="app-sidebar"
          title="打开菜单"
        >
          <svg
            viewBox="0 0 24 24"
            width="18"
            height="18"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <path d="M4 7h16M4 12h16M4 17h16" />
          </svg>
        </button>
        {view !== "chat" && (
          <div className="mobile-bar-title">
            <span className="mobile-bar-name">{viewTitle}</span>
          </div>
        )}
        <span className="mobile-bar-spacer" />
      </header>

      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        workspace={featuresWorkspace ? "features" : "agent"}
        onWorkspaceChange={(workspace) => {
          if (workspace === "agent") {
            openView("chat");
          } else if (!featuresWorkspace) {
            openView(lastFeaturesView);
          } else {
            setSidebarOpen(false);
          }
        }}
        agents={agents}
        agentId={agentId}
        onAgentChange={changeAgent}
        sessions={sessions}
        unread={unreadBySession}
        sessionId={sessionId}
        onSelectSession={openSession}
        newSessionActive={view === "chat" && !sessionId}
        onNewSession={openAutoEntry}
        onDeleteSession={(id) => {
          setSessionToDelete(sessions.find((item) => item.id === id) ?? null);
        }}
        onRenameSession={(id) => {
          setSidebarOpen(false);
          setSessionToRename(sessions.find((item) => item.id === id) ?? null);
        }}
        onArchiveSession={archiveSession}
        settingsTab={settingsTab}
        onOpenSettingsTab={(tab) => {
          setSettingsTab(tab);
          openView("settings");
        }}
        onOpenMemory={() => openView("memory")}
        onOpenKnowledge={() => openView("knowledge")}
        onOpenIdeas={() => openView("ideas")}
        onOpenSkills={() => openView("skills")}
        onOpenTools={() => openView("tools")}
        onOpenPlugins={() => openView("plugins")}
        onOpenChannels={() => openView("channels")}
        onOpenCron={() => openView("cron")}
        onOpenBacktest={() => openView("backtest")}
        onOpenJournal={() => openView("journal")}
        onOpenChan={() => openView("chan")}
        onOpenAllocation={() => openView("allocation")}
        settingsActive={view === "settings"}
        memoryActive={view === "memory"}
        knowledgeActive={view === "knowledge"}
        ideasActive={view === "ideas"}
        skillsActive={view === "skills"}
        toolsActive={view === "tools"}
        pluginsActive={view === "plugins"}
        channelsActive={view === "channels"}
        cronActive={view === "cron"}
        backtestActive={view === "backtest"}
        journalActive={view === "journal"}
        chanActive={view === "chan"}
        allocationActive={view === "allocation"}
        onLogout={() => void logout()}
      />

      <Suspense fallback={<PageFallback />}>
      {view === "memory" ? (
        <MemoryPage
          agent={agent}
          agentId={agentId}
          onClose={() => openView("chat")}
        />
      ) : view === "knowledge" ? (
        <RandomNotesPage
          onAsk={askAboutNote}
          onClose={() => openView("chat")}
          onOpenKnowledgeSettings={() => {
            setSettingsTab("knowledge");
            openView("settings");
          }}
        />
      ) : view === "ideas" ? (
        <IdeasPage onClose={() => openView("chat")} />
      ) : view === "skills" ? (
        <SkillsPage
          skills={skills}
          skillsErrors={skillsErrors}
          onRefresh={refreshSkills}
          onClose={() => openView("chat")}
        />
      ) : view === "tools" ? (
        <ToolsPage agentId={agentId} onClose={() => openView("chat")} />
      ) : view === "plugins" ? (
        <PluginsPage onClose={() => openView("chat")} />
      ) : view === "channels" ? (
        <ChannelsPage agent={agent} agentId={agentId} onClose={() => openView("chat")} />
      ) : view === "cron" ? (
        <CronPage
          agent={agent}
          agentId={agentId}
          onOpenSession={openSession}
          onClose={() => openView("chat")}
        />
      ) : view === "backtest" ? (
        <BacktestPage onClose={() => openView("chat")} />
      ) : view === "journal" ? (
        <TradeJournalPage onClose={() => openView("chat")} />
      ) : view === "chan" ? (
        <ChanPage />
      ) : view === "allocation" ? (
        <AllocationPage />
      ) : view === "settings" ? (
        <SettingsPage
          agents={agents}
          agentId={agentId}
          tab={settingsTab}
          providers={providers}
          onSaveAgent={saveAgent}
          onSaveProvider={saveProvider}
          onCreateProvider={createProvider}
          onSelectAgent={changeAgent}
          onNewAgent={() => setNewAgentOpen(true)}
          onDeleteAgent={deleteAgentPermanently}
          onClose={() => openView("chat")}
        />
      ) : (
        <main className="chat-column">
          {agents.length === 0 ? (
            <div className="chat-empty full">
              <div className="chat-empty-mark">ACC</div>
              <h2>还没有 Agent</h2>
              <p>创建一个 Agent，选择 Provider，然后开始对话。</p>
              <button className="primary" onClick={() => setNewAgentOpen(true)}>新建 Agent</button>
            </div>
          ) : (
            <ChatPanel
              key={sessionId}
              messages={messages}
              loading={messagesLoading}
              loadError={loadErrorBySession[sessionId] ?? ""}
              onReload={() => reloadSession(sessionId)}
              streamText={live.streamText}
              rounds={live.rounds}
              subagents={live.subagents}
              canLoadEarlier={
                messages[0]?.variant === "compaction" &&
                earlierBySession[sessionId] !== "done"
              }
              loadingEarlier={earlierBySession[sessionId] === "loading"}
              onLoadEarlier={() => void loadEarlier(sessionId)}
              tasks={sessionId ? tasksBySession[sessionId] ?? {} : {}}
              historySubagents={
                sessionId ? subagentsBySession[sessionId] ?? EMPTY_SUBAGENTS : EMPTY_SUBAGENTS
              }
              onRequestSubagents={() => void loadSessionSubagents(sessionId)}
              contextUsage={contextUsageBySession[sessionId] ?? null}
              onStopTask={(taskId) => void stopSessionTask(taskId)}
              liveArtifacts={live.artifacts}
              frozen={live.frozen}
              sending={autoEntryMode ? false : chatSending}
              tracking={autoEntryMode ? false : tracking}
              pendingSend={autoEntryMode ? false : pendingHere}
              routing={autoEntryMode && autoEntryRouting}
              onCancelRouting={cancelAutoEntryRouting}
              autoRoute={autoRouteEnabled}
              onToggleAutoRoute={() => {
                if (autoEntryRoutingRef.current || autoEntryPickingRef.current) {
                  return;
                }
                setAutoRouteEnabled((current) => !current);
                setAutoEntryError("");
                setAutoEntryDirectError("");
                setAutoEntryPickerOpen(false);
              }}
              error={autoEntryMode ? "" : error}
              notice={autoEntryMode ? "" : live.notice}
              commandReply={autoEntryMode ? null : visibleCommandReply}
              claudeCommands={autoEntryMode ? [] : claudeCommands}
              draft={draft}
              quote={autoEntryMode ? "" : quotesByKey[activeKey] ?? ""}
              attachments={attachments}
              canSend={Boolean(agentId) && sessionLoaded}
              queuedMessages={queuedMessages}
              queuedInfo={queuedInfo}
              cancellingQueued={cancellingQueued}
              onCancelQueued={cancelQueuedMessage}
              agentId={agentId}
              agentName={agent?.name ?? "Agent"}
              channelType={currentSession?.channel_type ?? ""}
              channelName={currentSession?.channel_name ?? ""}
              focusSignal={focusSignal}
              focusMessageId={focus?.sessionId === sessionId ? focus.messageId : ""}
              focusMessageNonce={focus?.nonce ?? 0}
              onDraftChange={changeDraft}
              onDraftAppend={appendDraftFor}
              onClearQuote={() => clearQuoteFor(activeKey)}
              onAddAttachment={(file) => addAttachmentFor(activeKey, file)}
              onRemoveAttachment={(path) => removeAttachmentFor(activeKey, path)}
              onSend={autoEntryMode ? sendFromNewSession : send}
              onVoiceSend={autoEntryMode ? sendVoiceFromAutoEntry : sendVoice}
              onVoiceCancelled={() => showAppTip("录音已取消")}
              onCancel={() => void cancel()}
              onQuote={quote}
              sessionId={sessionId}
              draftKey={activeKey}
              autoEntry={autoEntryMode}
              hero={autoEntryMode ? autoEntryHero : undefined}
              viaBanner={viaBannerText}
              composerExtras={autoEntryMode ? autoEntryExtras : undefined}
              placeholder={
                autoEntryMode
                  ? autoRouteEnabled
                    ? "直接问，自动归到相关会话或新开一条…"
                    : "直接新建一条会话，不经过路由…"
                  : undefined
              }
            />
          )}
        </main>
      )}
      </Suspense>

      <ConfirmDialog
        open={sessionToDelete !== null}
        title="删除这个会话？"
        description={`「${sessionToDelete?.title || "新会话"}」的会话记录会一起删除，无法恢复。`}
        confirmLabel="删除"
        danger
        onClose={() => setSessionToDelete(null)}
        onConfirm={() => {
          const target = sessionToDelete;
          setSessionToDelete(null);
          if (target) void deleteSession(target.id);
        }}
      />

      <RenameSessionDialog
        key={sessionToRename?.id ?? "none"}
        open={sessionToRename !== null}
        title={sessionToRename?.title || "新会话"}
        onClose={() => setSessionToRename(null)}
        onRename={(title) =>
          sessionToRename
            ? renameSession(sessionToRename.id, title)
            : Promise.resolve()
        }
      />

      <NewAgentDialog
        open={newAgentOpen}
        providers={providers}
        busy={creatingAgent}
        onClose={() => setNewAgentOpen(false)}
        onCreate={createAgent}
      />

      {appTip && (
        <div className="app-tip" role="status">
          {appTip}
        </div>
      )}

    </div>
  );
}
