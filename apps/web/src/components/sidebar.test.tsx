import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { SessionSummary } from "../types";
import { Sidebar } from "./Sidebar";

function session(overrides: Partial<SessionSummary> = {}): SessionSummary {
  return {
    id: "s1",
    title: "会话一",
    last_modified: 0,
    channel_type: null,
    channel_name: null,
    busy: false,
    archived: false,
    ...overrides,
  };
}

const noop = () => {};

function makeProps(sessions: SessionSummary[]) {
  return {
    open: true,
    onClose: noop,
    workspace: "agent" as const,
    onWorkspaceChange: noop,
    agents: [],
    agentId: "default",
    onAgentChange: noop,
    sessions,
    unread: {},
    sessionId: "",
    onSelectSession: noop,
    newSessionActive: false,
    onNewSession: noop,
    onDeleteSession: noop,
    onRenameSession: noop,
    onArchiveSession: noop,
    onOpenMemory: noop,
    onOpenKnowledge: noop,
    onOpenIdeas: noop,
    onOpenSkills: noop,
    onOpenTools: noop,
    onOpenPlugins: noop,
    onOpenChannels: noop,
    onOpenCron: noop,
    onOpenBacktest: noop,
    onOpenJournal: noop,
    onOpenChan: noop,
    onOpenAllocation: noop,
    settingsActive: false,
    settingsTab: "provider" as const,
    onOpenSettingsTab: noop,
    memoryActive: false,
    knowledgeActive: false,
    ideasActive: false,
    skillsActive: false,
    toolsActive: false,
    pluginsActive: false,
    channelsActive: false,
    cronActive: false,
    backtestActive: false,
    journalActive: false,
    chanActive: false,
    allocationActive: false,
    onLogout: noop,
  };
}

describe("Sidebar capability menu", () => {
  it("keeps the capability menu collapsed by default and toggles on click", () => {
    render(<Sidebar {...makeProps([])} />);
    const head = screen.getByRole("button", { name: "Agent 能力" });
    expect(head.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByText("技能")).toBeNull();

    fireEvent.click(head);
    expect(head.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("技能")).toBeTruthy();
    expect(screen.getByText("记忆")).toBeTruthy();
  });

  it("expands the capability menu on an active capability page", () => {
    render(<Sidebar {...makeProps([])} skillsActive />);
    const head = screen.getByRole("button", { name: "Agent 能力" });
    expect(head.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("技能")).toBeTruthy();
  });
});

describe("Sidebar features workspace", () => {
  it("opens the ideas page from its own entry", () => {
    const onOpenIdeas = vi.fn();
    render(
      <Sidebar
        {...makeProps([])}
        workspace="features"
        onOpenIdeas={onOpenIdeas}
      />,
    );
    const entry = screen.getByRole("button", { name: /想法/ });
    fireEvent.click(entry);
    expect(onOpenIdeas).toHaveBeenCalled();
  });
});

describe("Sidebar new session entry", () => {
  it("shows a single new-session entry and marks it active", () => {
    const onNewSession = vi.fn();
    render(
      <Sidebar
        {...makeProps([session({ id: "a", title: "已有会话" })])}
        onNewSession={onNewSession}
        newSessionActive
      />,
    );
    const entry = screen.getByRole("button", { name: /新建会话/ });
    expect(entry.className).toContain("active");
    fireEvent.click(entry);
    expect(onNewSession).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /自动入口/ })).toBeNull();
  });
});

describe("Sidebar session archive", () => {
  it("keeps archived sessions behind a collapsed group", () => {
    render(
      <Sidebar
        {...makeProps([
          session({ id: "a", title: "当前会话" }),
          session({ id: "z", title: "归档会话", archived: true }),
        ])}
      />,
    );
    expect(screen.getByText("当前会话")).toBeTruthy();
    expect(screen.queryByText("归档会话")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /已归档/ }));
    expect(screen.getByText("归档会话")).toBeTruthy();
  });

  it("archives an active session and restores an archived one", () => {
    const onArchive = vi.fn();
    render(
      <Sidebar
        {...makeProps([
          session({ id: "a", title: "当前会话" }),
          session({ id: "z", title: "归档会话", archived: true }),
        ])}
        onArchiveSession={onArchive}
      />,
    );

    fireEvent.click(screen.getByTitle("归档会话"));
    expect(onArchive).toHaveBeenCalledWith("a", true);

    fireEvent.click(screen.getByRole("button", { name: /已归档/ }));
    fireEvent.click(screen.getByTitle("取消归档"));
    expect(onArchive).toHaveBeenCalledWith("z", false);
  });

  it("opens an archived session and keeps its row actions", () => {
    const onSelect = vi.fn();
    render(
      <Sidebar
        {...makeProps([session({ id: "z", title: "归档会话", archived: true })])}
        onSelectSession={onSelect}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /已归档/ }));
    fireEvent.click(screen.getByText("归档会话"));
    expect(onSelect).toHaveBeenCalledWith("z");
    expect(screen.getByTitle("重命名会话")).toBeTruthy();
    expect(screen.getByTitle("删除会话")).toBeTruthy();
  });

  it("disables archiving while the session is busy", () => {
    const onArchive = vi.fn();
    render(
      <Sidebar
        {...makeProps([session({ id: "a", busy: true })])}
        onArchiveSession={onArchive}
      />,
    );
    const button = screen.getByTitle("忙碌中，暂不能归档") as HTMLButtonElement;
    expect(button.disabled).toBe(true);

    fireEvent.click(button);
    expect(onArchive).not.toHaveBeenCalled();
  });

  it("sits directly above the Agent capability menu", () => {
    render(
      <Sidebar
        {...makeProps([
          session({ id: "a", title: "当前会话" }),
          session({ id: "z", title: "归档会话", archived: true }),
        ])}
      />,
    );
    const archivedGroup = screen
      .getByRole("button", { name: /已归档/ })
      .closest(".archived-group");
    const capabilitiesMenu = screen
      .getByRole("button", { name: "Agent 能力" })
      .closest(".sidebar-menu");
    expect(archivedGroup).not.toBeNull();
    expect(capabilitiesMenu).not.toBeNull();
    expect(archivedGroup?.nextElementSibling).toBe(capabilitiesMenu);
  });
});
