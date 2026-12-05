"""The orchestrator: IDLE -> LISTENING -> THINKING -> SPEAKING -> FOLLOWUP -> IDLE."""
from __future__ import annotations

import asyncio
import contextlib
import difflib
import logging
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import AsyncIterator, Awaitable, Callable, Protocol

import numpy as np

from jarvis.confirm_text import parse_yes_no
from jarvis.local_commands import parse_local_command
from jarvis.memory.recall import parse_recall
from jarvis.speech_text import CodeFenceFilter, SentenceSplitter, sanitize_for_speech
from jarvis.wake_text import is_noise_transcript, strip_wake_prefix

log = logging.getLogger(__name__)
PREROLL_FRAMES = 19  # ~1.5 s kept for the bare-"jarvis" candidate path


class State(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    FOLLOWUP = "followup"
    MUTED = "muted"


@dataclass
class Conversation:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    session_id: str | None = None
    turns: list[tuple[str, str]] = field(default_factory=list)
    started_at: float = field(default_factory=time.time)
    seed_summary: str | None = None
    models: list[str] = field(default_factory=list)


class Responder(Protocol):
    def respond(self, text: str, conversation: Conversation) -> AsyncIterator[str]: ...


class EchoResponder:
    async def respond(self, text: str, conversation: Conversation) -> AsyncIterator[str]:
        yield f"You said: {text}"


Recorder = Callable[[asyncio.Queue, float], Awaitable[np.ndarray | None]]


CHAT_IDLE_SECONDS = 15 * 60  # a typed chat quiet this long is saved and a new one starts


class Assistant:
    def __init__(self, cfg, *, mic, wake, recorder: Recorder, transcriber, speaker, responder: Responder,
                 bus, chime: Callable[[str], None]) -> None:
        self.cfg = cfg
        self.mic, self.wake, self.recorder = mic, wake, recorder
        self.transcriber, self.speaker, self.responder = transcriber, speaker, responder
        self.bus, self.chime = bus, chime
        self.state: State | None = None
        self.muted = False
        self.on_conversation_end: Callable[[Conversation], Awaitable[None]] | None = None
        self._preroll: deque[np.ndarray] = deque(maxlen=PREROLL_FRAMES)
        self._q: asyncio.Queue | None = None
        self._paused = asyncio.Event()  # frames reserved for a confirmation
        self._background: set[asyncio.Task] = set()
        self.end_timeout = 180.0
        self.recall_lookup: Callable[[str], Awaitable[list]] | None = None  # topic or '__last__' -> matches
        self.on_local_command: Callable[[str], Awaitable[str | None]] | None = None
        self._typed: asyncio.Queue[str] = asyncio.Queue()  # messages typed in the dashboard chat
        self._chat: Conversation | None = None
        self._chat_at = 0.0

    # -- public ---------------------------------------------------------
    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        if self.state in (None, State.IDLE, State.MUTED):
            self._set_state(State.MUTED if muted else State.IDLE)

    def submit_text(self, text: str) -> None:
        """A message typed in the dashboard chat; answered in text (no voice) after any current turn."""
        self._typed.put_nowait(text)

    def new_chat(self) -> None:
        self._end_chat()

    async def run(self) -> None:
        self._q = self.mic.subscribe()
        self._set_state(State.MUTED if self.muted else State.IDLE)
        frame_t: asyncio.Task | None = None
        text_t: asyncio.Task | None = None
        try:
            while True:
                frame_t = frame_t or asyncio.create_task(self._q.get())
                text_t = text_t or asyncio.create_task(self._typed.get())
                done, _ = await asyncio.wait({frame_t, text_t}, return_when=asyncio.FIRST_COMPLETED)
                if text_t in done:
                    text, text_t = text_t.result(), None
                    if not frame_t.done():
                        frame_t.cancel()  # the turn below reads the microphone queue itself
                    frame_t = None
                    await self._guarded(self._text_turn(text))
                    continue
                frame, frame_t = frame_t.result(), None
                self._preroll.append(frame)
                if self.muted:
                    continue
                hit = self.wake.process(frame)
                if hit:
                    await self._guarded(self._on_wake(hit))
        finally:
            for t in (frame_t, text_t):
                if t:
                    t.cancel()
            self.mic.unsubscribe(self._q)

    async def _guarded(self, coro) -> None:
        try:
            await coro
        except Exception as e:  # keep listening whatever broke (device unplugged, disk full...)
            log.exception("turn failed")
            self.bus.publish("error", message=f"{type(e).__name__}: {e}")
            with contextlib.suppress(Exception):
                self.chime("error")
            self.wake.speaking = False
            self._idle()

    async def _text_turn(self, text: str) -> None:
        now = time.monotonic()
        if self._chat is not None and now - self._chat_at > CHAT_IDLE_SECONDS:
            self._end_chat()
        if self._chat is None:
            self._chat = Conversation()
        self._chat_at = now
        log.info("typed: %r", text)
        self.bus.publish("transcript", text=text, typed=True)
        try:
            await self._turn(self._chat, text, voice=False)
        finally:
            self._idle()

    def _end_chat(self) -> None:
        conv, self._chat = self._chat, None
        if conv is not None:
            self._finish(conv)

    def _finish(self, conv: Conversation) -> None:
        if conv.turns:
            self.bus.publish("conversation_end", conversation_id=conv.id, turns=len(conv.turns))
            if self.on_conversation_end:
                task = asyncio.create_task(self._end_in_background(conv))
                self._background.add(task)
                task.add_done_callback(self._background.discard)

    async def confirm(self, question: str) -> bool:
        """Ask a yes/no question out loud (after current speech) and listen. Silence/unclear = False."""
        self._paused.set()
        previous = self.state
        try:
            if hasattr(self.speaker, "drain"):
                await self.speaker.drain()
            self.bus.publish("confirm", question=question)
            await self.speaker.say_now(question)
            self.chime("wake")
            self._discard_backlog()  # never let Jarvis's own voice answer the question
            self._set_state(State.LISTENING)
            audio = await self.recorder(self._q, self.cfg.confirm_timeout_seconds)
            answer = None
            if audio is not None:
                heard = await self.transcriber.transcribe(audio)
                self.bus.publish("transcript", text=heard)
                answer = None if self._is_echo(heard, question) else parse_yes_no(heard)
            ok = answer is True
            self.bus.publish("confirm", question=question, answer=ok)
            return ok
        finally:
            self._paused.clear()
            self.wake.reset()
            if previous:
                self._set_state(previous)

    # -- internals ------------------------------------------------------
    def _set_state(self, state: State) -> None:
        if state != self.state:
            self.state = state
            self.bus.publish("state", state=state.value)

    def _idle(self) -> None:
        self.wake.speaking = False
        self._set_state(State.MUTED if self.muted else State.IDLE)

    async def _listen(self, start_timeout: float, preroll: list[np.ndarray] | None = None,
                      require_prefix: bool = False) -> str | None:
        """Record + transcribe. Returns cleaned request text, or None (nothing usable)."""
        audio = await self.recorder(self._q, start_timeout)
        self.wake.reset()
        if audio is None:
            return None
        if preroll:
            audio = np.concatenate([*preroll, audio])
        text = (await self.transcriber.transcribe(audio)).strip()
        log.info("heard: %r", text)  # kept locally so recognition can be tuned from real examples
        self.bus.publish("transcript", text=text)
        has_prefix, rest = strip_wake_prefix(text)
        if require_prefix and not has_prefix:
            log.info("candidate rejected: %r", text)
            return None
        text = rest if has_prefix else text
        if is_noise_transcript(text):
            return None
        return text

    async def _on_wake(self, hit: str) -> None:
        preroll = list(self._preroll) if hit == "candidate" else None
        if hit == "wake":
            self.chime("wake")
        self._set_state(State.LISTENING)
        text = await self._listen(self.cfg.vad.start_timeout_seconds, preroll, require_prefix=hit == "candidate")
        if text is None:
            self._idle()
            return
        cmd = parse_local_command(text)
        if cmd:
            await self._local(cmd)
            return
        topic = parse_recall(text) if self.recall_lookup else None
        if topic:
            await self._recall(topic)
            return
        await self.converse(Conversation(), text)

    async def _local(self, cmd: str) -> None:
        reply = await self.on_local_command(cmd) if self.on_local_command else None
        if cmd == "mute":
            await self._say(reply or "Going quiet. Unmute me from the tray.")
            self.set_muted(True)
            self._idle()
            return
        if reply:
            await self._say(reply)
        self._idle()

    async def _say(self, text: str) -> None:
        async def one():
            yield text
        self._set_state(State.SPEAKING)
        await self.speaker.speak(one())
        self._discard_backlog()

    def _discard_backlog(self) -> None:
        """Drop microphone frames queued while nobody was reading them (Jarvis's own speech)."""
        if self._q is None:
            return
        while not self._q.empty():
            self._q.get_nowait()

    @staticmethod
    def _is_echo(heard: str, said: str) -> bool:
        norm = lambda t: " ".join(re.findall(r"[a-z']+", t.lower()))  # noqa: E731
        return difflib.SequenceMatcher(None, norm(heard), norm(said)).ratio() >= 0.75

    @staticmethod
    def _pick(answer: str | None, options: list):
        if not answer:
            return None
        a = answer.lower()
        if re.search(r"(first|former)", a):
            return options[0]
        if re.search(r"(second|latter|other|last)", a):
            return options[1]
        words = set(re.findall(r"\w{3,}", a))
        scored = [(len(words & set(re.findall(r"\w{3,}", o.title.lower()))), i) for i, o in enumerate(options)]
        best, i = max(scored)
        return options[i] if best else None

    async def _recall(self, topic: str) -> None:
        matches = await self.recall_lookup(topic)
        if not matches:
            await self._say("I don't remember a conversation about that.")
            self._idle()
            return
        m = matches[0]
        if topic != "__last__" and len(matches) > 1 and matches[1].score >= 0.8 * matches[0].score:
            await self._say(f"Did you mean {matches[0].title}, or {matches[1].title}?")
            self._set_state(State.LISTENING)
            m = self._pick(await self._listen(self.cfg.vad.start_timeout_seconds + 3), matches[:2])
            if m is None:
                await self._say("Never mind, then.")
                self._idle()
                return
        conv = Conversation(session_id=m.session_id, seed_summary=m.summary)
        await self._say(f"Picking up our conversation about {m.title}. Go ahead.")
        self._set_state(State.FOLLOWUP)
        nxt = await self._listen(self.cfg.followup_seconds)
        if nxt is None:
            self._idle()
            return
        await self.converse(conv, nxt)

    async def converse(self, conv: Conversation, text: str) -> None:
        """Run turns (with follow-ups) until the user goes quiet, then end the conversation."""
        try:
            while True:
                interrupted = await self._turn(conv, text)
                if interrupted:
                    self.chime("wake")
                    self._set_state(State.LISTENING)
                    nxt = await self._listen(self.cfg.vad.start_timeout_seconds)
                else:
                    self._set_state(State.FOLLOWUP)
                    nxt = await self._listen(self.cfg.followup_seconds)
                if nxt is None:
                    break
                text = nxt
        finally:
            self._idle()
            self._finish(conv)

    async def _end_in_background(self, conv: Conversation) -> None:
        try:
            await asyncio.wait_for(self.on_conversation_end(conv), self.end_timeout)
        except Exception:
            log.exception("conversation end handler failed")

    async def _turn(self, conv: Conversation, text: str, voice: bool = True) -> bool:
        """One request/reply. Returns True if the user interrupted with the wake word.
        voice=False (typed chat): the reply is only shown as text, never spoken."""
        self._set_state(State.THINKING)
        self.wake.speaking = voice
        reply: list[str] = []

        async def sentences():
            fences, splitter, first = CodeFenceFilter(), SentenceSplitter(), True
            async def emit(raw_list):
                nonlocal first
                for raw in raw_list:
                    s = sanitize_for_speech(raw)
                    if s:
                        if first:
                            first = False
                            if voice:
                                self._set_state(State.SPEAKING)
                            self.bus.publish("first_audio")
                            if hasattr(self.responder, "on_first_audio"):
                                self.responder.on_first_audio()
                        yield s
            async for delta in self.responder.respond(text, conv):
                reply.append(delta)
                self.bus.publish("reply_delta", text=delta)
                async for s in emit(splitter.feed(fences.feed(delta))):
                    yield s
            async for s in emit(splitter.feed(fences.flush()) + splitter.flush()):
                yield s

        async def silent(gen) -> bool:
            async for _ in gen:
                pass
            return True

        speak = asyncio.create_task(self.speaker.speak(sentences()) if voice else silent(sentences()))
        interrupted = False
        try:
            while not speak.done():
                if self._paused.is_set():  # a confirmation owns the microphone right now
                    await asyncio.wait({speak}, timeout=0.05)
                    continue
                get = asyncio.create_task(self._q.get())
                done, _ = await asyncio.wait({speak, get}, return_when=asyncio.FIRST_COMPLETED)
                if get not in done:
                    get.cancel()
                    continue
                frame = get.result()
                self._preroll.append(frame)
                if not self.muted and self.wake.process(frame) == "wake":
                    log.info("interrupted by wake word")
                    interrupted = True
                    self.speaker.stop()
                    speak.cancel()
                    break
        finally:
            with contextlib.suppress(asyncio.CancelledError):
                await speak
            self.wake.speaking = False
            if hasattr(self.responder, "on_turn_end"):
                self.responder.on_turn_end()
        conv.turns.append((text, "".join(reply)))
        self.bus.publish("reply_done", text="".join(reply), interrupted=interrupted, typed=not voice)
        return interrupted
