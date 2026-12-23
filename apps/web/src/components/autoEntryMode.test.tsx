import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ChatPanel } from "./ChatPanel";

const mocks = vi.hoisted(() => {
  const state = { asrEnabled: false };
  return {
    state,
    async getAsrConfig() {
      return { enabled: state.asrEnabled, has_api_key: false };
    },
    async transcribeAudio() {
      return { text: "" };
    },
    uploadAttachment: vi.fn(),
  };
});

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
        composerExtras={<div>路由失败</div>}
        placeholder="直接问，自动归到相关会话或新开一条…"
      />,
    );
    expect(screen.getByText("问我就行")).toBeTruthy();
    expect(screen.getByText("路由失败")).toBeTruthy();
    expect(
      screen.getByPlaceholderText("直接问，自动归到相关会话或新开一条…"),
    ).toBeTruthy();
  });

  it("shows routing as a state of the composer card itself", async () => {
    mocks.state.asrEnabled = true;
    const idle = render(<ChatPanel {...baseProps()} autoEntry draft="帮我看看回测" />);
    await screen.findByLabelText("语音输入");
    idle.unmount();

    const onCancelRouting = vi.fn();
    const { container } = render(
      <ChatPanel
        {...baseProps()}
        autoEntry
        draft="帮我看看回测"
        routing
        onCancelRouting={onCancelRouting}
      />,
    );
    const card = container.querySelector(".composer-card") as HTMLElement;
    expect(card.classList.contains("routing")).toBe(true);
    const status = screen.getByRole("status");
    expect(status.textContent).toContain("正在判断去向…");
    expect(card.contains(status)).toBe(true);
    expect(container.querySelector(".auto-entry-route-status")).toBeNull();
    const textarea = container.querySelector("textarea") as HTMLTextAreaElement;
    expect(textarea.readOnly).toBe(true);
    expect(textarea.value).toBe("帮我看看回测");
    expect(screen.queryByLabelText("添加附件")).toBeNull();
    expect(screen.queryByLabelText("语音输入")).toBeNull();
    expect(screen.queryByRole("button", { name: "发送" })).toBeNull();
    fireEvent.drop(card, {
      dataTransfer: { files: [new File(["x"], "a.txt")] },
    });
    expect(mocks.uploadAttachment).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "取消判断" }));
    expect(onCancelRouting).toHaveBeenCalledTimes(1);
    mocks.state.asrEnabled = false;
  });

  it("shows the auto-route switch above the composer card and toggles it", () => {
    const onToggleAutoRoute = vi.fn();
    render(
      <ChatPanel
        {...baseProps()}
        autoEntry
        autoRoute
        onToggleAutoRoute={onToggleAutoRoute}
      />,
    );
    const toggle = screen.getByRole("switch", { name: "自动路由" });
    expect(toggle.getAttribute("aria-checked")).toBe("true");
    expect(toggle.closest(".composer-card")).toBeNull();
    fireEvent.click(toggle);
    expect(onToggleAutoRoute).toHaveBeenCalledTimes(1);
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

describe("ChatPanel automatic-entry banner", () => {
  it("renders the automatic-entry source banner", () => {
    render(
      <ChatPanel
        {...baseProps()}
        viaBanner="自动路由 · 已归入本会话"
      />,
    );
    expect(screen.getByText("自动路由 · 已归入本会话")).toBeTruthy();
  });
});
