"""Permission policy for Claude's tool calls: allow / confirm (spoken yes) / block.

Pure function, no I/O except resolving 8.3 short names of existing paths. The shell checks are
pattern-based: a best-effort guard, not a sandbox.
"""
from __future__ import annotations

import fnmatch as _fnmatch
import glob as _glob
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Action = Literal["allow", "confirm", "block"]


@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str
    spoken: str = ""


ALLOW = Decision("allow", "allowed")


def _system_roots() -> list[Path]:
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    drive = os.environ.get("SystemDrive", "C:")
    pf = os.environ.get("ProgramFiles", rf"{drive}\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", rf"{drive}\Program Files (x86)")
    pdata = os.environ.get("ProgramData", rf"{drive}\ProgramData")
    return [Path(p) for p in (sysroot, pf, pf86, pdata, rf"{drive}\Boot", rf"{drive}\Recovery",
                              rf"{drive}\System Volume Information", rf"{drive}\$Recycle.Bin")]


SECRET_HOME_DIRS = [
    ".claude", ".ssh", ".aws", ".gnupg", ".azure", ".kube", ".docker",
    r"AppData\Local\Google\Chrome\User Data", r"AppData\Local\Microsoft\Edge\User Data",
    r"AppData\Local\BraveSoftware", r"AppData\Roaming\Mozilla\Firefox\Profiles",
    r"AppData\Roaming\Opera Software", r"AppData\Roaming\Microsoft\Credentials",
    r"AppData\Local\Microsoft\Credentials", r"AppData\Roaming\Microsoft\Protect",
    r"AppData\Roaming\Microsoft\Crypto", r"AppData\Local\Microsoft\Vault",
]


# ---------------------------------------------------------------- paths
def _long_path(p: str) -> str:
    if "~" not in p or not os.path.exists(p):
        return p
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetLongPathNameW(p, buf, 1024):
            return buf.value
    except Exception:
        pass
    return p


_ENV_PS = re.compile(r"\$\{env:([A-Za-z_][A-Za-z0-9_()]*)\}|\$env:([A-Za-z_][A-Za-z0-9_]*)", re.I)


def normalize_path(raw: str, cwd: Path, home: Path) -> Path | None:
    """Absolute, real (junctions resolved) path; None = unusable/UNC/device path (callers treat as blocked)."""
    s = raw.strip().strip("\"'()[],;")
    if not s:
        return None
    if s.startswith(("\\\\", "//")):
        return None
    m = re.match(r"^/([A-Za-z])(?=/|$)", s)  # Git Bash style /c/Users/...
    if m:
        s = f"{m.group(1).upper()}:" + (s[2:] or "/")
    home_s = str(home)
    s = re.sub(r"(?i)^~(?=$|[\\/])", lambda _: home_s, s)
    s = re.sub(r"(?i)\$env:userprofile\b|%userprofile%|\$\{env:userprofile\}|\$env:home\b|\$home\b",
               lambda _: home_s, s)
    s = _ENV_PS.sub(lambda m: os.environ.get(m.group(1) or m.group(2), m.group(0)), s)
    s = os.path.expandvars(s)
    p = Path(s)
    if not p.is_absolute():
        if re.match(r"^[A-Za-z]:", s):  # drive-relative like C:foo — refuse
            return None
        p = cwd / p
    # Windows ignores trailing dots/spaces in names: ".claude." is ".claude"
    parts = [c if c in (".", "..") else c.rstrip(" .") or c for c in re.split(r"[\\/]+", str(p))]
    norm = os.path.normpath("\\".join(parts))
    try:
        norm = os.path.realpath(norm)  # resolves junctions/symlinks on the existing prefix
    except (OSError, ValueError):
        pass
    return Path(_long_path(norm))


