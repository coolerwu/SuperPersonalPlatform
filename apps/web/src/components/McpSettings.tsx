import { FormEvent, useEffect, useRef, useState } from "react";

import { api, errorText } from "../api";
import { formatTime } from "../format";
import type { McpEndpointState, McpPreRegisteredClient } from "../types";

type ClientRow = { clientId: string; clientName: string; redirectUri: string };

const SCOPE_LABELS: Record<string, string> = {
  "knowledge:read": "读",
  "knowledge:write": "写",
  "knowledge:danger": "删除",
};

function toRows(clients: McpPreRegisteredClient[]): ClientRow[] {
  return clients.map((client) => ({
    clientId: client.client_id,
    clientName: client.client_name,
    redirectUri: client.redirect_uris[0] ?? "",
  }));
}

export function McpSettings() {
  const [state, setState] = useState<McpEndpointState | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [baseUrl, setBaseUrl] = useState("");
  const [rows, setRows] = useState<ClientRow[]>([]);
  const [saving, setSaving] = useState(false);
  const [revoking, setRevoking] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const loaded = useRef(false);

  function fill(next: McpEndpointState) {
    setEnabled(next.config.enabled);
    setBaseUrl(next.config.public_base_url);
    setRows(toRows(next.config.pre_registered_clients));
  }

  useEffect(() => {
    let active = true;
    void api
      .getMcpEndpoint()
      .then((next) => {
        if (!active) return;
        setState(next);
        if (!loaded.current) {
          fill(next);
          loaded.current = true;
        }
      })
      .catch((exc) => {
        if (active) setError(errorText(exc));
      });
    return () => {
      active = false;
    };
  }, []);

  function updateRow(index: number, patch: Partial<ClientRow>) {
    setRows((current) =>
      current.map((row, i) => (i === index ? { ...row, ...patch } : row)),
    );
  }

  function addRow() {
    setRows((current) => [
      ...current,
      { clientId: "", clientName: "", redirectUri: "" },
    ]);
  }

  function removeRow(index: number) {
    setRows((current) => current.filter((_, i) => i !== index));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const clients = rows
        .filter((row) => row.clientId.trim())
        .map((row) => ({
          client_id: row.clientId.trim(),
          client_name: row.clientName.trim(),
          redirect_uris: row.redirectUri.trim() ? [row.redirectUri.trim()] : [],
        }));
      const next = await api.updateMcpEndpoint({
        enabled,
        public_base_url: baseUrl.trim(),
        pre_registered_clients: clients,
      });
      setState(next);
      fill(next);
      setNotice("已保存；启用后外部客户端可以通过 OAuth 连接。");
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setSaving(false);
    }
  }

  async function revoke(clientId: string) {
    if (revoking) return;
    setRevoking(clientId);
    setError("");
    setNotice("");
    try {
      const next = await api.revokeMcpClient(clientId);
      setState(next);
      setNotice("已撤销该客户端；它的全部令牌立即失效。");
    } catch (exc) {
      setError(errorText(exc));
    } finally {
      setRevoking("");
    }
  }

  const config = state?.config;
  const statusLabel = !config ? "读取中" : config.enabled ? "已启用" : "已停用";

  return (
    <>
      <div className="settings-subhead">接入状态</div>
      <div className="system-grid">
        <div><span>状态</span><strong>{statusLabel}</strong></div>
        <div><span>已授权客户端</span><strong>{state?.clients.length ?? 0}</strong></div>
      </div>

      <div className="settings-subhead">接入配置</div>
      <form className="editor" onSubmit={submit}>
        <label className="toggle-row" htmlFor="mcp-enabled">
          <input
            id="mcp-enabled"
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
          />
          <span>
            <strong>启用 MCP 接入点</strong>
            <small>停用后接入点与 OAuth 端点不可达，已发令牌全部失效</small>
          </span>
        </label>

        <label className="field-label" htmlFor="mcp-base-url">公网基址</label>
        <input
          id="mcp-base-url"
          value={baseUrl}
          onChange={(event) => setBaseUrl(event.target.value)}
          placeholder="https://mcp.example.com"
          disabled={!enabled}
        />
        <div className="hint">
          只填站点根地址，不带路径；TLS 与域名在反代或隧道上，应用本身不监听新端口。
        </div>

        <div className="settings-subhead">预注册客户端</div>
        <div className="hint">
          不经自助注册的客户端可以先在这里登记 client_id 与 redirect URI；名称只用于同意页展示。
        </div>
        {rows.map((row, index) => (
          <div className="mcp-client-row" key={index}>
            <input
              value={row.clientName}
              onChange={(event) => updateRow(index, { clientName: event.target.value })}
              placeholder="名称"
              disabled={!enabled}
            />
            <input
              value={row.clientId}
              onChange={(event) => updateRow(index, { clientId: event.target.value })}
              placeholder="client_id"
              disabled={!enabled}
            />
            <input
              value={row.redirectUri}
              onChange={(event) => updateRow(index, { redirectUri: event.target.value })}
              placeholder="https://…/callback"
              disabled={!enabled}
            />
            <button
              type="button"
              className="ghost-button"
              onClick={() => removeRow(index)}
              disabled={!enabled}
            >
              移除
            </button>
          </div>
        ))}
        <div className="form-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={addRow}
            disabled={!enabled}
          >
            添加客户端
          </button>
        </div>

        {error && <div className="error-banner">{error}</div>}
        {notice && <div className="hint">{notice}</div>}

        <div className="form-actions">
          <button className="primary" type="submit" disabled={saving}>
            {saving ? "保存中…" : "保存 MCP 接入点"}
          </button>
        </div>
      </form>

      <div className="settings-subhead">已授权客户端</div>
      {state && state.clients.length === 0 && (
        <div className="empty-note">还没有客户端完成授权。</div>
      )}
      {state && state.clients.length > 0 && (
        <div className="settings-agent-list">
          {state.clients.map((client) => (
            <div className="settings-agent-row" key={client.client_id}>
              <span className="settings-provider-name">
                {client.client_name || client.client_id}
              </span>
              <span className="settings-provider-meta">
                {(client.scopes ?? [])
                  .map((scope) => SCOPE_LABELS[scope] ?? scope)
                  .join(" · ")}
              </span>
              <span className="agent-row-badges">
                <span className="settings-provider-meta">
                  {client.created_at ? formatTime(client.created_at) : ""}
                </span>
                <button
                  type="button"
                  className="ghost-button"
                  disabled={revoking === client.client_id}
                  onClick={() => void revoke(client.client_id)}
                >
                  {revoking === client.client_id ? "撤销中…" : "撤销"}
                </button>
              </span>
            </div>
          ))}
        </div>
      )}
      <div className="hint">
        外部客户端按授予的 scope 使用知识库工具：读档包含 list、read、search、find、glob、random、status；
        写档包含新建、修改、追加、复制、移动；删除档包含删除笔记与附件。未授予的工具不会出现。
      </div>
    </>
  );
}
