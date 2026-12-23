import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { SessionSummary } from "../types";
import App from "../App";

const S1 = "11111111-1111-4111-8111-111111111111";
const NEW_SID = "22222222-2222-4222-8222-222222222222";

const state = vi.hoisted(() => ({
  sessions: [] as SessionSummary[],
  autoSend: null as null | ((input: {
    agent_id: string;
    content: string;
    request_id: string;
  }) => Promise<unknown>),
}));

const api = vi.hoisted(() => ({
  me: vi.fn(async () => ({ authenticated: true })),
  logout: vi.fn(async () => ({ ok: true })),
  listAgents: vi.fn(async () => [
    { id: "default", name: "默认助手", status: "active", access: "full" },
  ]),
  listProviders: vi.fn(async () => []),
  listSkills: vi.fn(async () => ({ skills: [], errors: [] })),
  listSessions: vi.fn(async () => state.sessions.map((item) => ({ ...item }))),
  listSessionMessages: vi.fn(async () => []),
  getSlashCommands: vi.fn(async () => ({ commands: [] })),
  getAsrConfig: vi.fn(async () => ({ enabled: false, has_api_key: false })),
  transcribeAudio: vi.fn(async () => ({ text: "" })),
  getContextUsage: vi.fn(async () => null),
  getSessionTurn: vi.fn(async () => ({ active: false })),
  getSessionSubagents: vi.fn(async () => ({ subagents: [] })),
  sendAutoMessage: vi.fn(),
  cancelAutoMessage: vi.fn(async () => ({ cancelled: true })),
  sendMessage: vi.fn(async (input: {
    agent_id: string;
    session_id: string;
    content: string;
    mark_auto?: boolean;
  }) => ({
    session_id: input.session_id,
    turn_id: "turn-explicit",
    accepted: true,
  })),
  setSessionMode: vi.fn(
    async (sessionId: string, _agentId: string, mode: "auto" | "manual") => {
      state.sessions = state.sessions.map((item) =>
        item.id === sessionId ? { ...item, mode } : item,
      );
      return { mode };
    },
  ),
  renameSession: vi.fn(async () => ({ ok: true })),
  setSessionArchived: vi.fn(async () => ({ ok: true })),
  deleteSession: vi.fn(async () => ({ deleted: true })),
  interruptSession: vi.fn(async () => ({ interrupted: false, cancelled_turn_ids: [] })),
  cancelQueuedTurn: vi.fn(async () => ({ cancelled: false })),
  stopSessionTask: vi.fn(async () => ({ ok: true })),
  runChatCommand: vi.fn(async () => ({
    command: "",
    reply: "",
    cancelled_count: 0,
    forward: false,
  })),
  sessionStreamUrl: vi.fn((sessionId: string) => `/stream/${sessionId}`),
  sessionEventsUrl: vi.fn((sessionId: string) => `/events/${sessionId}`),
  updateAgent: vi.fn(),
  updateProvider: vi.fn(),
  createAgent: vi.fn(),
  createProvider: vi.fn(),
  deleteAgentPermanently: vi.fn(),
}));

vi.mock("../api", () => ({
  api,
  ApiError: class ApiError extends Error {
    status: number;
    detail: unknown;
    constructor(status: number, detail: unknown) {
      super(typeof detail === "string" ? detail : JSON.stringify(detail));
      this.status = status;
      this.detail = detail;
    }
  },
  setUnauthorizedHandler: vi.fn(),
  errorText: (exc: unknown) => (exc instanceof Error ? exc.message : String(exc)),
}));

class EventSourceStub {
  onerror: ((event: Event) => void) | null = null;
  onopen: ((event: Event) => void) | null = null;
  constructor(public url: string) {}
  addEventListener() {}
  close() {}
}

function session(overrides: Partial<SessionSummary> = {}): SessionSummary {
  return {
    id: S1,
    title: "自动会话一",
    last_modified: 1000,
    channel_type: null,
    channel_name: null,
    busy: false,
    archived: false,
    mode: "auto",
    ...overrides,
  };
}

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "/");
  state.sessions = [session()];
  state.autoSend = null;
  api.sendAutoMessage.mockReset();
  api.sendAutoMessage.mockImplementation(async (input) => {
    if (state.autoSend) return state.autoSend(input);
    return {
      session_id: NEW_SID,
      turn_id: "turn-1",
      accepted: true,
      created: true,
    };
  });
  api.sendMessage.mockClear();
  api.setSessionMode.mockClear();
  api.cancelAutoMessage.mockClear();
  vi.stubGlobal("EventSource", EventSourceStub);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function openAutoEntry() {
  render(<App />);
  await screen.findByText("问我就行");
  return screen.getByPlaceholderText("直接问，自动归到相关会话或新开一条…");
}

