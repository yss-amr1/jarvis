"""python -m jarvis [--echo] [--no-ui] [--config PATH] [--simulate a.wav b.wav --out-dir DIR]"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from functools import partial
from pathlib import Path

from jarvis.config import load_config

log = logging.getLogger("jarvis")


def setup_logging(cfg, verbose: bool) -> None:
    cfg.paths.logs.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.FileHandler(cfg.paths.logs / "jarvis.log", encoding="utf-8")
    fh.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.addHandler(fh)
    if sys.stderr:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        sh.setLevel(logging.INFO if verbose else logging.WARNING)
        root.addHandler(sh)


async def print_events(bus) -> None:
    q = bus.subscribe()
    while True:
        e = await q.get()
        k = e["kind"]
        if k == "state":
            print(f"[{e['state']}]", flush=True)
        elif k == "transcript":
            print(f"  you: {e['text']}", flush=True)
        elif k == "reply_done":
            print(f"  jarvis: {e['text']}", flush=True)
        elif k == "error":
            print(f"  ! {e.get('message')}", flush=True)


CONFIRMER: dict = {}  # filled with Assistant.confirm once the assistant exists


def build_tool_options(cfg, bus, extra_tools=None) -> dict:
    from claude_agent_sdk import HookMatcher
    from jarvis.config import PROJECT_ROOT
    from jarvis.tools.hook import deny_unexpected, make_pre_tool_use_hook
    from jarvis.tools.system_tools import create_jarvis_server
    home = Path.home()
    extra_tools = list(extra_tools or [])
    try:
        from jarvis.computer.screen_io import Win32ScreenIO
        from jarvis.computer.tools import ComputerTools
        computer = ComputerTools(Win32ScreenIO(), cfg.protect, home, publish=bus.publish,
                                 confirm_getter=lambda: CONFIRMER.get("fn"))
        extra_tools += computer.mcp_tools()
    except Exception as e:  # no desktop session, missing pyautogui, ...
        log.warning("on-screen computer use unavailable: %s", e)
    server, names = create_jarvis_server(cfg, extra_tools)
    hook = make_pre_tool_use_hook(lambda: CONFIRMER.get("fn"), home=home, cwd=cfg.paths.workspace,
                                  project=PROJECT_ROOT, publish=bus.publish, protect=cfg.protect)
    return dict(tools=list(cfg.claude.tools), allowed_tools=[*cfg.claude.tools, *names],
                mcp_servers={"jarvis": server}, add_dirs=[str(home)], can_use_tool=deny_unexpected,
                hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[hook], timeout=120)]})


def build_responder(cfg, args, bus):
    """Returns (responder, pool or None)."""
    if args.echo:
        from jarvis.assistant import EchoResponder
        return EchoResponder(), None
    from jarvis.claude.prompts import build_system_prompt
    from jarvis.claude.runner import ClaudeResponder, ClaudeRunner, ClientPool, make_options
    cfg.paths.workspace.mkdir(parents=True, exist_ok=True)
    from jarvis.claude.router import Router, make_router_ask
    from jarvis.claude.runner import make_ask
    from jarvis.memory.conversations import ConversationIndex
    from jarvis.memory.summarize import SUMMARY_SYSTEM_PROMPT
    from jarvis.memory.tools import make_memory_tools
    from jarvis.memory.vault import Vault
    vault = Vault(cfg.paths.vault)
    vault.ensure()
    index = ConversationIndex(cfg.paths.data / "conversations.db")
    from jarvis.memory.rag import make_rag_search
    rag = make_rag_search(cfg.paths.data / "rag", cfg.nightly.embed_model)
    tool_opts = build_tool_options(cfg, bus, make_memory_tools(vault, index, rag=rag))
    pool = ClientPool(lambda tier, resume=None: make_options(cfg, tier, resume=resume,
                                                             system_prompt=build_system_prompt(vault.about_me()),
                                                             **tool_opts),
                      warm=[cfg.tier("default"), cfg.tier("simple")])
    ask, router_pool = make_router_ask(cfg, ClaudeRunner, ClientPool, make_options)
    from jarvis.claude.usage import UsageTracker
    from jarvis.reqlog import make_turn_logger
    router = Router(cfg, ask)
    usage = UsageTracker(cfg.paths.data / "usage.json")
    runner = ClaudeRunner()

    def on_rate_limit(info):
        usage.update_from_event(info)
        bus.publish("usage", windows={k: vars(w) for k, w in usage.snapshot().items()})
    runner.on_rate_limit = on_rate_limit
    responder = ClaudeResponder(cfg, runner, pool, route=router.route)
    responder.router, responder.usage = router, usage
    responder.cap = lambda tier: usage.apply_cap(tier, cfg.claude.cap_at_5h_utilization)
    responder.on_turn_done = make_turn_logger(cfg.paths.logs / "requests.jsonl", router, bus.publish)
    summary_ask, summary_pool = make_ask(cfg, cfg.tier("simple"), SUMMARY_SYSTEM_PROMPT)
    responder.memory = (vault, index, summary_ask)
    return responder, _Pools(pool, router_pool, summary_pool)


class _Pools:
    def __init__(self, *pools):
        self.pools = pools

    async def warm_up(self):
        await asyncio.gather(*(p.warm_up() for p in self.pools))

    async def close(self):
        await asyncio.gather(*(p.close() for p in self.pools))


class _Dashboard:
    def __init__(self, runner, task):
        self.runner, self.task = runner, task

    async def close(self):
        self.task.cancel()
        await self.runner.cleanup()


async def start_dashboard(cfg, bus, assistant, mic, responder, on_window=None):
    import aiohttp
    from jarvis.claude.usage import UsageTracker
    from jarvis.memory.conversations import ConversationIndex
    from jarvis.memory.rag import RagStore
    from jarvis.ui.data import WeatherCache, open_meteo_url, parse_open_meteo
    from jarvis.ui.provider import DashboardProvider
    from jarvis.ui.server import start_server
    from jarvis.ui.vitals import VitalsSampler

    usage = getattr(responder, "usage", None) or UsageTracker(cfg.paths.data / "usage.json")
    index = responder.memory[1] if getattr(responder, "memory", None) else ConversationIndex(
        cfg.paths.data / "conversations.db")
    rag_cache = {"t": 0.0, "v": {"items": 0, "chunks": 0, "by_kind": {}}}

    def memory():
        import time as _t
        if _t.time() - rag_cache["t"] > 60 and (cfg.paths.data / "rag").exists():
            try:
                rag_cache["v"] = RagStore(cfg.paths.data / "rag").stats()
            except Exception:
                pass
            rag_cache["t"] = _t.time()
        return {"conversations": [vars(m) for m in index.recent(8)], "rag": rag_cache["v"]}

    async def fetch_weather():
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.get(open_meteo_url(cfg.weather.lat, cfg.weather.lon)) as r:
                r.raise_for_status()
                return parse_open_meteo(await r.json(), cfg.weather.label)

    provider = DashboardProvider(
        bus=bus, assistant=assistant, requests_path=cfg.paths.logs / "requests.jsonl",
        nightly_path=cfg.paths.data / "nightly_status.json",
        usage=lambda: {k: vars(w) for k, w in usage.snapshot().items()}, memory=memory,
        weather=WeatherCache(fetch_weather), mic_level=lambda: getattr(mic, "level", 0.0), palette=cfg.ui.palette,
        vitals=VitalsSampler(), time_offset_minutes=cfg.time_offset_minutes, on_window=on_window)
    runner = await start_server(provider, cfg.ui.port)
    print(f"Dashboard: http://127.0.0.1:{cfg.ui.port}", flush=True)
    return _Dashboard(runner, asyncio.create_task(provider.run()))


async def amain(args, desktop=None) -> int:
    from jarvis.assistant import Assistant
    from jarvis.audio.chime import play_chime
    from jarvis.audio.devices import resolve_device
    from jarvis.audio.speaker import Speaker
    from jarvis.events import EventBus
    from jarvis.stt import Transcriber

    def make_transcriber(cfg):
        local = Transcriber(cfg.stt.model, cfg.stt.compute_type, cfg.paths.models, cfg.stt.beam_size)
        if cfg.stt.cloud != "groq":
            return local
        from jarvis.stt_cloud import CloudTranscriber
        return CloudTranscriber(local, model=cfg.stt.cloud_model, prompt=cfg.stt.prompt)
    from jarvis.vad import load_vad, record_utterance
    from jarvis.wake import WakeDetector

    cfg = load_config(args.config)
    loop = asyncio.get_running_loop()
    bus = EventBus()
    out_dev = resolve_device(cfg.audio.output_device, "output")

    if args.simulate:
        from jarvis.audio.filemic import FileMic
        mic = FileMic(args.simulate, loop, gap_seconds=args.sim_gap, tail_seconds=cfg.followup_seconds + 4)
        chime = lambda kind: None  # noqa: E731
    else:
        from jarvis.audio.mic import MicStream
        from jarvis.audio.privacy import mic_privacy_block
        mic = MicStream(resolve_device(cfg.audio.input_device, "input"), loop, diagnose=mic_privacy_block)
        chime = partial(play_chime, device=out_dev)

    print("Loading models...", flush=True)
    responder, pool = build_responder(cfg, args, bus)
    if pool:
        warming = asyncio.create_task(pool.warm_up())
    vad = load_vad()
    v = cfg.vad
    recorder = lambda q, start_timeout: record_utterance(  # noqa: E731
        q, vad, start_timeout=start_timeout, end_silence=v.end_silence_seconds,
        max_seconds=v.max_utterance_seconds, speech_threshold=v.speech_threshold)
    assistant = Assistant(
        cfg, mic=mic, wake=WakeDetector.from_config(cfg.wake), recorder=recorder,
        transcriber=make_transcriber(cfg),
        speaker=Speaker(cfg.tts.voice, cfg.tts.length_scale, out_dev, cfg.tts.sentence_silence,
                        sink_dir=args.out_dir),
        responder=responder, bus=bus, chime=chime)
    if getattr(responder, "memory", None):
        from jarvis.memory.summarize import make_conversation_end
        vault, index, summary_ask = responder.memory
        assistant.on_conversation_end = make_conversation_end(vault, index, summary_ask, responder.end, bus.publish)

        async def recall_lookup(topic):
            return index.recent(1) if topic == "__last__" else index.search(topic)
        assistant.recall_lookup = recall_lookup
    elif hasattr(responder, "end"):
        assistant.on_conversation_end = responder.end
    CONFIRMER["fn"] = assistant.confirm
    if pool:
        await warming

    printer = asyncio.create_task(print_events(bus))
    dashboard = None
    if cfg.ui.enabled and (args.serve or not args.no_ui):
        try:
            dashboard = await start_dashboard(cfg, bus, assistant, mic, responder,
                                              on_window=desktop.window_action if desktop else None)
        except OSError as e:  # e.g. port already in use: keep the assistant running without the dashboard
            log.warning("dashboard unavailable: %s", e)
            print(f"Dashboard unavailable ({e.strerror or e}). Change [ui] port in config.toml.", flush=True)
    mic.start()
    async def on_local_command(cmd):
        if cmd == "show_dashboard":
            if desktop:
                desktop.show_dashboard()
            else:
                import webbrowser
                webbrowser.open(f"http://127.0.0.1:{cfg.ui.port}")
            return "Dashboard's up."
        if cmd == "hide_dashboard":
            if desktop:
                desktop.hide_dashboard()
            return "Done."
        return None
    assistant.on_local_command = on_local_command

    state_watch = None
    if desktop:
        async def watch_state():
            q = bus.subscribe()
            while True:
                e = await q.get()
                if e["kind"] == "state":
                    desktop.on_state(e["state"])
                if e["kind"] in ("state", "computer", "reply_done"):
                    desktop.on_hud_event(e)
        state_watch = asyncio.create_task(watch_state())
        if hasattr(mic, "on_status"):
            mic.on_status = lambda st: desktop.on_state("lost" if st == "lost" else (assistant.state or "idle"))
        desktop.attach(assistant)

    print("Jarvis is listening. Say 'hey jarvis'. Ctrl+C to quit.", flush=True)
    run = asyncio.create_task(assistant.run())
    try:
        if args.simulate:
            await mic.finished.wait()
            while assistant.state not in ("idle", "muted"):
                await asyncio.sleep(0.1)
            run.cancel()
        await run
    except asyncio.CancelledError:
        pass
    finally:
        mic.stop()
        printer.cancel()
        if dashboard:
            await dashboard.close()
        if state_watch:
            state_watch.cancel()
        if desktop:
            desktop.quit()
        if pool:
            await pool.close()
    return 0


def _post_json(url: str, body: dict) -> bool:
    import json
    import urllib.request
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3) as r:
        return r.status == 200


def show_running_dashboard(port: int, post=_post_json) -> bool:
    """Second launch (desktop shortcut): bring up the running Jarvis's window instead of starting a copy."""
    try:
        return bool(post(f"http://127.0.0.1:{port}/api/action", {"action": "show_dashboard"}))
    except Exception as e:
        log.warning("could not reach the running Jarvis: %s", e)
        return False


