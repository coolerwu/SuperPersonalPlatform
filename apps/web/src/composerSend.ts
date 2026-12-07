import type { SessionTarget } from "./types";

export const NEW_SESSION_KEY = "__new__";

/** Drafts and attachments belong to one conversation (or one pending new one). */
export function sessionKey(agentId: string, sessionId: string): string {
  return `${agentId}:${sessionId || NEW_SESSION_KEY}`;
}

export interface ResolvedSend {
  agentId: string;
  sessionId: string;
  key: string;
  text: string;
}

/**
 * Resolve who and what an outgoing send targets. The draft is read from the
 * final target's key, so a background send (a voice transcript finishing after
 * the user switched sessions) never reads the visible lane's draft.
 */
export function resolveSend(
  target: SessionTarget | null,
  fallback: { agentId: string; sessionId: string },
  drafts: Record<string, string>,
  textOverride?: string,
): ResolvedSend {
  const agentId = target?.agentId || fallback.agentId;
  const sessionId = target ? target.sessionId : fallback.sessionId;
  const key = sessionKey(agentId, sessionId);
  const text = (textOverride ?? drafts[key] ?? "").trim();
  return { agentId, sessionId, key, text };
}