describe("auto entry flow", () => {
  it("starts on the auto entry, shows routing status, and cancel keeps the draft", async () => {
    const pending: { resolve?: (value: unknown) => void } = {};
    state.autoSend = () =>
      new Promise((resolve) => {
        pending.resolve = resolve;
      });
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "帮我看看回测" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText("正在判断去向…");
    expect(api.sendAutoMessage).toHaveBeenCalledTimes(1);
    const requestId = api.sendAutoMessage.mock.calls[0][0].request_id as string;
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    await waitFor(() =>
      expect(api.cancelAutoMessage).toHaveBeenCalledWith(requestId),
    );
    expect(screen.queryByText("正在判断去向…")).toBeNull();
    expect(
      (screen.getByPlaceholderText(
        "直接问，自动归到相关会话或新开一条…",
      ) as HTMLTextAreaElement).value,
    ).toBe("帮我看看回测");
    // A late decision after cancel must be ignored.
    pending.resolve?.({
      session_id: NEW_SID,
      turn_id: "turn-late",
      accepted: true,
      created: true,
    });
    expect(screen.queryByText("来自自动入口 · 已新建自动会话")).toBeNull();
  });


  it("sends /-prefixed text as a plain routed message", async () => {
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "/compact 看看" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText("来自自动入口 · 已新建自动会话");
    expect(api.sendAutoMessage.mock.calls[0][0]).toMatchObject({
      content: "/compact 看看",
      route_text: "/compact 看看",
    });
    expect(api.runChatCommand).not.toHaveBeenCalled();
  });

  it("jumps to a newly created auto session with the source banner and auto badge", async () => {
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "新话题" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText("来自自动入口 · 已新建自动会话");
    expect(api.sendAutoMessage.mock.calls[0][0]).toMatchObject({
      agent_id: "default",
      content: "新话题",
      route_text: "新话题",
    });
    expect(screen.getByText("自动维护中")).toBeTruthy();
    expect(screen.getByRole("button", { name: "接管" })).toBeTruthy();
    expect(screen.getAllByText("✦ 自动").length).toBeGreaterThan(0);
  });

  it("shows the failure block without fallback and lets the user pick a destination", async () => {
    state.autoSend = async () => {
      throw new Error("路由失败：模型不可用");
    };
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "手动过去" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText(/路由失败：模型不可用/);
    expect(screen.getByText(/没有兜底/)).toBeTruthy();
    expect(
      (screen.getByPlaceholderText(
        "直接问，自动归到相关会话或新开一条…",
      ) as HTMLTextAreaElement).value,
    ).toBe("手动过去");
    expect(screen.getByRole("button", { name: "重试路由" })).toBeTruthy();

    fireEvent.click(
      screen.getByRole("button", { name: /改到指定会话 \/ 新开会话/ }),
    );
    expect(screen.getByRole("button", { name: /新开自动会话/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /自动会话一/ }));
    await waitFor(() => expect(api.sendMessage).toHaveBeenCalledTimes(1));
    expect(api.sendMessage.mock.calls[0][0]).toMatchObject({
      agent_id: "default",
      session_id: S1,
      content: "手动过去",
      mark_auto: false,
    });
    await screen.findByText("来自自动入口 · 已归入本会话");
  });


  it("retries routing with the same draft after a failure", async () => {
    let attempts = 0;
    state.autoSend = async () => {
      attempts += 1;
      if (attempts === 1) throw new Error("路由失败：暂时不可用");
      return {
        session_id: NEW_SID,
        turn_id: "turn-retry",
        accepted: true,
        created: true,
      };
    };
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "再试一次" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText(/路由失败：暂时不可用/);
    fireEvent.click(screen.getByRole("button", { name: "重试路由" }));
    await screen.findByText("来自自动入口 · 已新建自动会话");
    expect(api.sendAutoMessage).toHaveBeenCalledTimes(2);
    expect(api.sendAutoMessage.mock.calls[1][0]).toMatchObject({
      content: "再试一次",
      route_text: "再试一次",
    });
  });

  it("takeover switches an auto session to manual via the mode bar", async () => {
    render(<App />);
    const row = await screen.findByText("自动会话一");
    fireEvent.click(row);
    await screen.findByText("自动维护中");
    fireEvent.click(screen.getByRole("button", { name: "接管" }));
    await waitFor(() =>
      expect(api.setSessionMode).toHaveBeenCalledWith(S1, "default", "manual"),
    );
    await screen.findByText("手动会话");
    expect(screen.getByRole("button", { name: "交还自动" })).toBeTruthy();
  });
});
