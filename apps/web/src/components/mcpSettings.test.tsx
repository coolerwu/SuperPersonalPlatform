import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../api";
import type { McpEndpointState } from "../types";
import { McpSettings } from "./McpSettings";

vi.mock("../api", () => ({
  api: {
    getMcpEndpoint: vi.fn(),
    updateMcpEndpoint: vi.fn(),
    revokeMcpClient: vi.fn(),
  },
  errorText: (exc: unknown) => String(exc),
}));

function state(overrides: Partial<McpEndpointState> = {}): McpEndpointState {
  return {
    config: {
      enabled: false,
      public_base_url: "",
      pre_registered_clients: [],
    },
    clients: [],
    ...overrides,
  };
}

beforeEach(() => {
  vi.mocked(api.getMcpEndpoint).mockReset();
  vi.mocked(api.updateMcpEndpoint).mockReset();
  vi.mocked(api.revokeMcpClient).mockReset();
});

describe("McpSettings", () => {
  it("keeps configuration disabled until the endpoint is enabled", async () => {
    vi.mocked(api.getMcpEndpoint).mockResolvedValue(state());
    render(<McpSettings />);
    const base = (await screen.findByLabelText("公网基址")) as HTMLInputElement;
    expect(base.disabled).toBe(true);
    const addButton = screen.getByRole("button", {
      name: "添加客户端",
    }) as HTMLButtonElement;
    expect(addButton.disabled).toBe(true);

    fireEvent.click(screen.getByLabelText(/启用 MCP 接入点/));
    expect(base.disabled).toBe(false);
    expect(addButton.disabled).toBe(false);
  });

  it("saves the form and revokes an authorized client", async () => {
    const initial = state({
      config: {
        enabled: true,
        public_base_url: "https://mcp.example.com",
        pre_registered_clients: [],
      },
      clients: [
        {
          client_id: "chatgpt",
          client_name: "ChatGPT",
          scopes: ["knowledge:read", "knowledge:write"],
          created_at: null,
          last_used_at: null,
        },
      ],
    });
    vi.mocked(api.getMcpEndpoint).mockResolvedValue(initial);
    vi.mocked(api.updateMcpEndpoint).mockImplementation(async (payload) => ({
      config: payload,
      clients: initial.clients,
    }));
    vi.mocked(api.revokeMcpClient).mockResolvedValue({
      ...initial,
      clients: [],
    });

    render(<McpSettings />);
    await screen.findByDisplayValue("https://mcp.example.com");
    fireEvent.click(screen.getByRole("button", { name: "保存 MCP 接入点" }));
    await waitFor(() =>
      expect(api.updateMcpEndpoint).toHaveBeenCalledWith({
        enabled: true,
        public_base_url: "https://mcp.example.com",
        pre_registered_clients: [],
      }),
    );

    fireEvent.click(await screen.findByRole("button", { name: "撤销" }));
    await waitFor(() =>
      expect(api.revokeMcpClient).toHaveBeenCalledWith("chatgpt"),
    );
  });
});
