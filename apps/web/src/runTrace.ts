import type { LiveRound, LiveSubagent } from "./types";

/** One raw Anthropic content block, as stored in the SDK transcript. */
export type RawBlock = { type: string; [key: string]: unknown };

export type ProcessStep =
  | { kind: "thinking"; text: string }
  | {
      kind: "tool";
      name: string;
      input: Record<string, unknown> | null;
      id?: string;
    }
  | { kind: "round"; label: string };

/** One round's thinking and tool calls, in the order the model emitted them. */
export function roundSteps(blocks: RawBlock[]): ProcessStep[] {
  const steps: ProcessStep[] = [];
  for (const block of blocks) {
    if (block.type === "thinking") {
      const text = String(block.thinking ?? "");
      if (!text.trim()) continue;
      const last = steps[steps.length - 1];
      if (last?.kind === "thinking") last.text = `${last.text}\n\n${text}`;
      else steps.push({ kind: "thinking", text });
    } else if (block.type === "tool_use") {
      const input =
        block.input && typeof block.input === "object"
          ? (block.input as Record<string, unknown>)
          : null;
      steps.push({
        kind: "tool",
        name: String(block.name ?? "工具调用"),
        input,
        id: typeof block.id === "string" ? block.id : undefined,
      });
    }
  }
  return steps;
}

/**
 * Build the run trace grouped by round. A round that issues tools without
 * thinking (a follow-up batch after tool results) gets a "第 N 轮" marker so
 * its tools are not read as part of the round above it.
 */
export function processRounds(rounds: RawBlock[][]): {
  steps: ProcessStep[];
  roundCount: number;
} {
  const steps: ProcessStep[] = [];
  let roundCount = 0;
  for (const blocks of rounds) {
    const inner = roundSteps(blocks);
    if (inner.length === 0) continue;
    roundCount += 1;
    const hasThinking = inner.some((step) => step.kind === "thinking");
    const hasTool = inner.some((step) => step.kind === "tool");
    if (roundCount > 1 && hasTool && !hasThinking) {
      steps.push({ kind: "round", label: `第 ${roundCount} 轮` });
    }
    steps.push(...inner);
  }
  return { steps, roundCount };
}

/** Rounds that render at least one thinking block or tool call. */
export function displayedRounds(rounds: LiveRound[]): LiveRound[] {
  return rounds.filter(
    (round) => Boolean(round.reasoning.trim()) || round.tools.length > 0,
  );
}

/**
 * Subagents whose spawning tool call was not observed (mid-turn reconnect);
 * the live trace renders them at the end so they are not lost.
 */
export function orphanSubagents(
  rounds: LiveRound[],
  subagents: Record<string, LiveSubagent>,
): LiveSubagent[] {
  const toolIds = new Set<string>();
  for (const round of rounds) {
    for (const tool of round.tools) toolIds.add(tool.id);
  }
  return Object.values(subagents).filter((item) => !toolIds.has(item.parent));
}

/** Name of the newest tool call across all rounds, for the status line. */
export function latestToolName(rounds: LiveRound[]): string {
  for (let index = rounds.length - 1; index >= 0; index -= 1) {
    const tools = rounds[index].tools;
    if (tools.length > 0) return tools[tools.length - 1].name;
  }
  return "";
}
