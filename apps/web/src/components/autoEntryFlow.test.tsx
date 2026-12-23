import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
  }) => ({
    session_id: input.session_id,
    turn_id: "turn-explicit",
    accepted: true,
  })),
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
    title: "已有会话一",
    last_modified: 1000,
    channel_type: null,
    channel_name: null,
    busy: false,
    archived: false,
    ...overrides,
  };
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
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
    const status = await screen.findByText("正在判断去向…");
    expect(status.closest(".composer-card")).not.toBeNull();
    expect(document.querySelector(".auto-entry-route-status")).toBeNull();
    expect(api.sendAutoMessage).toHaveBeenCalledTimes(1);
    const requestId = api.sendAutoMessage.mock.calls[0][0].request_id as string;
    fireEvent.click(screen.getByRole("button", { name: "取消判断" }));
    await waitFor(() =>
      expect(api.cancelAutoMessage).toHaveBeenCalledWith(requestId),
    );
    expect(screen.queryByText("正在判断去向…")).toBeNull();
    expect(screen.getByRole("button", { name: "发送" })).toBeTruthy();
    const draftValue = (
      screen.getByPlaceholderText(
        "直接问，自动归到相关会话或新开一条…",
      ) as HTMLTextAreaElement
    ).value;
    expect(draftValue).toBe("帮我看看回测");
    // A late decision after cancel must be ignored.
    pending.resolve?.({
      session_id: NEW_SID,
      turn_id: "turn-late",
      accepted: true,
      created: true,
    });
    expect(screen.queryByText("自动路由 · 已新建会话")).toBeNull();
  });


  it("resumes an in-flight auto route after a page reload", async () => {
    const pending: { resolve?: (value: unknown) => void } = {};
    let calls = 0;
    state.autoSend = () => {
      calls += 1;
      if (calls === 1) return new Promise(() => {});
      return new Promise((resolve) => {
        pending.resolve = resolve;
      });
    };
    const view = await openAutoEntry();
    fireEvent.change(view, { target: { value: "刷新测试" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText("正在判断去向…");
    const requestId = api.sendAutoMessage.mock.calls[0][0].request_id as string;
    cleanup();
    render(<App />);
    await screen.findByText("正在判断去向…");
    await waitFor(() => expect(api.sendAutoMessage).toHaveBeenCalledTimes(2));
    expect(api.sendAutoMessage.mock.calls[1][0]).toMatchObject({
      agent_id: "default",
      content: "刷新测试",
      route_text: "刷新测试",
      request_id: requestId,
    });
    pending.resolve?.({
      session_id: NEW_SID,
      turn_id: "turn-reload",
      accepted: true,
      created: true,
    });
    await screen.findByText("自动路由 · 已新建会话");
  });

  it("defaults to auto routing and shows a single new-session entry", async () => {
    await openAutoEntry();
    const toggle = screen.getByRole("switch", { name: "自动路由" });
    expect(toggle.getAttribute("aria-checked")).toBe("true");
    expect(screen.getByText("自动归到相关会话或新开一条")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /自动入口/ })).toBeNull();
    expect(screen.getAllByRole("button", { name: /新建会话/ }).length).toBe(1);
  });

  it("creates a new session directly when auto routing is turned off", async () => {
    await openAutoEntry();
    fireEvent.click(screen.getByRole("switch", { name: "自动路由" }));
    expect(
      screen.getByRole("switch", { name: "自动路由" }).getAttribute("aria-checked"),
    ).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: /新建会话/ }));
    expect(
      screen.getByRole("switch", { name: "自动路由" }).getAttribute("aria-checked"),
    ).toBe("true");
    fireEvent.click(screen.getByRole("switch", { name: "自动路由" }));
    const offAgain = screen.getByPlaceholderText("直接新建一条会话，不经过路由…");
    fireEvent.change(offAgain, { target: { value: "直接开一条" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText("已新建会话");
    expect(api.sendAutoMessage).not.toHaveBeenCalled();
    expect(api.sendMessage).toHaveBeenCalledTimes(1);
    const sent = api.sendMessage.mock.calls[0][0] as {
      agent_id: string;
      session_id: string;
      content: string;
    };
    expect(sent.agent_id).toBe("default");
    expect(sent.session_id).not.toBe(S1);
    expect(sent.content).toBe("直接开一条");
  });

  it("sends /-prefixed text as a plain routed message", async () => {
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "/compact 看看" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText("自动路由 · 已新建会话");
    expect(api.sendAutoMessage.mock.calls[0][0]).toMatchObject({
      content: "/compact 看看",
      route_text: "/compact 看看",
    });
    expect(api.runChatCommand).not.toHaveBeenCalled();
  });

  it("jumps to a newly created session with the source banner", async () => {
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "新话题" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText("自动路由 · 已新建会话");
    expect(api.sendAutoMessage.mock.calls[0][0]).toMatchObject({
      agent_id: "default",
      content: "新话题",
      route_text: "新话题",
    });
    expect(screen.queryByText("自动维护中")).toBeNull();
    expect(screen.queryByRole("button", { name: "接管" })).toBeNull();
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
    expect(screen.getByRole("button", { name: /＋ 新开会话/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /已有会话一/ }));
    await waitFor(() => expect(api.sendMessage).toHaveBeenCalledTimes(1));
    expect(api.sendMessage.mock.calls[0][0]).toEqual({
      agent_id: "default",
      session_id: S1,
      content: "手动过去",
    });
    await screen.findByText("已归入本会话");
  });

  it("creates a fresh session when picking 新开会话", async () => {
    state.autoSend = async () => {
      throw new Error("路由失败：模型不可用");
    };
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "另起一条" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText(/路由失败：模型不可用/);
    fireEvent.click(
      screen.getByRole("button", { name: /改到指定会话 \/ 新开会话/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: /＋ 新开会话/ }));
    await waitFor(() => expect(api.sendMessage).toHaveBeenCalledTimes(1));
    const sent = api.sendMessage.mock.calls[0][0] as {
      agent_id: string;
      session_id: string;
      content: string;
    };
    expect(sent.session_id).not.toBe(S1);
    expect(sent.content).toBe("另起一条");
    await screen.findByText("已新建会话");
  });


  it("reuses the request id when retrying after a transport failure", async () => {
    let attempts = 0;
    state.autoSend = async () => {
      attempts += 1;
      if (attempts === 1) throw new TypeError("Failed to fetch");
      return {
        session_id: NEW_SID,
        turn_id: "turn-net",
        accepted: true,
        created: true,
      };
    };
    const input = await openAutoEntry();
    fireEvent.change(input, { target: { value: "网络断了一下" } });
    fireEvent.click(screen.getByLabelText("发送"));
    await screen.findByText(/Failed to fetch/);
    fireEvent.click(screen.getByRole("button", { name: "重试路由" }));
    await screen.findByText("自动路由 · 已新建会话");
    expect(api.sendAutoMessage.mock.calls[1][0].request_id).toBe(
      api.sendAutoMessage.mock.calls[0][0].request_id,
    );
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
    await screen.findByText("自动路由 · 已新建会话");
    expect(api.sendAutoMessage).toHaveBeenCalledTimes(2);
    expect(api.sendAutoMessage.mock.calls[1][0]).toMatchObject({
      content: "再试一次",
      route_text: "再试一次",
    });
  });
});
