"""Settings from the environment (.env locally). Nothing here is a secret by itself."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
LLM_MODES = ("live", "replay", "off")
MAX_DAILY_CAP_USD = 20  # R-19: the production cap
DEMO_PASSWORD = "zmiron-demo"  # not a secret: demo mode has only invented data and answers only on this computer


@dataclass(frozen=True)
class Settings:
    db_path: Path
    llm_mode: str
    llm_model: str = "claude-sonnet-5-6"
    daily_cap_usd: float = 5.0
    password: str = field(default=DEMO_PASSWORD, repr=False)
    export_path: Path = ROOT / "exports"
    upload_path: Path = ROOT / "uploads"


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    mode = os.environ.get("LLM_MODE", "replay").strip().lower()
    if mode not in LLM_MODES:
        raise ValueError(f"LLM_MODE must be one of {', '.join(LLM_MODES)}, got {mode!r}")
    cap = float(os.environ.get("LLM_DAILY_CAP_USD") or Settings.daily_cap_usd)
    if not 0 < cap <= MAX_DAILY_CAP_USD:
        raise ValueError(f"LLM_DAILY_CAP_USD must be above 0 and at most {MAX_DAILY_CAP_USD}")
    password = os.environ.get("APP_PASSWORD", "").strip()
    if mode == "live" and len(password) < 8:
        raise ValueError("APP_PASSWORD needs at least 8 characters when LLM_MODE=live")
    if mode == "live" and password == DEMO_PASSWORD:
        raise ValueError("APP_PASSWORD must not be the demo password when LLM_MODE=live: that one is public")
    return Settings(
        db_path=Path(os.environ.get("DB_PATH") or ROOT / "zmiron.db"), llm_mode=mode,
        llm_model=os.environ.get("LLM_MODEL") or Settings.llm_model, daily_cap_usd=cap,
        password=password or DEMO_PASSWORD,
        export_path=Path(os.environ.get("EXPORT_PATH") or ROOT / "exports"), upload_path=Path(os.environ.get("UPLOAD_PATH") or ROOT / "uploads"))