SECRET_MARKERS = [".claude", ".ssh", ".aws", ".gnupg", ".azure", ".kube", ".docker", r"chrome\user data",
                  r"edge\user data", "bravesoftware", r"firefox\profiles", "opera software", r"microsoft\credentials",
                  r"microsoft\protect", r"microsoft\crypto", r"microsoft\vault"]


def mentions_secret(text: str) -> bool:
    """True if any path-like text names a secrets folder as a path segment (relative or glob forms too)."""
    t = re.sub(r"[\\/]+", "\\\\", text.lower())
    t = "\\".join(c.rstrip(" .") if c not in (".", "..") else c for c in t.split("\\"))
    return any(re.search(r"(^|[\\\s\"'*:=(])" + re.escape(m) + r"($|[\\\s\"'*)])", t) for m in SECRET_MARKERS)


def mentions_keyword(text: str, keywords) -> str | None:
    """The protected keyword named in text (not as part of a longer alphanumeric word), else None."""
    for kw in keywords or ():
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(kw) + r"(?![A-Za-z0-9])", text or "", re.I):
            return kw
    return None


def _in_protected(p: Path, protect) -> bool:
    return bool(protect) and any(_under(p, r) for r in protect.paths)


def _ancestor_of_protected(p: Path, protect) -> bool:
    """p contains a protected folder somewhere below it (or is one)."""
    return bool(protect) and any(_under(r, p) for r in protect.paths)


_RECURSIVE = re.compile(r"(?<![\w-])-(r|recurse|depth)\b|(?<!\w)/s\b|\b(rg|tree|robocopy|xcopy|findstr\s+.*?/s)\b"
                        r"|\bgrep\s+-\w*r", re.I)


def _under(p: Path, root: Path) -> bool:
    a, b = str(p).lower().rstrip("\\"), str(root).lower().rstrip("\\")
    return a == b or a.startswith(b + "\\")


def _is_secret(p: Path, home: Path) -> bool:
    return any(_under(p, home / d) for d in SECRET_HOME_DIRS)


def _is_system(p: Path) -> bool:
    return any(_under(p, r) for r in _system_roots())


# ---------------------------------------------------------------- shell patterns
def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts), re.I)


