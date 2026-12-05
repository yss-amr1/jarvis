from pathlib import Path

from jarvis.tools.hook import make_pre_tool_use_hook

HOME = Path(r"C:\Users\tester")
CWD = HOME / "JarvisWorkspace"


class FakeConfirmer:
    def __init__(self, answer):
        self.answer, self.questions = answer, []

    async def __call__(self, question):
        self.questions.append(question)
        return self.answer


def hook_with(answer):
    c = FakeConfirmer(answer)
    return make_pre_tool_use_hook(lambda: c, home=HOME, cwd=CWD, project=HOME / "jarvis"), c


def call(tool, **tool_input):
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input}


def decision(out):
    return out["hookSpecificOutput"]["permissionDecision"]


async def test_hook_block_denies_without_asking():
    hook, c = hook_with(True)
    out = await hook(call("Bash", command="format C:"), "id1", None)
    assert decision(out) == "deny" and c.questions == []
    assert out["hookSpecificOutput"]["hookEventName"] == "PreToolUse"


async def test_hook_confirm_yes_allows():
    hook, c = hook_with(True)
    out = await hook(call("PowerShell", command="Remove-Item ~\\Downloads\\a.txt"), "id2", None)
    assert decision(out) == "allow" and c.questions == ["Shall I delete a.txt?"]


async def test_hook_confirm_no_denies():
    hook, c = hook_with(False)
    out = await hook(call("Bash", command="winget install vlc"), "id3", None)
    assert decision(out) == "deny" and "declined" in out["hookSpecificOutput"]["permissionDecisionReason"]


async def test_hook_without_confirmer_denies_confirm_actions():
    hook = make_pre_tool_use_hook(lambda: None, home=HOME, cwd=CWD)
    out = await hook(call("Bash", command="git push"), "id4", None)
    assert decision(out) == "deny"


async def test_hook_allow_passthrough():
    hook, c = hook_with(False)
    out = await hook(call("Read", file_path="~/notes.txt"), "id5", None)
    assert decision(out) == "allow" and c.questions == []
