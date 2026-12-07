import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ChatPanel } from "./ChatPanel";

const mocks = vi.hoisted(() => ({
  transcribeAudio: vi.fn(),
  getAsrConfig: vi.fn(),
}));

vi.mock("../api", () => ({
  api: {
    getAsrConfig: mocks.getAsrConfig,
    transcribeAudio: mocks.transcribeAudio,
  },
  errorText: (exc: unknown) => String(exc),
}));

class FakeRecorder {
  static isTypeSupported() {
    return true;
  }
  state = "inactive";
  mimeType: string;
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  constructor(
    public stream: unknown,
    options?: { mimeType?: string },
  ) {
    this.mimeType = options?.mimeType ?? "audio/webm";
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["audio"], { type: this.mimeType }) });
    this.onstop?.();
  }
}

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
    claudeCommands: [],
    draft: "已有草稿",
    quote: "",
    attachments: [],
    canSend: true,
    agentId: "agent-a",
    agentName: "Agent A",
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
    sessionId: "session-a",
    draftKey: "agent-a:session-a",
  };
}

const originTarget = { agentId: "agent-a", sessionId: "session-a" };

async function startRecording() {
  const mic = await screen.findByTitle("语音输入");
  fireEvent.click(mic);
  await screen.findByTitle("终止录音并转成文字");
  // finishVoiceRecording ignores takes shorter than half a second.
  await new Promise((resolve) => setTimeout(resolve, 550));
}

beforeEach(() => {
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn(async () => ({ getTracks: () => [] })) },
  });
  mocks.getAsrConfig.mockResolvedValue({ enabled: true });
  mocks.transcribeAudio.mockReset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ChatPanel voice ownership", () => {
  it("lands an in-flight transcript in the origin session after unmount", async () => {
    let resolveTranscribe!: (value: { text: string; duration_ms: number }) => void;
    mocks.transcribeAudio.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveTranscribe = resolve;
        }),
    );
    const props = baseProps();
    const { unmount } = render(<ChatPanel {...props} />);

    await startRecording();
    fireEvent.click(screen.getByTitle("终止录音并转成文字"));
    await waitFor(() => expect(mocks.transcribeAudio).toHaveBeenCalledTimes(1));

    // Switching chats unmounts this panel while the request is in flight.
    unmount();
    resolveTranscribe({ text: "你好", duration_ms: 1200 });

    await waitFor(() =>
      expect(props.onDraftAppend).toHaveBeenCalledWith(originTarget, "你好"),
    );
    expect(props.onDraftChange).not.toHaveBeenCalled();
  });

  it("cancels recording and releases the microphone when the panel unmounts", async () => {
    const props = baseProps();
    const { unmount } = render(<ChatPanel {...props} />);

    await startRecording();
    unmount();

    expect(props.onVoiceCancelled).toHaveBeenCalledTimes(1);
    expect(mocks.transcribeAudio).not.toHaveBeenCalled();
  });

  it("sends a stop-and-send transcript to the origin session", async () => {
    mocks.transcribeAudio.mockResolvedValue({ text: "发送这句", duration_ms: 800 });
    const props = baseProps();
    const { unmount } = render(<ChatPanel {...props} />);

    await startRecording();
    fireEvent.click(screen.getByTitle("停止录音并发送"));
    await waitFor(() => expect(mocks.transcribeAudio).toHaveBeenCalledTimes(1));

    unmount();
    await waitFor(() =>
      expect(props.onVoiceSend).toHaveBeenCalledWith(
        originTarget,
        [],
        "发送这句",
      ),
    );
    expect(props.onDraftAppend).not.toHaveBeenCalled();
  });
});
