"""Load config.toml into frozen dataclasses. All tunables live in the TOML file."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config.toml"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Tier:
    model: str
    effort: str | None


@dataclass(frozen=True)
class AudioCfg:
    input_device: str | int = ""
    output_device: str | int = ""


@dataclass(frozen=True)
class WakeCfg:
    model: str = "hey_jarvis"
    threshold: float = 0.5
    speaking_threshold: float = 0.75
    candidate_threshold: float = 0.25
    refractory_seconds: float = 1.5


@dataclass(frozen=True)
class VadCfg:
    speech_threshold: float = 0.5
    end_silence_seconds: float = 0.8
    start_timeout_seconds: float = 5.0
    max_utterance_seconds: float = 20.0


@dataclass(frozen=True)
class SttCfg:
    model: str = "small.en"
    compute_type: str = "int8"
    beam_size: int = 1
    cloud: str = ""                          # "groq" = cloud Whisper (key from GROQ_API_KEY env var); "" = local only
    cloud_model: str = "whisper-large-v3"
    prompt: str = "A conversation with Jarvis, a voice assistant."            # words to expect (names, jargon) - helps with accents


@dataclass(frozen=True)
class AuthCfg:
    mode: str = "claude-account"   # claude-account | anthropic-key


@dataclass(frozen=True)
class TtsCfg:
    voice: Path = Path("models/piper/en_GB-alan-medium.onnx")
    length_scale: float = 1.12
    sentence_silence: float = 0.15


@dataclass(frozen=True)
class RouterCfg:
    model: str = "haiku"
    effort: str | None = "low"
    timeout_seconds: float = 6.0


@dataclass(frozen=True)
class ClaudeCfg:
    tiers: dict[str, Tier]
    tier_descriptions: dict[str, str]
    overrides: dict[str, str]
    router: RouterCfg
    permission_mode: str = "default"
    cap_at_5h_utilization: float = 0.9
    tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class PathsCfg:
    workspace: Path
    vault: Path
    data: Path
    logs: Path
    models: Path


@dataclass(frozen=True)
class UiCfg:
    enabled: bool = True
    port: int = 8765
    pill: bool = True
    palette: str = "cyan"


@dataclass(frozen=True)
class WeatherCfg:
    label: str = ""
    lat: float = 0.0
    lon: float = 0.0


@dataclass(frozen=True)
class NightlyCfg:
    approved: bool = False
    start: str = "01:00"
    end: str = "07:00"
    require_ac: bool = True
    idle_seconds: int = 120
    text_model: str = "qwen3:4b"
    vision_model: str = "qwen2.5vl:3b"
    embed_model: str = "qwen3-embedding:0.6b"
    sources: tuple[Path, ...] = ()
    exclude_dirs: tuple[str, ...] = ()
    exclude_paths: tuple[Path, ...] = ()
    image_ext: tuple[str, ...] = ()
    document_ext: tuple[str, ...] = ()
    audio_ext: tuple[str, ...] = ()


@dataclass(frozen=True)
class HudCfg:
    fullscreen_on_wake: bool = True
    monitor: int = 0
    strip_while_working: bool = True


@dataclass(frozen=True)
class ProtectCfg:
    """Absolute limits: never read, written, indexed, shown to Claude or clicked."""
    paths: tuple[Path, ...] = ()
    keywords: tuple[str, ...] = ()
    programs: tuple[str, ...] = ()
    system_folder_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Config:
    followup_seconds: float
    audio: AudioCfg
    wake: WakeCfg
    vad: VadCfg
    stt: SttCfg
    tts: TtsCfg
    confirm_timeout_seconds: float
    claude: ClaudeCfg
    paths: PathsCfg
    ui: UiCfg
    weather: WeatherCfg
    nightly: NightlyCfg
    root: Path = field(default=PROJECT_ROOT)
    time_offset_minutes: float = 0.0
    protect: ProtectCfg = field(default_factory=ProtectCfg)
    hud: HudCfg = field(default_factory=HudCfg)
    auth: AuthCfg = AuthCfg()

    def tier(self, name: str | None) -> Tier:
        return self.claude.tiers.get((name or "").lower(), self.claude.tiers["default"])


def _path(value: str, root: Path) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(value)))
    return p if p.is_absolute() else (root / p)


def _effort(value) -> str | None:
    return value or None


def _section(cls, data: dict, **overrides):
    known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
    known.update(overrides)
    return cls(**known)


def user_config_path() -> Path:
    """This user's own settings (protected folders, city, sign-in...), kept outside the repo."""
    if os.environ.get("JARVIS_USER_CONFIG"):
        return Path(os.environ["JARVIS_USER_CONFIG"])
    return Path(os.environ.get("APPDATA") or Path.home()) / "Jarvis" / "config.toml"


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _read_toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"Cannot read {path}: {e}") from e


