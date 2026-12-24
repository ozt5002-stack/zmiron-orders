"""Settings from the environment (.env locally). Nothing here is a secret by itself."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
LLM_MODES = ("live", "replay", "off")


@dataclass(frozen=True)
class Settings:
    db_path: Path
    llm_mode: str


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    mode = os.environ.get("LLM_MODE", "replay").strip().lower()
    if mode not in LLM_MODES:
        raise ValueError(f"LLM_MODE must be one of {', '.join(LLM_MODES)}, got {mode!r}")
    return Settings(db_path=Path(os.environ.get("DB_PATH") or ROOT / "zmiron.db"), llm_mode=mode)
