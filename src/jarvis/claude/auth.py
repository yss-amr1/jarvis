"""Sign-in for the Claude engine.

Two modes ([auth] mode in config.toml):
- "claude-account" (default): the local Claude Code subscription login; any API key in the environment is removed,
  so it can never silently bill the API.
- "anthropic-key": an Anthropic API key, read only from JARVIS_ANTHROPIC_API_KEY (a deliberate opt-in).


We ask the CLI (`claude auth status`) and read only `loggedIn` / `authMethod` / `loginExpiresAt`.
Credential files are never opened.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, MutableMapping

BLOCKED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")


@dataclass(frozen=True)
class LoginStatus:
    ok: bool
    cli_path: str | None
    auth_method: str | None
    message: str
    expires: str | None = None


def scrub_env(env: MutableMapping[str, str]) -> list[str]:
    """Remove API-key style variables in place. Returns the removed NAMES (never values)."""
    removed = [k for k in list(env) if k.upper() in BLOCKED_ENV]
    for k in removed:
        del env[k]
    return removed


MODES = ("claude-account", "anthropic-key")
KEY_VAR = "JARVIS_ANTHROPIC_API_KEY"


def sdk_env(mode: str = "claude-account") -> dict[str, str]:
    env = dict(os.environ)
    scrub_env(env)
    key = env.pop(KEY_VAR, None)
    if mode == "anthropic-key" and key:
        env["ANTHROPIC_API_KEY"] = key
    return env


def cli_path() -> str | None:
    """`claude` on PATH, else the copy bundled with the Claude Agent SDK (no separate install needed)."""
    found = shutil.which("claude")
    if found:
        return found
    try:
        import claude_agent_sdk
        from pathlib import Path
        p = Path(claude_agent_sdk.__file__).parent / "_bundled" / ("claude.exe" if os.name == "nt" else "claude")
        return str(p) if p.exists() else None
    except ImportError:
        return None


def check_login(mode: str = "claude-account", run: Callable = subprocess.run) -> LoginStatus:
    if mode == "claude-account":
        return check_claude_login(run)
    if mode == "anthropic-key":
        key = os.environ.get(KEY_VAR, "")
        if not key.startswith("sk-ant-"):
            return LoginStatus(False, cli_path(), "api-key",
                               f"No Anthropic API key found. Set the {KEY_VAR} environment variable "
                               "(run Install-Jarvis.bat again to enter it).")
        return LoginStatus(True, cli_path(), "api-key", "Using your Anthropic API key (pay-per-use).")
    return LoginStatus(False, None, None, f"Unknown sign-in mode '{mode}'. Use one of: {', '.join(MODES)}.")


def check_claude_login(run: Callable = subprocess.run) -> LoginStatus:
    cli = cli_path()
    if not cli:
        return LoginStatus(False, None, None,
                           "Claude Code is not installed (no 'claude' on PATH). Install it, then run: claude auth login")
    try:
        r = run([cli, "auth", "status"], capture_output=True, text=True, timeout=30, env=sdk_env())
        data = json.loads(r.stdout or "{}")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as e:
        return LoginStatus(False, cli, None, f"Could not read 'claude auth status' ({type(e).__name__}).")
    method = data.get("authMethod")
    if r.returncode != 0 or not data.get("loggedIn", True) or method in (None, "none"):
        return LoginStatus(False, cli, method, "Claude Code is not logged in. Run: claude auth login")
    if method != "claude.ai":
        return LoginStatus(False, cli, method,
                           f"Claude Code is using '{method}' instead of your claude.ai subscription login. "
                           "Jarvis refuses to run on API billing. Run: claude auth login")
    return LoginStatus(True, cli, method, "Logged in with your Claude subscription.", data.get("loginExpiresAt"))
