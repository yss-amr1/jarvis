from pathlib import Path

import pytest

from jarvis.tools.policy import classify_tool_call

HOME = Path(r"C:\Users\tester")
CWD = HOME / "JarvisWorkspace"
PROJECT = HOME / "jarvis"


def decide(tool, **args):
    return classify_tool_call(tool, args, home=HOME, cwd=CWD, project=PROJECT)


@pytest.mark.parametrize("tool,args,action", [
    # reads
    ("Read", {"file_path": r"C:\Windows\System32\drivers\etc\hosts"}, "block"),
    ("Read", {"file_path": "~/.claude/.credentials.json"}, "block"),
    ("Read", {"file_path": r"C:/USERS/TESTER/.CLAUDE/x"}, "block"),
    ("Read", {"file_path": r"~\Documents\..\.ssh\id_rsa"}, "block"),
    ("Read", {"file_path": r"C:\Users\tester\AppData\Local\Google\Chrome\User Data\Default\Login Data"}, "block"),
    ("Read", {"file_path": r"~\Documents\notes.txt"}, "allow"),
    ("Read", {"file_path": "report.md"}, "allow"),
    ("Read", {"file_path": r"C:\Users\tester\jarvis\config.toml"}, "allow"),
    ("Read", {"file_path": r"\\server\share\x.txt"}, "block"),
    ("Read", {"file_path": r"\\?\C:\Windows\x"}, "block"),
    ("Glob", {"pattern": "**/*.py", "path": r"C:\Program Files"}, "block"),
    ("Glob", {"pattern": "**/*.md"}, "allow"),
    ("Grep", {"pattern": "token", "path": "~/.ssh"}, "block"),
    # writes
    ("Write", {"file_path": r"~\Downloads\a.txt"}, "allow"),
    ("Edit", {"file_path": r"C:\Users\tester\Desktop\plan.md"}, "allow"),
    ("Write", {"file_path": r"D:\x.txt"}, "block"),
    ("Write", {"file_path": r"\\server\share\x"}, "block"),
    ("Write", {"file_path": r"C:\Windows\evil.dll"}, "block"),
    ("Write", {"file_path": r"C:\Users\tester\jarvis\src\jarvis\tools\policy.py"}, "block"),
    ("Edit", {"file_path": "~/.claude/settings.json"}, "block"),
    ("NotebookEdit", {"notebook_path": r"~\nb.ipynb"}, "allow"),
    # web + own tools
    ("WebFetch", {"url": "https://example.com"}, "allow"),
    ("WebSearch", {"query": "weather"}, "allow"),
    ("mcp__jarvis__save_output", {"title": "x"}, "allow"),
    ("Foo", {}, "confirm"),
])
def test_file_and_web_tools(tool, args, action):
    assert decide(tool, **args).action == action


@pytest.mark.parametrize("cmd,action", [
    ("Get-ChildItem ~", "allow"),
    ("ipconfig /all", "allow"),
    ("Get-Process | Sort-Object CPU -Descending | Select-Object -First 5", "allow"),
    ("Invoke-WebRequest https://example.com -OutFile page.html", "allow"),
    ("dir C:\\Windows\\Temp", "allow"),
    ("echo hi >> log.txt", "allow"),
    ("Remove-Item ~\\Downloads\\a.txt", "confirm"),
    ("del C:\\Users\\tester\\Desktop\\old.log", "confirm"),
    ("rm -rf C:\\Windows", "block"),
    ("Remove-Item -Recurse C:\\Windows\\System32", "block"),
    ("echo hi; format C:", "block"),
    ("diskpart", "block"),
    ("bcdedit /set {current} safeboot minimal", "block"),
    ("reg delete HKLM\\Software\\X /f", "block"),
    ("Set-ItemProperty -Path HKLM:\\SOFTWARE\\X -Name a -Value 1", "block"),
    ("reg add HKCU\\Software\\X /v a /d 1", "confirm"),
    ("type ~/.ssh/id_rsa", "block"),
    ("Get-Content $env:USERPROFILE\\.claude\\.credentials.json", "block"),
    ("cat %USERPROFILE%\\.claude\\.credentials.json", "block"),
    ("winget install vlc", "confirm"),
    ("pip install requests", "confirm"),
    ("python -m pip install requests", "confirm"),
    ("npm i -g typescript", "confirm"),
    ("git push origin main", "confirm"),
    ("git reset --hard HEAD~3", "confirm"),
    ("curl -X POST https://api.example.com/send -d 'x=1'", "confirm"),
    ("Invoke-RestMethod -Uri https://x.io -Method Post -Body $b", "confirm"),
    ("Send-MailMessage -To a@b.c -Subject hi", "confirm"),
    ("Stop-Process -Name chrome", "confirm"),
    ("taskkill /IM notepad.exe /F", "confirm"),
    ("shutdown /s /t 0", "confirm"),
    ("Restart-Computer", "confirm"),
    ("schtasks /create /tn x /tr calc.exe /sc daily", "confirm"),
    ("Start-Process powershell -Verb RunAs", "confirm"),
    ("Set-ExecutionPolicy Unrestricted -Scope LocalMachine", "block"),
    ("takeown /f C:\\Windows\\System32\\x.dll", "block"),
    ("vssadmin delete shadows /all", "block"),
    ("Format-Volume -DriveLetter D", "block"),
    ("Set-Content C:\\Users\\tester\\jarvis\\config.toml 'x'", "block"),
])
def test_shell_commands(cmd, action):
    for tool in ("Bash", "PowerShell"):
        d = decide(tool, command=cmd)
        assert d.action == action, (tool, cmd, d)


def test_delete_confirmation_names_the_file():
    d = decide("PowerShell", command="Remove-Item ~\\Downloads\\report.txt")
    assert "delete" in d.spoken.lower() and "report.txt" in d.spoken


def test_unknown_tool_spoken_question():
    assert "Foo" in decide("Foo").spoken
