"""Claude turns via the Agent SDK: warm client pool, streaming text, per-conversation clients, errors."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, RateLimitEvent,
                              ResultMessage, StreamEvent, TextBlock)

from jarvis.claude.auth import sdk_env
from jarvis.config import Tier

log = logging.getLogger(__name__)
EFFORT_RANK = {"low": 0, None: 1, "medium": 1, "high": 2, "xhigh": 3, "max": 4}
MISSING_SESSION = "No conversation found"


def make_options(cfg, tier: Tier, *, resume: str | None = None, system_prompt: str,
                 **extra: Any) -> ClaudeAgentOptions:
    opts = dict(model=tier.model, effort=tier.effort, resume=resume, cwd=str(cfg.paths.workspace),
                setting_sources=[], include_partial_messages=True, env=sdk_env(cfg.auth.mode),
                system_prompt=system_prompt, permission_mode=cfg.claude.permission_mode, tools=[])
    opts.update(extra)
    return ClaudeAgentOptions(**opts)


@dataclass
class TurnResult:
    tier: str = ""
    model: str = ""
    effort: str | None = None
    session_id: str | None = None
    ok: bool = True
    error: str | None = None
    first_text_ms: float | None = None
    duration_ms: float | None = None
    rate_limit: Any = None
    first_audio_ms: float | None = None
    capped: bool = False
    started: float = field(default_factory=time.perf_counter)


class ClientPool:
    """Keeps pre-connected clients for common configs so a request skips the ~3 s CLI start-up."""

    def __init__(self, make_options: Callable[..., ClaudeAgentOptions],
                 client_factory: Callable[[ClaudeAgentOptions], Any] = ClaudeSDKClient,
                 warm: list[Tier] | tuple = ()) -> None:
        self._make = make_options
        self._factory = client_factory
        self._warm = list(warm)
        self._spares: dict[Tier, Any] = {}
        self._tasks: set[asyncio.Task] = set()

    async def _connect(self, tier: Tier, resume: str | None = None):
        options = self._make(tier, resume=resume)
        stderr: list[str] = []
        if options is not None and getattr(options, "stderr", "unset") is None:
            options.stderr = stderr.append  # the SDK only puts the real reason here
        client = self._factory(options)
        try:
            await client.connect()
        except Exception as e:
            detail = " ".join(stderr[-5:])
            raise RuntimeError(f"{e} {detail}".strip()) from e
        try:
            client._jarvis_stderr = stderr
        except AttributeError:
            pass
        return client

    async def _fill(self, tier: Tier) -> None:
        try:
            self._spares[tier] = await self._connect(tier)
        except Exception as e:
            log.warning("could not pre-connect %s: %s", tier, e)

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def warm_up(self) -> None:
        await asyncio.gather(*(self._fill(t) for t in self._warm if t not in self._spares))

    async def take(self, tier: Tier, resume: str | None = None):
        if resume is None and tier in self._spares:
            client = self._spares.pop(tier)
            self._spawn(self._fill(tier))
            return client
        return await self._connect(tier, resume)

    def release(self, client) -> None:
        self._spawn(_disconnect(client))

    async def invalidate(self) -> None:
        """Drop spares (e.g. the system prompt changed) and pre-connect fresh ones."""
        spares, self._spares = self._spares, {}
        await asyncio.gather(*(_disconnect(c) for c in spares.values()))
        self._spawn(self.warm_up())

    async def close(self) -> None:
        pending = list(self._tasks)
        if pending:  # let in-flight connects/disconnects finish so CLI pipes close cleanly
            await asyncio.wait(pending, timeout=10)
        spares, self._spares = self._spares, {}
        await asyncio.gather(*(_disconnect(c) for c in spares.values()))


async def _disconnect(client) -> None:
    with contextlib.suppress(Exception):
        await client.disconnect()


class ClaudeRunner:
    on_rate_limit: Callable[[Any], None] | None = None

    async def stream(self, client, prompt: str, state: TurnResult) -> AsyncIterator[str]:
        await client.query(prompt)
        partial = False
        async for m in client.receive_response():
            if isinstance(m, StreamEvent):
                ev = m.event
                if ev.get("type") == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                    partial = True
                    if state.first_text_ms is None:
                        state.first_text_ms = (time.perf_counter() - state.started) * 1000
                    yield ev["delta"]["text"]
            elif isinstance(m, AssistantMessage):
                state.model = m.model or state.model
                if m.error:  # synthetic error message (rate limit, overload...): never read it aloud
                    state.ok, state.error = False, f"{m.error}: " + " ".join(
                        b.text for b in m.content if isinstance(b, TextBlock))
                    continue
                if not partial:
                    for block in m.content:
                        if isinstance(block, TextBlock) and block.text:
                            yield block.text
            elif isinstance(m, RateLimitEvent):
                state.rate_limit = m.rate_limit_info
                if self.on_rate_limit:
                    self.on_rate_limit(m.rate_limit_info)
            elif isinstance(m, ResultMessage):
                state.session_id = m.session_id
                state.duration_ms = (time.perf_counter() - state.started) * 1000
                if m.is_error:
                    state.ok = False
                    state.error = " ".join(x for x in (m.result, *(m.errors or []), m.subtype) if x)


def make_ask(cfg, tier: Tier, system_prompt: str, warm: bool = False, pool_cls=None, runner_cls=None):
    """One-shot, stateless Claude call (no tools) -> (ask(text) -> str, pool). Used by router and summarizer."""
    pool_cls, runner_cls = pool_cls or ClientPool, runner_cls or ClaudeRunner
    pool = pool_cls(lambda t, resume=None: make_options(cfg, t, resume=resume, system_prompt=system_prompt,
                                                        include_partial_messages=False, max_turns=1),
                    warm=[tier] if warm else [])
    runner = runner_cls()

    async def ask(text: str) -> str:
        client = await pool.take(tier)
        try:
            return "".join([d async for d in runner.stream(client, text, TurnResult())])
        finally:
            pool.release(client)
    return ask, pool


def spoken_error(state: TurnResult) -> str:
    rl = state.rate_limit
    if rl is not None and getattr(rl, "status", None) == "rejected":
        when = time.strftime("%H:%M", time.localtime(rl.resets_at)) if rl.resets_at else "later"
        return f"I've reached the usage limit. It resets at {when}."
    return "Sorry, I couldn't reach Claude just now."


@dataclass
class _ConvClient:
    client: Any
    tier: Tier
    pending: asyncio.Task | None = None


Route = Callable[[str], Awaitable[tuple[str, str]]]


async def _default_route(text: str) -> tuple[str, str]:
    return "default", text


class ClaudeResponder:
    """Implements the Assistant's Responder protocol on top of Claude."""

    def __init__(self, cfg, runner: ClaudeRunner, pool: ClientPool, route: Route | None = None) -> None:
        self.cfg, self.runner, self.pool = cfg, runner, pool
        self.route = route or _default_route
        self._clients: dict[str, _ConvClient] = {}
        self.last_result: TurnResult | None = None
        self.on_turn_done: Callable[[TurnResult, str], None] | None = None
        self.cap: Callable[[str], tuple[str, bool]] | None = None  # usage cap (heavy/max -> hard)
        self._cap_announced_at = 0.0

    def on_first_audio(self) -> None:
        st = self.last_result
        if st and st.first_audio_ms is None:
            st.first_audio_ms = (time.perf_counter() - st.started) * 1000

    def context_line(self) -> str:
        now = time.strftime("%A %d %B %Y, %H:%M",
                            time.localtime(time.time() + self.cfg.time_offset_minutes * 60))
        return f"[Context: local time {now}; location {self.cfg.weather.label}]"

    async def _client_for(self, conv, tier: Tier):
        cc = self._clients.get(conv.id)
        if cc and cc.pending:
            with contextlib.suppress(Exception):
                await cc.pending
            cc.pending = None
        if cc and EFFORT_RANK.get(tier.effort, 1) <= EFFORT_RANK.get(cc.tier.effort, 1):
            if tier.model != cc.tier.model:
                await cc.client.set_model(tier.model)
                cc.tier = Tier(tier.model, cc.tier.effort)
            return cc.client
        if cc:  # needs more effort than this client has: reopen the same session with the new options
            self.pool.release(cc.client)
            del self._clients[conv.id]
        client = await self.pool.take(tier, resume=conv.session_id)
        self._clients[conv.id] = _ConvClient(client, tier)
        return client

    async def respond(self, text: str, conv) -> AsyncIterator[str]:
        self.on_turn_end()  # flush a previous turn that was never closed
        tier_name, text = await self.route(text)
        capped = False
        if self.cap:
            tier_name, capped = self.cap(tier_name)
        tier = self.cfg.tier(tier_name)
        state = self.last_result = TurnResult(tier=tier_name, model=tier.model, effort=tier.effort, capped=capped)
        if capped and time.time() - self._cap_announced_at > 5 * 3600:
            self._cap_announced_at = time.time()
            yield "I'm close to the usage limit, so I'll use a lighter model for now. "
        base_prompt = f"{self.context_line()}\n{text}"
        said = False
        for attempt in (1, 2):
            prompt = base_prompt
            if conv.session_id is None and conv.seed_summary and not conv.turns:
                prompt = (f"[We are continuing an earlier conversation. Summary of it: {conv.seed_summary}]\n"
                          f"{prompt}")
            client = None
            try:
                client = await self._client_for(conv, tier)
                gen = self.runner.stream(client, prompt, state)
                try:
                    async for d in gen:
                        said = True
                        yield d
                except (GeneratorExit, asyncio.CancelledError):
                    self._interrupt(conv, client, gen)
                    raise
            except (GeneratorExit, asyncio.CancelledError):
                raise
            except Exception as e:
                log.warning("claude turn failed: %s", e)
                state.ok, state.error = False, str(e)
            missing = MISSING_SESSION in (state.error or "") or MISSING_SESSION in " ".join(
                getattr(client, "_jarvis_stderr", []) or [])
            if not state.ok and not said and attempt == 1 and conv.session_id and missing:
                log.info("session %s no longer exists; starting fresh with its summary", conv.session_id)
                self._drop(conv)
                conv.session_id = None
                state.ok, state.error, state.session_id = True, None, None
                continue
            break
        if state.ok:
            conv.session_id = state.session_id or conv.session_id
            conv.models.append(state.model)
        else:
            self._drop(conv)
            if not said:
                yield spoken_error(state)
        self._finish(state, text)

    def _finish(self, state: TurnResult, text: str) -> None:
        if state.duration_ms is None:
            state.duration_ms = (time.perf_counter() - state.started) * 1000
        self._pending_log = (state, text)  # logged by on_turn_end(), once speech has started/finished

    def on_turn_end(self) -> None:
        pending, self._pending_log = getattr(self, "_pending_log", None), None
        if pending and self.on_turn_done:
            self.on_turn_done(*pending)

    def _interrupt(self, conv, client, gen) -> None:
        async def stop():
            with contextlib.suppress(Exception):
                await gen.aclose()
            with contextlib.suppress(Exception):
                await client.interrupt()
                async for _ in client.receive_response():  # drain until the aborted ResultMessage
                    pass
        task = asyncio.create_task(stop())
        cc = self._clients.get(conv.id)
        if cc:
            cc.pending = task

    def _drop(self, conv) -> None:
        cc = self._clients.pop(conv.id, None)
        if cc:
            self.pool.release(cc.client)

    async def end(self, conv) -> None:
        cc = self._clients.pop(conv.id, None)
        if cc:
            if cc.pending:
                with contextlib.suppress(Exception):
                    await cc.pending
            await _disconnect(cc.client)
