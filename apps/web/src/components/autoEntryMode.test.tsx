import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ChatPanel } from "./ChatPanel";

const mocks = vi.hoisted(() => ({
  async getAsrConfig() {
    return { enabled: false, has_api_key: false };
  },
  async transcribeAudio() {
    return { text: "" };
  },
}));

vi.mock("../api", () => ({
  api: mocks,
  errorText: (exc: unknown) => String(exc),
}));

function baseProps() {
  return {
    messages: [],
    queuedMessages: [],
    queuedInfo: {},
    cancellingQueued: {},
    onCancelQueued: vi.fn(),
    loading: false,
    loadError: "",
    onReload: vi.fn(),
    streamText: "",
    rounds: [],
    subagents: {},
    canLoadEarlier: false,
    loadingEarlier: false,
    onLoadEarlier: vi.fn(),
    tasks: {},
    historySubagents: {},
    contextUsage: null,
    onRequestSubagents: vi.fn(),
    onStopTask: vi.fn(),
    liveArtifacts: [],
    frozen: null,
    sending: false,
    tracking: false,
    pendingSend: false,
    error: "",
    notice: "",
    commandReply: null,
    claudeCommands: [] as string[],
    draft: "",
    quote: "",
    attachments: [],
    canSend: true,
    agentId: "default",
    agentName: "Agent",
    channelType: "",
    channelName: "",
    focusSignal: 0,
    focusMessageId: "",
    focusMessageNonce: 0,
    onDraftChange: vi.fn(),
    onDraftAppend: vi.fn(),
    onClearQuote: vi.fn(),
    onAddAttachment: vi.fn(),
    onRemoveAttachment: vi.fn(),
    onSend: vi.fn(async () => true),
    onVoiceSend: vi.fn(async () => true),
    onVoiceCancelled: vi.fn(),
    onCancel: vi.fn(),
    onQuote: vi.fn(),
    sessionId: "",
    draftKey: "default:__new__",
  };
}

describe("ChatPanel auto entry mode", () => {
  it("renders the auto-entry hero and composer extras instead of a transcript", () => {
    render(
      <ChatPanel
        {...baseProps()}
        autoEntry
        hero={<div>问我就行</div>}
        composerExtras={<div>正在判断去向…</div>}
        placeholder="直接问，自动归到相关会话或新开一条…"
      />,
    );
    expect(screen.getByText("问我就行")).toBeTruthy();
    expect(screen.getByText("正在判断去向…")).toBeTruthy();
    expect(
      screen.getByPlaceholderText("直接问，自动归到相关会话或新开一条…"),
    ).toBeTruthy();
  });

  it("never opens the slash command palette in the auto entry", () => {
    render(
      <ChatPanel
        {...baseProps()}
        autoEntry
        draft="/"
        claudeCommands={["/compact", "/clear"]}
      />,
    );
    expect(screen.queryByText("输入 / 选择命令")).toBeNull();
  });
});

describe("ChatPanel session mode affordances", () => {
  it("renders the mode bar and the automatic-entry banner", () => {
    render(
      <ChatPanel
        {...baseProps()}
        topBar={<button type="button">接管</button>}
        viaBanner="来自自动入口 · 已归入本会话"
      />,
    );
    expect(screen.getByRole("button", { name: "接管" })).toBeTruthy();
    expect(screen.getByText("来自自动入口 · 已归入本会话")).toBeTruthy();
  });
});
