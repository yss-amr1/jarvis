# Jarvis

A voice **and** text assistant for Windows that can actually use your PC. Say **"Hey Jarvis"** or type in its
window, ask anything, and it answers using Claude. It can open apps, click and type on your screen while you watch,
manage files, search the web and remember past conversations, with hard safety limits you control.

Free and open source (MIT). Windows 10/11 only.

## Install (no coding needed)

1. **Download:** on this page click the green **Code** button, then **Download ZIP**. Unzip it somewhere permanent,
   e.g. `Documents\Jarvis` (not your Downloads folder, and not inside OneDrive if you can avoid it).
2. **Double-click `Install-Jarvis.bat`.** If Windows shows "Windows protected your PC", click **More info, then
   Run anyway**. The installer:
   - installs Python 3.11 if you don't have it, and everything Jarvis needs (about 5-15 minutes, ~2 GB);
   - downloads the voice models;
   - asks how to sign in, your city (for the weather), and whether to start Jarvis with Windows;
   - puts a **Jarvis** icon on your Desktop.
3. **Double-click the Jarvis icon.** Say "Hey Jarvis, what's the weather?" or type in the **Chat** box.

To update later: download the new ZIP, unzip it over the old folder, and run `Install-Jarvis.bat` again.

### Sign-in options

| Option | What you need | Cost |
|---|---|---|
| **Claude account** (recommended) | a Claude Pro or Max subscription | included in your subscription |
| **Anthropic API key** | a key from [console.anthropic.com](https://console.anthropic.com) | pay per use |

With a Claude account, a browser window opens once during setup to sign you in. Jarvis then never uses an API key,
even if one is set on your PC, so it can't bill you unexpectedly. An API key you enter is stored as a Windows user
environment variable (`JARVIS_ANTHROPIC_API_KEY`), never in Jarvis's files.

Coming next: sign in with a **ChatGPT account** or an **OpenAI API key**, and a one-file `JarvisSetup.exe`.

### Optional: better speech recognition

Paste a free [Groq](https://console.groq.com/keys) key during setup and your voice is transcribed by Groq's large
Whisper model (much better with accents, ~0.5 s). Without it, recognition runs fully on your PC.

## Using it

- **Talk:** "Hey Jarvis..." (a chime confirms). After it answers you have 15 s to reply without the wake word.
  Say "Hey Jarvis" while it talks to interrupt.
- **Type:** in the window's **Chat** panel. Enter sends, Shift+Enter adds a line, **New chat** starts over.
  Typed messages are answered in text only.
- **On your screen:** ask "open the calculator and compute 12 times 7" and watch it work. To stop it at once, push
  the mouse into the **top-left corner** of the screen or say "Hey Jarvis".
- **Model choice:** a quick router picks Haiku, Sonnet or Opus per request. Say "use opus" / "think hard" to
  force the best model, "quick answer" for the fastest.
- **Memory:** "remember that I prefer metric units", "let's continue where we left off".
- **Local commands:** "show dashboard", "hide dashboard", "go to sleep" (mute; unmute from the tray icon).

## Safety

Jarvis can delete, install, send or run things only after you say **"yes" out loud**. Some places are off-limits
whatever is asked: Windows system folders and tools, its own folder, secret folders, and **any private folders and
names you list**. Add them in `%APPDATA%\Jarvis\config.toml`:

```toml
[protect]
paths = ["~/Documents/Taxes", "~/Documents/Company"]
keywords = ["Payroll", "Confidential"]
```

Protected windows are blacked out before any screenshot reaches the AI, and Jarvis can't click or type into them.
Details and limits: [SECURITY.md](SECURITY.md).

## What leaves your PC

Your requests go to Anthropic (Claude). Optional: voice clips to Groq if you added a Groq key; your city to
Open-Meteo for the weather. Wake-word detection, the voice and (without Groq) speech recognition run locally.

## Settings

Your own settings live in `%APPDATA%\Jarvis\config.toml` and override the defaults in `config.toml` (the app's
file; don't edit it, updates replace it). Useful keys:

| Setting | What it does |
|---|---|
| `[auth] mode` | `"claude-account"` or `"anthropic-key"` |
| `[protect] paths`, `keywords` | your private folders/names (see Safety) |
| `[weather] label`, `lat`, `lon` | weather location (setup fills it in) |
| `[audio] input_device`, `output_device` | part of a device name, `""` = Windows default |
| `[wake] threshold`, `speaking_threshold` | wake word sensitivity |
| `[vad] end_silence_seconds` | how long a pause ends your sentence |
| `[stt] prompt` | names/words it keeps mishearing |
| `[hud] fullscreen_on_wake` | the full-screen display when you say "Hey Jarvis" |
| `time_offset_minutes` | correct a wrong PC clock |

## Troubleshooting

| Problem | Fix |
|---|---|
| Doesn't hear you | Settings, Privacy & security, Microphone: allow access for desktop apps (and the Python entry), restart Jarvis |
| Doesn't react to "Hey Jarvis" | lower `[wake] threshold` a little; check the microphone in Windows sound settings |
| "Claude Code is not logged in" | run `Install-Jarvis.bat` again and choose option 1 |
| Wakes itself while talking | raise `[wake] speaking_threshold` (laptop speakers), or use headphones |
| "Jarvis is already running" | it's in the tray (near the clock); the Desktop icon brings its window up |
| Anything else | look at `logs\jarvis.log` in the Jarvis folder, and open an issue with the relevant lines |

## For developers

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1      # same as the .bat (flags: -NoQuestions -WithNightly)
.venv\Scripts\python.exe -m jarvis                        # run (tray + window)
.venv\Scripts\python.exe -m jarvis --no-ui --echo         # console; repeats what you say (no AI)
.venv\Scripts\python.exe -m pytest                        # tests
```

Layout: `src/jarvis/assistant.py` (wake, listen, turn loop) · `claude/` (Agent SDK runner, tiers, prompts, auth) ·
`tools/` (policy every tool call passes) · `computer/` (screen, mouse, keyboard, redaction) · `ui/` (dashboard,
HUD, tray) · `memory/` + `nightly/` (Obsidian notes, optional local indexer with Ollama, run setup with
`-WithNightly`).

Contributions welcome: open an issue first for larger changes.

## License

MIT, see [LICENSE](LICENSE). Third-party parts have their own licenses, see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Note: the "Hey Jarvis" wake-word model is
**non-commercial** (CC BY-NC-SA 4.0). Unofficial fan project, not affiliated with Marvel or Disney.
