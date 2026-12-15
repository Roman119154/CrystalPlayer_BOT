from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR: Path = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _resolve_path(raw_path: str, default_name: str) -> Path:
    cleaned = (raw_path or "").strip()
    target = Path(cleaned) if cleaned else Path(default_name)
    return target if target.is_absolute() else (BASE_DIR / target).resolve()


@dataclass(frozen=True)
class Config:
    bot_token: str
    channel_url: str
    db_path: Path
    temp_dir: Path
    cache_dir: Path
    ffmpeg_bin: str
    search_limit: int = 100
    page_size: int = 10
    ad_probability: float = 0.25
    premium_plans: tuple[tuple[str, int, int], ...] = (
        ("1 месяц", 30, 30),
        ("2 месяца", 55, 60),
        ("3 месяца", 75, 90),
    )

    def ensure_dirs(self) -> None:
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)


def load_config() -> Config:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if not bot_token:
        raise RuntimeError("Не задан BOT_TOKEN в файле .env")

    channel_url = os.getenv("CHANNEL_URL", "https://t.me/telegram").strip()
    if not channel_url:
        channel_url = "https://t.me/telegram"

    db_path = _resolve_path(os.getenv("DB_PATH", "crystal_player.db"), "crystal_player.db")
    temp_dir = _resolve_path(os.getenv("TEMP_DIR", "tempaudio"), "tempaudio")
    cache_dir = _resolve_path(os.getenv("CACHE_DIR", "effectscache"), "effectscache")
    ffmpeg_bin = os.getenv("FFMPEG_BIN", "ffmpeg").strip() or "ffmpeg"

    return Config(
        bot_token=bot_token,
        channel_url=channel_url,
        db_path=db_path,
        temp_dir=temp_dir,
        cache_dir=cache_dir,
        ffmpeg_bin=ffmpeg_bin,
    )


config: Config = load_config()
config.ensure_dirs()