BLOCK_RX = _rx(
    r"\bformat(\.com)?\s+[a-z]:", r"\bdiskpart\b", r"\bbcdedit\b", r"\bbootrec\b", r"\bbcdboot\b", r"\bsfc\b",
    r"\bdism\b", r"\bcipher\s+/w", r"\bvssadmin\s+delete", r"\bwmic\b.*shadowcopy.*delete", r"\btakeown\b",
    r"\bFormat-Volume\b", r"\bClear-Disk\b", r"\bInitialize-Disk\b", r"\bRemove-Partition\b",
    r"\bDisable-ComputerRestore\b", r"\bmkfs\b",
    r"\breg(\.exe)?\s+(add|delete|import|load|unload|restore|copy)\s+(HKLM|HKEY_LOCAL_MACHINE|HKCR|HKEY_CLASSES_ROOT|HKU\b|HKEY_USERS)",
    r"\b(Set|New|Remove|Rename)-Item(Property)?\b.*\b(HKLM|HKCR|HKU):",
    r"\bRemove-Item\b.*\b(HKLM|HKCR|HKU):",
    r"\bSet-ExecutionPolicy\b.*\bLocalMachine\b",
)
MUTATING_RX = _rx(
    r"\b(Set-Content|Add-Content|Out-File|New-Item|Copy-Item|Move-Item|Rename-Item|Remove-Item|Clear-Content)\b",
    r"(^|[\s;|&])(cp|copy|xcopy|robocopy|mv|move|ren|rename|ri|del|erase|rd|rmdir|rm|icacls|attrib|mklink|tee|sed)\b",
    r"(?<![>\d])>(?!>)",
)
CONFIRM_RULES: list[tuple[re.Pattern, str]] = [
    (_rx(r"\b(Remove-Item|Clear-Content|Clear-RecycleBin)\b", r"\[(System\.)?IO\.(File|Directory)\]::Delete",
         r"(^|[\s;|&])(ri|del|erase|rd|rmdir|rm)\b"), "delete"),
    (_rx(r"\b(winget|choco|scoop)\s+(install|uninstall|upgrade|remove)\b", r"\bpip3?\s+(install|uninstall)\b",
         r"\bnpm\s+(i|install|uninstall|remove)\b.*(-g|--global)\b", r"\bmsiexec\b", r"\b(Install|Uninstall)-\w+",
         r"\b(Add|Remove)-AppxPackage\b", r"\.exe\b.*\s/S\b", r"\bpipx\s+(install|uninstall)\b",
         r"\buv\s+(pip\s+)?(install|add|remove|uninstall)\b", r"\bconda\s+(install|remove)\b",
         r"\b(gem|cargo|go)\s+install\b", r"\bnpm\s+(i|install|uninstall|remove)\b"), "install or remove software"),
    (_rx(r"\bSend-MailMessage\b", r"\bgh\s+(pr|issue|release|gist)\s+create\b", r"\b(scp|sftp|ftp)\b",
         r"\b(curl|wget|Invoke-WebRequest|iwr|Invoke-RestMethod|irm)\b.*"
         r"(-Method\s+(Post|Put|Delete|Patch)|-X\s*(POST|PUT|DELETE|PATCH)|--data|\s-d\s|-Body\b|-InFile\b|\s-F\s|--form"
         r"|\s-T\s|--upload-file)"),
     "send data over the internet"),
    (_rx(r"\bgit\s+push\b"), "push to a remote repository"),
    (_rx(r"\bgit\s+(reset\s+--hard|clean\s+-\w*f|checkout\s+--\s|restore\b)"), "discard git changes"),
    (_rx(r"\bStop-Process\b", r"\bspps\b", r"\btaskkill\b", r"(^|[\s;|&])kill\b"), "stop a running program"),
    (_rx(r"(^|[\s;|(])[&.]\s+[\"']?[^\s\"']+\.(ps1|bat|cmd|vbs|js|exe|msi|py)\b",
         r"^\s*[\"']?[^\s\"']+\.(ps1|bat|cmd|vbs|js|exe|msi|py)\b",
         r"\b(powershell|pwsh)(\.exe)?\b.*\s-(File|f|EncodedCommand|enc|ec|e|Command|c)\b",
         r"\bcmd(\.exe)?\s+/[ck]\b", r"\b(Invoke-Expression|iex)\b", r"\bStart-Process\b",
         r"\b(python3?|py|node|wscript|cscript|mshta|rundll32|regsvr32|bash|sh)(\.exe)?\s+(?!--?(version|help|V|h)\b)\S"),
     "run a script or program"),
    (_rx(r"\bshutdown\b", r"\b(Restart|Stop)-Computer\b", r"\blogoff\b"), "shut down or restart the computer"),
    (_rx(r"\bschtasks\s+/(create|delete|change)", r"\b(Register|Unregister|Set)-ScheduledTask\b"),
     "change a scheduled task"),
    (_rx(r"\b(Set|Stop|New|Remove)-Service\b", r"\bsc(\.exe)?\s+(config|delete|stop|create)\b"),
     "change a Windows service"),
    (_rx(r"\bStart-Process\b.*-Verb\s+RunAs", r"\brunas\b"), "run something as administrator"),
    (_rx(r"\breg(\.exe)?\s+(add|delete|import)\s+(HKCU|HKEY_CURRENT_USER)",
         r"\b(Set|New|Remove)-Item(Property)?\b.*\bHKCU:"), "change your registry settings"),
    (_rx(r"\bSet-ExecutionPolicy\b"), "change PowerShell's execution policy"),
]
_SEGMENT_SPLIT = re.compile(r"\s*(?:;|&&|\|\||\||\r?\n)\s*")
_TOKEN = re.compile(r'"[^"]*"|\'[^\']*\'|\S+')


