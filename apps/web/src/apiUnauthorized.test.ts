import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, setUnauthorizedHandler } from "./api";

function respond(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: "",
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

describe("401 handling", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    setUnauthorizedHandler(null);
    vi.unstubAllGlobals();
  });

  it("reports ordinary API 401s and still rejects with the error", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(respond(401, { detail: "authentication required" }));

    await expect(api.listAgents()).rejects.toBeInstanceOf(ApiError);
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("ignores a wrong token on the login form", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(respond(401, { detail: "invalid token" }));

    await expect(api.login("wrong")).rejects.toBeInstanceOf(ApiError);
    expect(handler).not.toHaveBeenCalled();
  });

  it("reports 401s from the raw audio upload too", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(respond(401, { detail: "authentication required" }));

    await expect(
      api.transcribeAudio(new File(["audio"], "voice.webm")),
    ).rejects.toBeInstanceOf(ApiError);
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("reports 401s from the attachment upload XHR too", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    class UnauthorizedXHR {
      status = 0;
      statusText = "";
      responseText = "";
      withCredentials = false;
      upload: { onprogress: ((event: ProgressEvent) => void) | null } = { onprogress: null };
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      open = vi.fn();
      setRequestHeader = vi.fn();
      send = () => {
        this.status = 401;
        this.responseText = JSON.stringify({ detail: "authentication required" });
        this.onload?.();
      };
    }
    vi.stubGlobal("XMLHttpRequest", UnauthorizedXHR);

    await expect(
      api.uploadAttachment("agent-1", new File(["bytes"], "note.txt")),
    ).rejects.toBeInstanceOf(ApiError);
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("ignores non-401 failures", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(respond(500, { detail: "boom" }));

    await expect(api.listAgents()).rejects.toBeInstanceOf(ApiError);
    expect(handler).not.toHaveBeenCalled();
  });
});
