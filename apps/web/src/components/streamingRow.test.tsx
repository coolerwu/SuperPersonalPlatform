import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StreamingRow } from "./MessageList";
import type { LiveRound, LiveSubagent } from "../types";

describe("StreamingRow", () => {
  it("groups the live trace by round and nests subagents under their tool", () => {
    const rounds: LiveRound[] = [
      {
        reasoning: "先看目录",
        tools: [{ id: "t1", name: "Read", input: { file_path: "/diary" } }],
      },
      { reasoning: "", tools: [{ id: "t2", name: "Task", input: {} }] },
    ];
    const subagents: Record<string, LiveSubagent> = {
      t2: { parent: "t2", text: "子任务进行中", tools: [] },
    };
    const { container } = render(
      <StreamingRow
        streamText=""
        rounds={rounds}
        subagents={subagents}
        liveArtifacts={[]}
        agentId="default"
        agentName="Agent"
      />,
    );
    expect(
      screen.getByText(/2 轮 · 2 个工具/, { selector: ".run-trace-count" }),
    ).toBeTruthy();
    expect(screen.getByText("第 2 轮")).toBeTruthy();
    expect(screen.getByText("先看目录")).toBeTruthy();
    expect(screen.getByText("子任务进行中")).toBeTruthy();
    const text = container.textContent ?? "";
    expect(text.indexOf("Task")).toBeLessThan(text.indexOf("子任务进行中"));
  });
});
