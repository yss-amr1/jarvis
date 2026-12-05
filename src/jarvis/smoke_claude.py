"""One tiny real request per tier: python -m jarvis.smoke_claude [tier ...]
Prints model, effort, start-up, first-text and total latency. Uses a few tokens of your plan."""
from __future__ import annotations

import asyncio
import sys
import time

from jarvis.assistant import Conversation
from jarvis.claude.auth import check_claude_login, scrub_env
from jarvis.claude.prompts import build_system_prompt
from jarvis.claude.runner import ClaudeResponder, ClaudeRunner, ClientPool, make_options
from jarvis.config import load_config


async def main(tiers: list[str]) -> int:
    import os
    scrub_env(os.environ)
    st = check_claude_login()
    print(st.message)
    if not st.ok:
        return 1
    cfg = load_config()
    cfg.paths.workspace.mkdir(parents=True, exist_ok=True)
    sp = build_system_prompt()
    failures = 0
    for name in tiers or list(cfg.claude.tiers):
        pool = ClientPool(lambda tier, resume=None: make_options(cfg, tier, resume=resume, system_prompt=sp))

        async def route(text, name=name):
            return name, text
        r = ClaudeResponder(cfg, ClaudeRunner(), pool, route=route)
        conv, t0 = Conversation(), time.perf_counter()
        text = "".join([d async for d in r.respond("Reply with just the word ready.", conv)])
        res = r.last_result
        await r.end(conv)
        failures += not res.ok
        first = f"{res.first_text_ms / 1000:.1f}s" if res.first_text_ms else "-"
        print(f"{name:7} {res.model:28} effort={str(res.effort):6} first={first:6} "
              f"total={time.perf_counter() - t0:.1f}s ok={res.ok} -> {text.strip()[:40]!r} {res.error or ''}")
    return 1 if failures else 0


if __name__ == "__main__":
    from jarvis.util import utf8_stdout
    utf8_stdout()
    sys.exit(asyncio.run(main(sys.argv[1:])))
