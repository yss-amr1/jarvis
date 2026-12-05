# Jarvis setup for Windows 10/11. Safe to re-run. Easiest: double-click Install-Jarvis.bat
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1 [-NoQuestions] [-WithNightly] [-WithObsidian]
param(
    [switch]$NoQuestions,   # keep the current sign-in / city / startup choices
    [switch]$WithNightly,   # optional: local Qwen models + nightly memory indexer (needs Ollama, ~8 GB)
    [switch]$WithObsidian,  # optional: install Obsidian to browse Jarvis's memory notes
    [switch]$NoShortcut     # don't create the Desktop shortcut (testing)
)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root
$script:Failed = @()

function Invoke-Step([string]$Name, [scriptblock]$Body) {
    Write-Host ""
    Write-Host "-> $Name" -ForegroundColor Cyan
    try {
        & $Body
        if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "exit code $LASTEXITCODE" }
        Write-Host "   [OK] $Name" -ForegroundColor Green
    } catch {
        Write-Host "   [FAILED] $Name : $_" -ForegroundColor Red
        $script:Failed += $Name
    }
    $global:LASTEXITCODE = 0
}

function Ask([string]$Question, [string]$Default = "") {
    $a = Read-Host "$Question$(if ($Default) { " [$Default]" })"
    if ([string]::IsNullOrWhiteSpace($a)) { $Default } else { $a.Trim() }
}

function Read-Secret([string]$Prompt) {
    $s = Read-Host $Prompt -AsSecureString
    $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
}

Write-Host "==============================================" -ForegroundColor Cyan
Write-Host "  Jarvis setup  (takes 5-15 minutes)" -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor Cyan

# Never let a stray API key leak into this setup or into Jarvis.
Remove-Item Env:ANTHROPIC_API_KEY -ErrorAction SilentlyContinue
Remove-Item Env:ANTHROPIC_AUTH_TOKEN -ErrorAction SilentlyContinue

# --- Python 3.11 ---------------------------------------------------------------
$BasePy = $null
Invoke-Step "Python 3.11" {
    $candidates = @("$env:LOCALAPPDATA\Programs\Python\Python311\python.exe", "$env:ProgramFiles\Python311\python.exe")
    $script:BasePy = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $script:BasePy -and (Get-Command py -ErrorAction SilentlyContinue)) {
        $p = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $p) { $script:BasePy = $p.Trim() }
        $global:LASTEXITCODE = 0
    }
    if (-not $script:BasePy) {
        Write-Host "   Installing Python 3.11 (winget)..."
        winget install --id Python.Python.3.11 -e --scope user --silent --accept-package-agreements --accept-source-agreements
        $script:BasePy = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
        if (-not $script:BasePy) { throw "Python 3.11 install failed. Install it from python.org, then run this again." }
    }
    Write-Host "   $script:BasePy"
}
if (-not $BasePy) { Write-Host "Can't continue without Python." -ForegroundColor Red; exit 1 }

Invoke-Step "Jarvis's own Python environment (.venv)" {
    if (-not (Test-Path ".venv\Scripts\python.exe")) { & $BasePy -m venv .venv }
}
$Py = Join-Path $Root ".venv\Scripts\python.exe"

Invoke-Step "Python packages (a few minutes)" {
    & $Py -m pip install --upgrade pip --quiet
    & $Py -m pip install -r requirements.txt --quiet
    & $Py -m pip install -e . --quiet
}

Invoke-Step "Voice models (wake word, speech recognition, voice)" {
    & $Py -m jarvis.setup_models
}

