import json
import subprocess

from jarvis.claude import auth

OK_JSON = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
           "email": "someone@example.com", "loginExpiresAt": None}


def runner(stdout, code=0):
    def run(cmd, **kw):
        assert cmd[1:] == ["auth", "status"]
        return subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr="")
    return run


def test_scrub_env_removes_keys_and_returns_names():
    env = {"ANTHROPIC_API_KEY": "sk-ant-secret", "ANTHROPIC_AUTH_TOKEN": "t", "PATH": "x",
           "CLAUDE_CODE_USE_BEDROCK": "1"}
    removed = auth.scrub_env(env)
    assert sorted(removed) == ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK"]
    assert env == {"PATH": "x"}
    assert "sk-ant-secret" not in repr(removed)


def test_sdk_env_never_contains_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    env = auth.sdk_env()
    assert "ANTHROPIC_API_KEY" not in env and "PATH" in {k.upper() for k in env}


def test_login_ok(monkeypatch):
    monkeypatch.setattr(auth.shutil, "which", lambda n: "C:/claude.exe")
    st = auth.check_claude_login(run=runner(json.dumps(OK_JSON)))
    assert st.ok and st.auth_method == "claude.ai" and st.cli_path == "C:/claude.exe"
    assert "someone@example.com" not in st.message


def test_login_missing_cli(monkeypatch):
    monkeypatch.setattr(auth, "cli_path", lambda: None)
    st = auth.check_claude_login(run=runner("{}"))
    assert not st.ok and "install" in st.message.lower()


def test_login_not_logged_in(monkeypatch):
    monkeypatch.setattr(auth.shutil, "which", lambda n: "claude")
    st = auth.check_claude_login(run=runner(json.dumps({"loggedIn": False, "authMethod": "none"}), code=1))
    assert not st.ok and "claude auth login" in st.message


def test_login_rejects_api_key_method(monkeypatch):
    monkeypatch.setattr(auth.shutil, "which", lambda n: "claude")
    st = auth.check_claude_login(run=runner(json.dumps({**OK_JSON, "authMethod": "api_key"})))
    assert not st.ok and "api_key" in st.message


def test_login_unparseable_json_is_not_ok(monkeypatch):
    monkeypatch.setattr(auth.shutil, "which", lambda n: "claude")
    st = auth.check_claude_login(run=runner("not json"))
    assert not st.ok
