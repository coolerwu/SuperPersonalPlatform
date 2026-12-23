"""Automatic-entry routing agent.

When a message is submitted from the web auto entry, this module runs a
process-local, invisible routing agent before the message is enqueued. The
agent works through read-only platform tools (list sessions, read a candidate's
recent messages, keyword search) and ends with one ``route`` call that names a
candidate session or ``new``. There is no timeout: the run lasts until the
agent decides or the call itself fails. Cancellation (the user pressed 取消) is
explicit and wins even if a decision was just produced.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from app.services import sdk_bridge
from app.services.claude_env import build_claude_env, claude_paths
from app.services.identifiers import is_canonical_uuid

logger = logging.getLogger(__name__)

SERVER_NAME = "session_router"
ROUTER_PROJECT_DIR = "_router"
MAX_RECENT_MESSAGES = 10
MAX_EARLY_USER_MESSAGES = 2
MAX_READ_CHARS = 8000
MAX_SEARCH_HITS = 20
MAX_SEARCH_CHARS = 6000
SNIPPET_RADIUS = 60

ROUTER_TOOL_NAMES = (
    "list_sessions",
    "read_session_recent",
    "search_sessions",
    "route",
)

ROUTER_SYSTEM_PROMPT = (
    "你是平台的会话路由器：只负责判断用户在自动入口新发的这条消息应该续接哪一条已有的自动会话，"
    "还是新开一条自动会话；不要回答用户的问题本身。\n"
    "只能从 list_sessions 返回的 candidates 里选会话；not_selectable 里的会话（手动或已归档）只作背景，"
    "不能作为目标。candidates 为空时直接 route(\"new\")。\n"
    "拿不准时优先选择新开，避免把两个话题混进同一条会话；尽量避开标着 busy=true 的忙碌会话，"
    "除非新消息明显是同一话题的延续。\n"
    "需要时先用 list_sessions 看清单，再按需调用 read_session_recent 或 search_sessions 了解候选内容；"
    "不要读无关会话。\n"
    "判断完成后必须调用 route 恰好一次：续接填候选的 session_id，新开填 \"new\"。"
    "调用 route 后立即结束，不要再输出任何正文。"
)


class RouteError(Exception):
    """Readable routing failure surfaced to the user (no fallback)."""


class RouteCancelled(Exception):
    """The user cancelled this routing attempt."""


@dataclass(frozen=True)
class RouteDecision:
    session_id: str
    created: bool = False
    reason: str = ""


@dataclass
class RouteState:
    """Mutable decision holder shared with the router tool handlers."""

    decision: str | None = None
    reason: str = ""

    def selectable_error(self, target: str, selectable: set[str]) -> str | None:
        if target == "new":
            return None
        if target in selectable:
            return None
        return (
            f"无法路由到 {target!r}：它不是可选候选。"
            "请从 candidates 里选一个 session_id，或用 \"new\" 表示新开。"
        )

    def accept(self, target: str, reason: str = "") -> None:
        if self.decision is None:
            self.decision = target
            self.reason = reason


class RouteView:
    """Read-only view over one Agent's sessions for a routing run."""

    def __init__(
        self,
        agent_id: str,
        catalog: Any,
        rows: list[dict[str, Any]],
        auto_ids: set[str],
        busy_check: Callable[[str], bool] | None = None,
    ) -> None:
        self.agent_id = agent_id
        self._catalog = catalog
        self._rows = rows
        self._auto_ids = auto_ids
        self._busy = busy_check or (lambda _sid: False)
        self._messages_cache: dict[str, list[dict[str, Any]]] = {}
        self._selectable = {
            row["id"]
            for row in rows
            if row["id"] in auto_ids and not row.get("archived")
        }

    @classmethod
    async def collect(
        cls,
        agent_id: str,
        catalog: Any,
        modes: Any,
        registry: Any | None = None,
    ) -> "RouteView":
        rows = await catalog.list_sessions(agent_id)
        auto_ids = await modes.auto_ids()
        busy_check = (
            (lambda sid: bool(registry.is_busy(sid)))
            if registry is not None and hasattr(registry, "is_busy")
            else None
        )
        return cls(agent_id, catalog, rows, auto_ids, busy_check)

    def selectable_ids(self) -> set[str]:
        return set(self._selectable)

    def has_session(self, session_id: str) -> bool:
        return any(row["id"] == session_id for row in self._rows)

    def is_auto(self, session_id: str) -> bool:
        return session_id in self._auto_ids

    def add_pending(self, session_id: str, title: str, last_modified_ms: int) -> None:
        """Expose an auto session created moments ago whose transcript is not
        on disk yet, so a serial follow-up routing can still continue it."""
        if any(row["id"] == session_id for row in self._rows):
            return
        self._rows.append(
            {
                "id": session_id,
                "title": title,
                "last_modified": last_modified_ms,
                "archived": False,
            }
        )
        self._auto_ids.add(session_id)
        self._selectable.add(session_id)

    def _title(self, session_id: str) -> str:
        for row in self._rows:
            if row["id"] == session_id:
                return str(row.get("title") or "新会话")
        return ""

    async def _messages(self, session_id: str) -> list[dict[str, Any]]:
        cached = self._messages_cache.get(session_id)
        if cached is not None:
            return cached
        rows = await self._catalog.messages(session_id, agent_id=self.agent_id)
        conversation = [
            row
            for row in rows
            if row.get("role") in ("user", "assistant")
            and str(row.get("content") or "").strip()
        ]
        self._messages_cache[session_id] = conversation
        return conversation

    async def list_payload(self) -> dict[str, Any]:
        candidates: list[dict[str, Any]] = []
        not_selectable: list[dict[str, Any]] = []
        for row in self._rows:
            session_id = row["id"]
            is_auto = session_id in self._auto_ids
            archived = bool(row.get("archived"))
            entry = {
                "session_id": session_id,
                "title": str(row.get("title") or "新会话"),
                "mode": "auto" if is_auto else "manual",
                "archived": archived,
                "last_activity_ms": int(row.get("last_modified") or 0),
                "busy": bool(self._busy(session_id)),
            }
            if session_id in self._selectable:
                entry["message_count"] = len(await self._messages(session_id))
                candidates.append(entry)
            else:
                not_selectable.append(entry)
        return {"candidates": candidates, "not_selectable": not_selectable}

    async def recent(self, session_id: str) -> dict[str, Any]:
        if session_id not in self._selectable:
            raise ValueError("not a selectable candidate")
        conversation = await self._messages(session_id)
        tail = conversation[-MAX_RECENT_MESSAGES:]
        early_users = [
            row for row in conversation if row.get("role") == "user"
        ][:MAX_EARLY_USER_MESSAGES]
        early_ids = {id(row) for row in early_users}
        tail_ids = {id(row) for row in tail}
        budget = MAX_READ_CHARS
        truncated = False
        contents: dict[int, str] = {}
        # Recent messages get the budget first; the earliest user messages
        # (topic anchors) only fill what is left so a long old paste cannot
        # push the latest exchange out.
        for row in tail + early_users:
            key = id(row)
            if key in contents:
                continue
            content = str(row.get("content") or "")
            if len(content) > budget:
                content = content[:budget]
                truncated = True
            budget -= len(content)
            contents[key] = content
            if budget <= 0:
                truncated = True
                break
        # Output in reading order: earliest user anchors, then the recent tail.
        ordered = [row for row in early_users if id(row) not in tail_ids] + tail
        messages = [
            {
                "role": row.get("role"),
                "content": contents[id(row)],
                "earliest": id(row) in early_ids,
            }
            for row in ordered
            if id(row) in contents
        ]
        return {
            "session_id": session_id,
            "title": self._title(session_id),
            "messages": messages,
            "truncated": truncated,
        }

    async def search(
        self, keyword: str, session_id: str | None = None
    ) -> dict[str, Any]:
        term = keyword.strip()
        if not term:
            return {"hits": [], "truncated": False, "note": "keyword is empty"}
        if session_id is not None:
            if session_id not in self._selectable:
                raise ValueError("not a selectable candidate")
            targets = [session_id]
        else:
            targets = [row["id"] for row in self._rows if row["id"] in self._selectable]
        needle = term.lower()
        hits: list[dict[str, Any]] = []
        budget = MAX_SEARCH_CHARS
        truncated = False
        for sid in targets:
            conversation = await self._messages(sid)
            for row in conversation:
                text = str(row.get("content") or "")
                index = text.lower().find(needle)
                if index < 0:
                    continue
                start = max(0, index - SNIPPET_RADIUS)
                end = min(len(text), index + len(term) + SNIPPET_RADIUS)
                snippet = text[start:end]
                if len(snippet) > budget:
                    snippet = snippet[:budget]
                    truncated = True
                budget -= len(snippet)
                hits.append(
                    {
                        "session_id": sid,
                        "title": self._title(sid),
                        "role": row.get("role"),
                        "snippet": snippet,
                    }
                )
                if len(hits) >= MAX_SEARCH_HITS or budget <= 0:
                    truncated = True
                    return {"hits": hits, "truncated": True}
        return {"hits": hits, "truncated": truncated}


