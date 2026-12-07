import { describe, expect, it } from "vitest";

import { resolveSend, sessionKey } from "./composerSend";

const current = { agentId: "default", sessionId: "current" };

describe("resolveSend", () => {
  it("reads the typed draft for a plain composer send", () => {
    // Regression: a non-null target used to blank out the composer draft.
    const resolved = resolveSend(
      { agentId: "default", sessionId: "current" },
      current,
      { "default:current": "你好" },
    );
    expect(resolved).toEqual({
      agentId: "default",
      sessionId: "current",
      key: "default:current",
      text: "你好",
    });
  });

  it("reads the background target's draft, not the visible lane's", () => {
    const resolved = resolveSend(
      { agentId: "default", sessionId: "origin" },
      current,
      { "default:origin": "origin draft", "default:current": "current draft" },
    );
    expect(resolved.key).toBe("default:origin");
    expect(resolved.text).toBe("origin draft");
  });

  it("lets an explicit transcript win over the stored draft", () => {
    const resolved = resolveSend(
      { agentId: "default", sessionId: "current" },
      current,
      { "default:current": "draft" },
      "  transcribed text  ",
    );
    expect(resolved.text).toBe("transcribed text");
  });

  it("trims the text and falls back to an empty string", () => {
    expect(
      resolveSend(null, current, { "default:current": "  hi  " }).text,
    ).toBe("hi");
    expect(resolveSend(null, current, {}).text).toBe("");
  });

  it("keeps a pending new session under its own key", () => {
    const resolved = resolveSend(
      { agentId: "default", sessionId: "" },
      current,
      { "default:__new__": "new draft" },
    );
    expect(resolved.key).toBe("default:__new__");
    expect(resolved.text).toBe("new draft");
  });

  it("uses the current lane when there is no target", () => {
    const resolved = resolveSend(null, current, { "default:current": "x" });
    expect(resolved.agentId).toBe("default");
    expect(resolved.sessionId).toBe("current");
    expect(resolved.key).toBe(sessionKey("default", "current"));
  });
});