def _path_tokens(segment: str) -> list[str]:
    out = []
    for tok in _TOKEN.findall(segment):
        t = tok.strip("\"'()[],;")
        m = re.match(r"^-{1,2}[A-Za-z]+[:=](.+)$", t)  # -Path:C:\x  --path=C:\x
        if m:
            t = m.group(1).strip("\"'")
        if "://" in t or re.match(r"^(HK\w+):?\\", t, re.I):
            continue
        if re.match(r"^/[A-Za-z?]{1,3}$", t) or t.startswith("-"):
            continue  # switches like /all /f -Recurse
        if re.match(r"^[A-Za-z]:[\\/]", t) or t.startswith(("~", "$env:", "${env:", "%", "$HOME", "\\\\", "/")) \
                or "\\" in t or "/" in t or t.startswith("."):
            out.append(t)
    return out


_CD = re.compile(r"^\s*(cd|chdir|Set-Location|sl|pushd)\s+(?:-Path\s+|-LiteralPath\s+)?(\S+.*?)\s*$", re.I)


def _protected(p: Path, home: Path, project: Path | None) -> bool:
    return _is_secret(p, home) or _is_system(p) or bool(project and _under(p, project))


def _classify_shell(command: str, home: Path, cwd: Path, project: Path | None) -> Decision:
    segments = [s for s in _SEGMENT_SPLIT.split(command or "") if s.strip()]
    for seg in segments:
        if BLOCK_RX.search(seg):
            return Decision("block", f"blocked system-level command: {seg[:60]}")
    cur = cwd
    for seg in segments:
        m = _CD.match(seg)
        if m:
            target = normalize_path(m.group(2), cur, home)
            if target is None or _protected(target, home, project):
                return Decision("block", f"won't change into a protected folder: {m.group(2)}")
            cur = target
            continue
        mutating = bool(MUTATING_RX.search(seg))
        for tok in _path_tokens(seg):
            if mentions_secret(tok):
                return Decision("block", f"protected secrets location: {tok}")
            p = normalize_path(tok, cur, home)
            if p is None:
                if mutating:
                    return Decision("block", f"network/device path in a modifying command: {tok}")
                continue
            if _is_secret(p, home):
                return Decision("block", f"protected secrets location: {tok}")
            if mutating and (_is_system(p) or (project and _under(p, project))):
                return Decision("block", f"modifies a protected location: {tok}")
    for seg in segments:
        if _CD.match(seg):
            continue
        for rx, what in CONFIRM_RULES:
            if rx.search(seg):
                if what == "delete":
                    names = [Path(t.strip("\"'()")).name for t in _path_tokens(seg)]
                    target = names[-1] if names else ""
                    spoken = f"Shall I delete {target}?" if target else "This command deletes files. Shall I go ahead?"
                    return Decision("confirm", "delete", spoken)
                return Decision("confirm", what, f"This will {what}. Shall I go ahead?")
        m = re.search(r"(?<![>\d])>(?!>)\s*(\S+)", seg)
        if m and not re.match(r"(?i)\$null|nul$|&", m.group(1)):
            p = normalize_path(m.group(1), cur, home)
            if p is not None and p.exists():
                return Decision("confirm", "overwrite", f"Shall I overwrite {p.name}?")
    return ALLOW


# ---------------------------------------------------------------- entry point
READ_TOOLS = {"Read": "file_path", "Glob": "path", "Grep": "path"}
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
FREE_TOOLS = {"WebSearch", "WebFetch", "TodoWrite"}


PROTECTED = Decision("block", "protected (enterprise/tax/system) material")