# --- Questions -----------------------------------------------------------------
if (-not $NoQuestions) {
    Write-Host ""
    Write-Host "How should Jarvis sign in to Claude?" -ForegroundColor Yellow
    Write-Host "  1) My Claude account (Pro or Max subscription)  - recommended"
    Write-Host "  2) An Anthropic API key (pay per use)"
    $choice = Ask "Choose 1 or 2" "1"
    $mode = if ($choice -eq "2") { "anthropic-key" } else { "claude-account" }

    if ($mode -eq "anthropic-key") {
        $key = Read-Secret "Paste your Anthropic API key (starts with sk-ant-; it stays hidden)"
        if ($key -like "sk-ant-*") {
            [Environment]::SetEnvironmentVariable("JARVIS_ANTHROPIC_API_KEY", $key, "User")
            $env:JARVIS_ANTHROPIC_API_KEY = $key
            Write-Host "   Key saved to your Windows user environment (not to any file)." -ForegroundColor Green
        } else {
            Write-Host "   That doesn't look like an Anthropic key; run setup again to enter it." -ForegroundColor Yellow
        }
        Remove-Variable key
    }

    Write-Host ""
    Write-Host "Better speech recognition (optional): a free Groq API key from https://console.groq.com/keys" -ForegroundColor Yellow
    Write-Host "  Your voice clips are then transcribed by Groq. Leave empty to keep everything on this PC."
    $groq = Read-Secret "Groq key (or just press Enter)"
    if ($groq -like "gsk_*") {
        [Environment]::SetEnvironmentVariable("GROQ_API_KEY", $groq, "User")
        Write-Host "   Groq key saved to your Windows user environment." -ForegroundColor Green
    }
    Remove-Variable groq

    Write-Host ""
    $city = Ask "Your city, for the weather panel (or Enter to skip)"
    $cityArgs = if ($city) { @("--city", $city) } else { @() }
    Invoke-Step "Save your settings" { & $Py -m jarvis.setup_user --mode $mode @cityArgs }

    if ($mode -eq "claude-account") {
        Invoke-Step "Sign in to your Claude account" {
            $cli = (& $Py -c "from jarvis.claude.auth import cli_path; print(cli_path() or '')").Trim()
            if (-not $cli) { throw "Claude CLI not found in the installed packages." }
            & $cli auth status *> $null
            if ($LASTEXITCODE -ne 0) {
                $global:LASTEXITCODE = 0
                Write-Host "   A browser window opens: sign in with your Claude account, then come back here."
                & $cli auth login
            }
        }
    }

    $autostart = Ask "Start Jarvis automatically when you log in? (y/n)" "y"
}

Invoke-Step "Memory folder" {
    & $Py -c "from jarvis.config import load_config; from jarvis.memory.vault import Vault; Vault(load_config().paths.vault).ensure()"
    if ($WithObsidian) {
        winget install --id Obsidian.Obsidian -e --silent --accept-package-agreements --accept-source-agreements
    }
}

if ($WithNightly) {
    Invoke-Step "Local models for the nightly indexer (Ollama)" {
        if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { throw "Ollama not installed: winget install Ollama.Ollama" }
        foreach ($m in @("qwen3:4b", "qwen2.5vl:3b", "qwen3-embedding:0.6b")) { ollama pull $m }
    }
    Invoke-Step "Nightly indexer task" {
        & powershell -ExecutionPolicy Bypass -File (Join-Path $Root "scripts\install-nightly.ps1")
    }
}

if (-not $NoShortcut) { Invoke-Step "Desktop shortcut" { & $Py scripts\make_shortcut.py } }

if ($autostart -match "^(y|yes|o|oui)$") {
    Invoke-Step "Start Jarvis at login" {
        & powershell -ExecutionPolicy Bypass -File (Join-Path $Root "scripts\install-startup.ps1")
    }
}

Write-Host ""
if ($script:Failed.Count) {
    Write-Host "Setup finished with problems in: $($script:Failed -join ', ')" -ForegroundColor Yellow
    Write-Host "Fix them (see the messages above) and double-click Install-Jarvis.bat again."
    exit 1
}
Write-Host "All done! Double-click 'Jarvis' on your Desktop, then say 'Hey Jarvis' or type in the chat." -ForegroundColor Green
Write-Host "If Jarvis can't hear you: Windows Settings > Privacy & security > Microphone > allow desktop apps."