def main() -> None:
    ap = argparse.ArgumentParser(prog="jarvis")
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--echo", action="store_true", help="repeat what you said instead of asking Claude")
    ap.add_argument("--no-ui", action="store_true", help="no tray/dashboard (console only)")
    ap.add_argument("--serve", action="store_true", help="with --no-ui: still serve the dashboard at 127.0.0.1")
    ap.add_argument("--simulate", type=Path, nargs="+", help="feed WAV files instead of the microphone")
    ap.add_argument("--out-dir", type=Path, help="with --simulate: write spoken replies as WAV files here")
    ap.add_argument("--sim-gap", type=float, default=6.0, help="seconds of silence between simulated WAVs")
    ap.add_argument("--show", action="store_true", help="open the dashboard window (desktop shortcut)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    from jarvis.util import utf8_stdout
    utf8_stdout()
    from jarvis.computer.screen_io import make_dpi_aware
    make_dpi_aware()  # before any window exists: screenshots, rects and clicks all in physical pixels
    from jarvis.claude.no_console import hide_child_consoles
    hide_child_consoles()  # no empty "claude" console windows under pythonw
    from jarvis.claude.auth import check_login, scrub_env
    removed = scrub_env(os.environ)  # never bill the API, even if a key is set
    cfg = load_config(args.config)
    setup_logging(cfg, args.verbose)
    if removed:
        log.warning("removed from Jarvis's environment: %s", ", ".join(removed))
    if not args.simulate:  # simulations may run beside the real Jarvis
        from jarvis.single_instance import acquire
        if acquire() is None:
            if show_running_dashboard(cfg.ui.port):
                sys.exit(0)
            msg = "Jarvis is already running (see the tray icon); not starting a second copy."
            log.warning(msg)
            print(msg, flush=True)
            sys.exit(0)
    status = check_login(cfg.auth.mode)
    print(status.message, flush=True)
    if not status.ok and not args.echo:
        sys.exit(1)
    try:
        if cfg.ui.enabled and not args.no_ui and not args.simulate:
            from jarvis.ui.desktop import DesktopApp
            app = DesktopApp(cfg)
            app.show_on_start = args.show
            sys.exit(app.run(lambda desktop: amain(args, desktop)))
        sys.exit(asyncio.run(amain(args)))
    except KeyboardInterrupt:
        print("Bye.")


if __name__ == "__main__":
    main()