def load_config(path: Path | None = None, user: bool = True) -> Config:
    """Shipped defaults (config.toml), with the user's own file layered on top unless user=False."""
    path = Path(path or DEFAULT_CONFIG)
    raw = _read_toml(path)
    if user and user_config_path().is_file():
        raw = _merge(raw, _read_toml(user_config_path()))
    root = PROJECT_ROOT if path.resolve().parent == PROJECT_ROOT else path.resolve().parent

    c = raw.get("claude", {})
    tiers_raw = c.get("tiers", {})
    if "default" not in tiers_raw:
        raise ConfigError("config.toml must define [claude.tiers.default]")
    tiers = {n.lower(): Tier(t["model"], _effort(t.get("effort"))) for n, t in tiers_raw.items()}
    r = c.get("router", {})
    claude = ClaudeCfg(
        tiers=tiers,
        tier_descriptions={n.lower(): t.get("description", "") for n, t in tiers_raw.items()},
        overrides={k.lower(): v.lower() for k, v in c.get("overrides", {}).items()},
        router=RouterCfg(r.get("model", "haiku"), _effort(r.get("effort", "low")),
                         float(r.get("timeout_seconds", 6.0))),
        permission_mode=c.get("permission_mode", "default"),
        cap_at_5h_utilization=float(c.get("cap_at_5h_utilization", 0.9)),
        tools=tuple(c.get("tools", ())),
    )
    for phrase, tier in claude.overrides.items():
        if tier not in tiers:
            raise ConfigError(f"override '{phrase}' points to unknown tier '{tier}'")

    p = raw.get("paths", {})
    paths = PathsCfg(*(_path(p.get(k, d), root) for k, d in (
        ("workspace", "~/JarvisWorkspace"), ("vault", "~/JarvisVault"),
        ("data", "data"), ("logs", "logs"), ("models", "models"))))

    t = raw.get("tts", {})
    n = raw.get("nightly", {})
    pr = raw.get("protect", {})
    tup = lambda key: tuple(n.get(key, ()))  # noqa: E731
    return Config(
        followup_seconds=float(raw.get("followup_seconds", 15)),
        audio=_section(AudioCfg, raw.get("audio", {})),
        wake=_section(WakeCfg, raw.get("wake", {})),
        vad=_section(VadCfg, raw.get("vad", {})),
        stt=_section(SttCfg, raw.get("stt", {})),
        auth=_section(AuthCfg, raw.get("auth", {})),
        tts=_section(TtsCfg, t, voice=_path(t.get("voice", str(TtsCfg.voice)), root)),
        confirm_timeout_seconds=float(raw.get("confirm", {}).get("timeout_seconds", 10)),
        claude=claude,
        paths=paths,
        ui=_section(UiCfg, raw.get("ui", {})),
        weather=_section(WeatherCfg, raw.get("weather", {})),
        nightly=_section(
            NightlyCfg, n,
            sources=tuple(_path(s, root) for s in n.get("sources", ())),
            exclude_paths=tuple(_path(s, root) for s in n.get("exclude_paths", ())),
            exclude_dirs=tup("exclude_dirs"), image_ext=tup("image_ext"),
            document_ext=tup("document_ext"), audio_ext=tup("audio_ext")),
        root=root,
        time_offset_minutes=float(raw.get("time_offset_minutes", 0)),
        protect=ProtectCfg(
            paths=tuple(_path(s, root) for s in pr.get("paths", ())),
            keywords=tuple(pr.get("keywords", ())), programs=tuple(x.lower() for x in pr.get("programs", ())),
            system_folder_names=tuple(pr.get("system_folder_names", ()))),
        hud=_section(HudCfg, raw.get("hud", {})),
    )
