import { describe, expect, it } from "vitest";

import {
  displayedRounds,
  latestToolName,
  orphanSubagents,
  processRounds,
} from "./runTrace";
import type { LiveRound, LiveSubagent } from "./types";

const think = (text: string) => ({ type: "thinking", thinking: text });
const tool = (id: string, name = "Read") => ({
  type: "tool_use",
  id,
  name,
  input: {},
});

describe("processRounds", () => {
  it("keeps a round's thinking and tools in one group", () => {
    const { steps, roundCount } = processRounds([
      [think("plan"), tool("t1"), tool("t2")],
      [think("next"), tool("t3")],
    ]);
    expect(roundCount).toBe(2);
    expect(steps.map((step) => step.kind)).toEqual([
      "thinking",
      "tool",
      "tool",
      "thinking",
      "tool",
    ]);
  });

  it("marks a follow-up round that issues tools without thinking", () => {
    const { steps, roundCount } = processRounds([
      [think("plan"), tool("t1")],
      [tool("t2")],
    ]);
    expect(roundCount).toBe(2);
    expect(steps[2]).toEqual({ kind: "round", label: "第 2 轮" });
  });

  it("does not label the first round when it has tools only", () => {
    const { steps, roundCount } = processRounds([[tool("t1")]]);
    expect(roundCount).toBe(1);
    expect(steps).toEqual([{ kind: "tool", name: "Read", input: {}, id: "t1" }]);
  });

  it("numbers display rounds while skipping text-only responses", () => {
    const { steps, roundCount } = processRounds([
      [think("plan"), tool("t1")],
      [],
      [tool("t2")],
    ]);
    expect(roundCount).toBe(2);
    expect(steps[2]).toEqual({ kind: "round", label: "第 2 轮" });
  });

  it("ignores blank thinking blocks", () => {
    const { steps } = processRounds([[think("  "), tool("t1")]]);
    expect(steps).toEqual([{ kind: "tool", name: "Read", input: {}, id: "t1" }]);
  });

  it("merges consecutive thinking blocks of one round", () => {
    const { steps } = processRounds([[think("a"), think("b")]]);
    expect(steps).toEqual([{ kind: "thinking", text: "a\n\nb" }]);
  });
});

describe("displayedRounds", () => {
  it("drops rounds with no thinking and no tools", () => {
    const rounds: LiveRound[] = [
      { reasoning: "plan", tools: [] },
      { reasoning: "", tools: [] },
      { reasoning: "", tools: [{ id: "t1", name: "Read", input: null }] },
    ];
    expect(displayedRounds(rounds)).toHaveLength(2);
  });
});

describe("orphanSubagents", () => {
  it("returns subagents whose spawning tool is not on display", () => {
    const rounds: LiveRound[] = [
      { reasoning: "", tools: [{ id: "t1", name: "Task", input: null }] },
    ];
    const subagents: Record<string, LiveSubagent> = {
      t1: { parent: "t1", text: "", tools: [] },
      t9: { parent: "t9", text: "", tools: [] },
    };
    expect(orphanSubagents(rounds, subagents).map((item) => item.parent)).toEqual([
      "t9",
    ]);
  });
});

describe("latestToolName", () => {
  it("returns the newest tool across rounds", () => {
    const rounds: LiveRound[] = [
      { reasoning: "", tools: [{ id: "t1", name: "Read", input: null }] },
      {
        reasoning: "",
        tools: [
          { id: "t2", name: "Bash", input: null },
          { id: "t3", name: "Task", input: null },
        ],
      },
    ];
    expect(latestToolName(rounds)).toBe("Task");
    expect(latestToolName([])).toBe("");
  });
});
