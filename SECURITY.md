# What Jarvis may and may not do

Jarvis lets an AI use your PC (files, a shell, your screen, mouse and keyboard). Every tool call passes one policy
(`src/jarvis/tools/policy.py`, `src/jarvis/computer/guard.py`) before it runs:

- **Allowed:** reading/writing in your user folder, web search, opening apps and websites, media/volume, clipboard,
  looking at the screen and using mouse/keyboard.
- **Needs your spoken "yes"** (silence or anything unclear = no): deleting, installing, sending data
  (uploads, mail, `git push`), running scripts or programs, stopping programs, shutting down.
- **Never, whatever is asked:** system folders (`C:\Windows`, Program Files...), system tools (Registry Editor,
  Services, Disk Management...), Jarvis's own folder, secret folders (`.ssh`, browser profiles...), and the
  private folders and names you list under `[protect]` in `%APPDATA%\Jarvis\config.toml`. Protected windows are
  blacked out in screenshots and can't be clicked or typed into.

It is a strong guard, not a sandbox: don't run Jarvis on a PC where a mistake would be unacceptable.
Moving the mouse into the top-left corner stops any on-screen action immediately.

Your sign-in: with a Claude account, Jarvis uses the Claude Code login and removes any API key from its environment.
API keys you enter in setup are stored as Windows user environment variables, never in Jarvis's files or logs.

Found a security problem? Please open a GitHub issue without exploit details, and we'll arrange a private channel.