def _touches_protected(tool: str, args: dict, home: Path, cwd: Path, protect) -> bool:
    texts = [v for v in args.values() if isinstance(v, str)]
    if any(mentions_keyword(t, protect.keywords) for t in texts):
        return True
    if tool in ("Bash", "PowerShell"):
        cur = cwd
        for seg in _SEGMENT_SPLIT.split(str(args.get("command", ""))):
            m = _CD.match(seg)
            if m:
                cur = normalize_path(m.group(2), cur, home) or cur
                continue
            targets = []
            for tok in _path_tokens(seg):
                p = normalize_path(tok, cur, home)
                if p is None:
                    continue
                if any(c in tok for c in "*?"):
                    matches = [Path(x) for x in _glob.glob(str(p))]
                    if any(_in_protected(x, protect) for x in matches):
                        return True
                    parts = re.split(r"[\\/]", str(p))
                    first = next(i for i, c in enumerate(parts) if any(ch in c for ch in "*?"))
                    dir_pattern = "\\".join(parts[:first + 1]).lower()
                    if any(_fnmatch.fnmatch(str(r).lower(), dir_pattern) for r in protect.paths):
                        return True  # the wildcard itself can name a protected folder (T?A, Plas*, *)
                    p = Path(re.split(r"[*?]", str(p))[0]).parent  # the folder the wildcard searches
                if _in_protected(p, protect):
                    return True
                targets.append(p)
            if _RECURSIVE.search(seg) and any(_ancestor_of_protected(t, protect) for t in (targets or [cur])):
                return True
        return False
    for key in ("file_path", "path", "notebook_path"):
        if isinstance(args.get(key), str):
            p = normalize_path(args[key], cwd, home)
            if p is not None and _in_protected(p, protect):
                return True
            if p is not None and tool in ("Grep", "Glob") and _ancestor_of_protected(p, protect):
                return True  # searches are recursive: they'd read inside the protected folders
    pattern = args.get("pattern") if tool == "Glob" else None
    if isinstance(pattern, str) and re.match(r"^([A-Za-z]:|~|/)", pattern):
        p = normalize_path(pattern.split("*")[0], cwd, home)
        if p is not None and (_in_protected(p, protect) or any(_under(r, p) and "*" in pattern for r in protect.paths)):
            return True
    return False


def classify_tool_call(tool: str, args: dict, *, home: Path, cwd: Path, project: Path | None = None,
                       protect=None) -> Decision:
    if tool.startswith("mcp__jarvis__") or tool in FREE_TOOLS:
        return ALLOW
    if protect and (tool in ("Bash", "PowerShell") or tool in READ_TOOLS or tool in WRITE_TOOLS) \
            and _touches_protected(tool, args, home, cwd, protect):
        return PROTECTED
    if tool in ("Bash", "PowerShell"):
        return _classify_shell(str(args.get("command", "")), home, cwd, project)
    if tool in READ_TOOLS:
        for key in ("glob", "pattern" if tool == "Glob" else "glob", "path", "file_path"):
            if isinstance(args.get(key), str) and mentions_secret(args[key]):
                return Decision("block", f"protected secrets location: {args[key]}")
        raw = args.get(READ_TOOLS[tool])
        if not raw and tool == "Glob":
            pattern = str(args.get("pattern", ""))
            raw = pattern.split("*")[0] if re.match(r"^([A-Za-z]:|~|\\\\|/)", pattern) else None
        if not raw:
            return ALLOW
        p = normalize_path(str(raw), cwd, home)
        if p is None or _is_secret(p, home) or _is_system(p):
            return Decision("block", f"protected location: {raw}")
        return ALLOW
    if tool in WRITE_TOOLS:
        raw = str(args.get(WRITE_TOOLS[tool], ""))
        p = normalize_path(raw, cwd, home)
        if p is None or not _under(p, home) or _is_secret(p, home) or _is_system(p) \
                or (project and _under(p, project)):
            return Decision("block", f"writing there is not allowed: {raw}")
        return ALLOW
    return Decision("confirm", f"unknown tool {tool}", f"Shall I use the {tool} tool?")
