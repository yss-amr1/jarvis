"""PreToolUse hook: the single policy point for every Claude tool call (block / spoken confirm / allow)."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Awaitable, Callable

from jarvis.tools.policy import classify_tool_call

log = logging.getLogger(__name__)
Confirmer = Callable[[str], Awaitable[bool]]


def _out(decision: str, reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                   "permissionDecisionReason": reason}}


def make_pre_tool_use_hook(get_confirmer: Callable[[], Confirmer | None], *, home: Path, cwd: Path,
                           project: Path | None = None, publish: Callable | None = None, protect=None):
    async def hook(input_data: dict, tool_use_id: str | None, context) -> dict:
        tool = input_data.get("tool_name", "")
        args = input_data.get("tool_input") or {}
        d = classify_tool_call(tool, args, home=home, cwd=cwd, project=project, protect=protect)
        log.info("tool %s -> %s (%s)", tool, d.action, d.reason)
        if publish:
            publish("tool", tool=tool, action=d.action, reason=d.reason)
        if d.action == "allow":
            return _out("allow", d.reason)
        if d.action == "block":
            return _out("deny", f"Blocked by Jarvis's safety policy ({d.reason}). Do not retry or work around it; "
                                "tell the user briefly.")
        confirm = get_confirmer()
        ok = bool(confirm) and bool(await confirm(d.spoken))
        if ok:
            return _out("allow", "the user confirmed out loud")
        return _out("deny", "The user declined or didn't answer. Don't retry; acknowledge briefly.")
    return hook


async def deny_unexpected(tool_name: str, input_data: dict, context):
    """can_use_tool fallback: anything that reaches a permission prompt is refused."""
    from claude_agent_sdk import PermissionResultDeny
    return PermissionResultDeny(message=f"{tool_name} is not permitted here.")