def _text(payload: Any, *, error: bool = False) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if error:
        result["is_error"] = True
    return result


def allowed_tool_names() -> list[str]:
    return [f"mcp__{SERVER_NAME}__{name}" for name in ROUTER_TOOL_NAMES]


def build_router_server(view: RouteView, state: RouteState) -> Any:
    """Build the SDK MCP server exposing the routing tools."""
    from claude_agent_sdk import create_sdk_mcp_server, tool

    selectable = view.selectable_ids()

    @tool(
        "list_sessions",
        "列出当前 Agent 的会话：candidates 是可选候选（未归档的自动会话，带标题、最后活动时间、忙碌、消息数）；"
        "not_selectable 是手动或已归档的会话，只作背景、不可选。",
        {"type": "object", "properties": {}},
    )
    async def list_sessions(args: dict[str, Any]) -> dict[str, Any]:
        return _text(await view.list_payload())

    @tool(
        "read_session_recent",
        "读一条候选会话的消息：最近 10 条，加上最早的两条用户消息帮助判断话题；有字符上限。",
        {
            "type": "object",
            "properties": {"session_id": {"type": "string", "description": "候选会话 id"}},
            "required": ["session_id"],
        },
    )
    async def read_session_recent(args: dict[str, Any]) -> dict[str, Any]:
        target = str(args.get("session_id") or "")
        if target not in selectable:
            return _text(f"会话 {target!r} 不是可选候选，不能读取。", error=True)
        return _text(await view.recent(target))

    @tool(
        "search_sessions",
        "按关键词在候选会话（或指定的一条候选会话）里搜索，返回命中片段；有命中条数与字符上限。",
        {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "关键词"},
                "session_id": {
                    "type": "string",
                    "description": "可选：只搜这一条候选会话",
                },
            },
            "required": ["keyword"],
        },
    )
    async def search_sessions(args: dict[str, Any]) -> dict[str, Any]:
        keyword = str(args.get("keyword") or "")
        target = args.get("session_id")
        if target is not None:
            target = str(target)
            if target not in selectable:
                return _text(f"会话 {target!r} 不是可选候选，不能搜索。", error=True)
        return _text(await view.search(keyword, target))

    @tool(
        "route",
        "给出最终去向并结束：续接某条候选会话填它的 session_id；新开会话填 \"new\"。只能调用一次。",
        {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "候选会话 id，或 new 表示新开自动会话",
                },
                "reason": {"type": "string", "description": "可选的简短理由"},
            },
            "required": ["session_id"],
        },
    )
    async def route(args: dict[str, Any]) -> dict[str, Any]:
        target = str(args.get("session_id") or "").strip()
        error = state.selectable_error(target, selectable)
        if error is not None:
            return _text(error, error=True)
        state.accept(target, str(args.get("reason") or ""))
        return _text({"ok": True, "route": target})

    return create_sdk_mcp_server(
        name=SERVER_NAME,
        version="1.0.0",
        tools=[list_sessions, read_session_recent, search_sessions, route],
    )


ROUTER_PROMPT_TEMPLATE = (
    "用户在自动入口发来一条新消息：\n"
    "<<<\n{content}\n>>>\n\n"
    "请判断它应该续接哪一条自动会话，还是新开一条。先看会话清单，必要时读候选内容或搜索，"
    "最后调用 route 给出结论。"
)


class SessionRouter:
    """Runs one routing agent per auto-entry submission, serially per Agent."""

    def __init__(
        self,
        store: Any,
        catalog: Any,
        *,
        modes: Any,
        registry: Any | None = None,
        home: Path | None = None,
        client_factory: Callable[[Any], Any] | None = None,
        session_cleaner: Callable[[str], Any] | None = None,
        agent_runner: Callable[..., Any] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._store = store
        self._catalog = catalog
        self._modes = modes
        self._registry = registry
        self._home = home
        self._factory = client_factory
        self._cleaner = session_cleaner
        self._agent_runner = agent_runner
        self._clock = clock
        self._locks: dict[str, asyncio.Lock] = {}
        self._tasks: dict[str, asyncio.Task[RouteDecision]] = {}
        self._cancelled: set[str] = set()
        # Auto sessions created by routing that no catalog scan can see yet
        # (their first turn has not written a transcript). Kept per Agent so
        # serial routing can continue them.
        self._pending_created: dict[str, list[tuple[str, int]]] = {}

    def _lock_for(self, agent_id: str) -> asyncio.Lock:
        lock = self._locks.get(agent_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[agent_id] = lock
        return lock

    async def route(
        self, agent_id: str, content: str, *, request_id: str
    ) -> RouteDecision:
        self._cancelled.discard(request_id)
        task = asyncio.create_task(
            self._route_locked(agent_id, content, request_id),
            name=f"route-{request_id[:8]}",
        )
        self._tasks[request_id] = task
        try:
            return await task
        except asyncio.CancelledError:
            if request_id in self._cancelled:
                raise RouteCancelled() from None
            raise
        finally:
            if self._tasks.get(request_id) is task:
                self._tasks.pop(request_id, None)

    async def cancel(self, request_id: str) -> bool:
        """Abort one in-flight routing attempt; the decision is discarded."""
        self._cancelled.add(request_id)
        while len(self._cancelled) > 1024:
            self._cancelled.pop()
        task = self._tasks.get(request_id)
        if task is None:
            return False
        task.cancel()
        return True

    def consume_cancelled(self, request_id: str) -> bool:
        if request_id in self._cancelled:
            self._cancelled.discard(request_id)
            return True
        return False

    async def abandon(self, session_id: str) -> None:
        """Undo a created auto session when it never received its message."""
        self._forget_pending(session_id)
        try:
            await self._modes.remove(session_id)
        except Exception:  # noqa: BLE001 - best effort rollback
            logger.warning(
                "router abandon failed session=%s", session_id, exc_info=True
            )

    def _forget_pending(self, session_id: str) -> None:
        for agent_id, entries in list(self._pending_created.items()):
            kept = [entry for entry in entries if entry[0] != session_id]
            if kept:
                self._pending_created[agent_id] = kept
            else:
                self._pending_created.pop(agent_id, None)

    async def _route_locked(
        self, agent_id: str, content: str, request_id: str
    ) -> RouteDecision:
        async with self._lock_for(agent_id):
            if request_id in self._cancelled:
                raise asyncio.CancelledError()
            settings = await self._store.get()
            agent = next((item for item in settings.agents if item.id == agent_id), None)
            if agent is None:
                raise RouteError("路由失败：找不到这个 Agent")
            provider = agent.provider
            if not (provider.base_url and provider.model and provider.api_key):
                raise RouteError("路由失败：Provider 的 base_url / model / api_key 未配置")
            view = await RouteView.collect(
                agent_id, self._catalog, self._modes, self._registry
            )
            self._merge_pending(agent_id, view)
            state = RouteState()
            if self._agent_runner is not None:
                await self._agent_runner(agent, content, view, state)
            else:
                await self._run_agent(agent, content, view, state)
            if request_id in self._cancelled:
                raise asyncio.CancelledError()
            if state.decision is None:
                raise RouteError("路由失败：路由 Agent 没有给出去向决定")
            if state.decision == "new":
                session_id = str(uuid.uuid4())
                try:
                    await self._modes.set_mode(session_id, "auto")
                    self._remember_created(agent_id, session_id)
                except asyncio.CancelledError:
                    await self.abandon(session_id)
                    raise
                if request_id in self._cancelled:
                    await self.abandon(session_id)
                    raise asyncio.CancelledError()
                return RouteDecision(
                    session_id=session_id, created=True, reason=state.reason
                )
            if state.decision not in view.selectable_ids():
                raise RouteError("路由失败：路由 Agent 选了不可用的会话")
            if not is_canonical_uuid(state.decision):
                raise RouteError("路由失败：路由 Agent 给出了无效的会话 id")
            return RouteDecision(session_id=state.decision, reason=state.reason)

    def _now_ms(self) -> int:
        if self._clock is not None:
            return int(self._clock() * 1000)
        import time

        return int(time.time() * 1000)

    def _remember_created(self, agent_id: str, session_id: str) -> None:
        entries = self._pending_created.setdefault(agent_id, [])
        entries.append((session_id, self._now_ms()))
        del entries[:-5]

    def _merge_pending(self, agent_id: str, view: RouteView) -> None:
        entries = self._pending_created.get(agent_id)
        if not entries:
            return
        kept: list[tuple[str, int]] = []
        for session_id, created_ms in entries:
            if view.has_session(session_id):
                # The transcript is visible now; the catalog row takes over.
                continue
            if not view.is_auto(session_id):
                # Taken over (or never persisted) since creation.
                continue
            view.add_pending(session_id, "新会话", created_ms)
            kept.append((session_id, created_ms))
        if kept:
            self._pending_created[agent_id] = kept
        else:
            self._pending_created.pop(agent_id, None)

    def _build_options(self, agent: Any, view: RouteView, state: RouteState) -> Any:
        options_class = sdk_bridge.options_class()
        workspace_tmp = claude_paths(self._home)["tmp"] / "router"
        workspace_tmp.mkdir(parents=True, exist_ok=True)
        env = build_claude_env(agent, home=self._home)
        # A separate project dir keeps routing transcripts out of every
        # Agent's session directory; the file is best-effort deleted below.
        env["CLAUDE_CODE_PROJECT_DIR_NAME"] = ROUTER_PROJECT_DIR
        return options_class(
            cwd=str(workspace_tmp),
            env=env,
            tools=[],
            mcp_servers={SERVER_NAME: build_router_server(view, state)},
            strict_mcp_config=True,
            allowed_tools=allowed_tool_names(),
            permission_mode="bypassPermissions",
            system_prompt={
                "type": "preset",
                "preset": "claude_code",
                "append": ROUTER_SYSTEM_PROMPT,
            },
            setting_sources=[],
        )

    async def _run_agent(
        self, agent: Any, content: str, view: RouteView, state: RouteState
    ) -> None:
        from claude_agent_sdk import ResultMessage

        options = self._build_options(agent, view, state)
        if self._factory is not None:
            client = self._factory(options)
        else:
            client = sdk_bridge.claude_client_class()(options)
        router_session_id = str(uuid.uuid4())
        try:
            await client.connect()
            await client.query(ROUTER_PROMPT_TEMPLATE.format(content=content))
            async for message in client.receive_messages():
                if isinstance(message, ResultMessage):
                    reported = getattr(message, "session_id", None)
                    if isinstance(reported, str) and is_canonical_uuid(reported):
                        router_session_id = reported
                    break
        except asyncio.CancelledError:
            raise
        except RouteError:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced as a readable failure
            logger.exception("routing agent failed agent=%s", agent.id)
            raise RouteError(
                f"路由失败：路由 Agent 调用出错（{type(exc).__name__}: {exc}）"
            ) from exc
        finally:
            try:
                await asyncio.wait_for(client.disconnect(), timeout=5)
            except Exception:  # noqa: BLE001 - best-effort teardown
                logger.debug("router client disconnect failed", exc_info=True)
            await self._cleanup_router_session(router_session_id)

    async def _cleanup_router_session(self, session_id: str) -> None:
        try:
            if self._cleaner is not None:
                result = self._cleaner(session_id)
                if asyncio.iscoroutine(result):
                    await result
            else:
                await asyncio.to_thread(sdk_bridge.delete_session, session_id)
        except Exception:  # noqa: BLE001 - cleanup is best-effort
            logger.debug("router transcript cleanup failed", exc_info=True)
