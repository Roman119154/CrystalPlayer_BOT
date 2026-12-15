from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any

import yt_dlp

from bot.config import config

logger = logging.getLogger(__name__)

_SKIP_PATTERNS = re.compile(
    r"\b("
    r"track\s*breakdown|reaction|review|interview|podcast|mix\s*tape|compilation|"
    r"full\s*album|hour\s*loop|10\s*hours|tutorial|how\s*to\s*play|cover\s*by|karaoke|"
    r"instrumental\s*only|acapella|аудиокнига|разбор|реакция|интервью"
    r")\b",
    re.IGNORECASE,
)


def _clean_filename_part(text: str) -> str:
    sanitized = re.sub(r'[\\/:*?"<>|]+', "_", text).strip()
    return sanitized[:80] if sanitized else "track"


def _find_ffmpeg_dir() -> str | None:
    raw = (config.ffmpeg_bin or "ffmpeg").strip()
    raw_path = Path(raw)

    if raw_path.exists():
        if raw_path.is_file():
            return str(raw_path.parent)
        if raw_path.is_dir():
            return str(raw_path)

    found_ffmpeg = shutil.which(raw) or shutil.which("ffmpeg")
    if found_ffmpeg:
        return str(Path(found_ffmpeg).parent)

    search_roots: list[Path] = []
    local_app_data = os.getenv("LOCALAPPDATA", "").strip()
    program_files = os.getenv("PROGRAMFILES", "").strip()
    program_files_x86 = os.getenv("PROGRAMFILES(X86)", "").strip()

    if local_app_data:
        search_roots.append(Path(local_app_data) / "Microsoft" / "WinGet" / "Packages")
        search_roots.append(Path(local_app_data) / "Programs")
    if program_files:
        search_roots.append(Path(program_files))
    if program_files_x86:
        search_roots.append(Path(program_files_x86))
    search_roots.append(Path("C:/ffmpeg"))

    for root in search_roots:
        if not root.exists():
            continue
        try:
            for exe in root.rglob("ffmpeg.exe"):
                ffprobe_candidate = exe.parent / "ffprobe.exe"
                if ffprobe_candidate.exists():
                    return str(exe.parent)
        except OSError:
            continue

    return None


def get_track_cache_path(source_id: str) -> Path:
    digest = hashlib.sha256(f"{source_id}:track".encode("utf-8")).hexdigest()[:16]
    return config.cache_dir / f"{digest}.mp3"


def _prepare_cookies_file() -> Path | None:
    b64_data = os.getenv("YT_COOKIES_B64", "").strip()
    raw_text = os.getenv("YT_COOKIES_TEXT", "").strip()
    cookie_content = ""

    if b64_data:
        try:
            cookie_content = base64.b64decode(b64_data).decode("utf-8", errors="ignore")
        except Exception as exc:
            logger.warning("Не удалось декодировать YT_COOKIES_B64: %s", exc)
    elif raw_text:
        cookie_content = raw_text

    if not cookie_content.strip():
        return None

    cookie_path = config.temp_dir / "yt_cookies.txt"
    cookie_path.write_text(cookie_content, encoding="utf-8")
    return cookie_path


def _clean_track_title(title: str) -> str:
    cleaned = re.sub(r"\s*\[[^\]]*\]\s*", " ", title)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -–—|")
    return cleaned or "Без названия"


def _extract_artist_and_title(entry: dict[str, Any]) -> tuple[str, str]:
    raw_title = str(entry.get("title") or "").strip()
    artist = str(entry.get("artist") or entry.get("creator") or "").strip()
    track_name = str(entry.get("track") or "").strip()

    if artist and track_name:
        return artist, _clean_track_title(track_name)

    for sep in (" - ", " — ", " – "):
        if sep in raw_title:
            left, right = raw_title.split(sep, 1)
            left_clean = left.strip()
            right_clean = _clean_track_title(right)
            if right_clean:
                return artist or left_clean or "Неизвестен", right_clean

    uploader = str(entry.get("uploader") or entry.get("channel") or "Неизвестен").strip()
    final_title = _clean_track_title(raw_title or track_name or "Без названия")
    return artist or uploader, final_title


def _is_irrelevant_entry(title: str, artist: str, duration: int) -> bool:
    if duration > 1200:
        return True
    combined = f"{title} {artist}"
    return bool(_SKIP_PATTERNS.search(combined))


def _search_youtube_sync(query: str, limit: int) -> list[dict[str, Any]]:
    fetch_count = max(limit, min(limit + 25, 130))
    search_query = f"ytsearch{fetch_count}:{query}"
    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "noplaylist": True,
    }

    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_pairs: set[tuple[str, str, int]] = set()

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(search_query, download=False)

    entries = info.get("entries") if isinstance(info, dict) else None
    if not entries:
        return results

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        source_id = str(entry.get("id") or "").strip()
        if not source_id or source_id in seen_ids:
            continue
        seen_ids.add(source_id)

        webpage_url = str(entry.get("webpage_url") or entry.get("url") or "").strip()
        if not webpage_url.startswith("http"):
            webpage_url = f"https://www.youtube.com/watch?v={source_id}"

        artist, title = _extract_artist_and_title(entry)
        raw_duration = entry.get("duration")
        duration = int(raw_duration) if isinstance(raw_duration, (int, float)) and raw_duration > 0 else 0

        if _is_irrelevant_entry(title, artist, duration):
            continue

        dedup_key = (title.lower(), artist.lower(), duration)
        if dedup_key in seen_pairs:
            continue
        seen_pairs.add(dedup_key)

        results.append(
            {
                "sourceid": source_id,
                "title": title,
                "artist": artist,
                "duration": duration,
                "webpageurl": webpage_url,
            }
        )
        if len(results) >= limit:
            break

    return results


async def search_tracks(query: str, limit: int = config.search_limit) -> list[dict[str, Any]]:
    cleaned = " ".join(query.strip().split())
    if not cleaned:
        return []
    return await asyncio.to_thread(_search_youtube_sync, cleaned, limit)


def _download_track_sync(source_id: str, webpage_url: str) -> Path:
    config.ensure_dirs()
    cache_file = get_track_cache_path(source_id)
    if cache_file.exists() and cache_file.stat().st_size > 0:
        return cache_file

    safe_id = _clean_filename_part(source_id)
    temp_prefix = f"{safe_id}_dl"
    out_template = str(config.temp_dir / f"{temp_prefix}.%(ext)s")

    for old in config.temp_dir.glob(f"{temp_prefix}*"):
        if old.is_file():
            old.unlink(missing_ok=True)

    ffmpeg_dir = _find_ffmpeg_dir()
    cookie_file = _prepare_cookies_file()
    target_url = webpage_url or f"https://www.youtube.com/watch?v={source_id}"

    ydl_opts: dict[str, Any] = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": out_template,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "extractor_args": {
            "youtube": {
                "player_client": ["web", "android"],
            }
        },
    }

    if cookie_file:
        ydl_opts["cookiefile"] = str(cookie_file)

    if ffmpeg_dir:
        ydl_opts["ffmpeg_location"] = ffmpeg_dir
        ydl_opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([target_url])

    matches = sorted(
        [p for p in config.temp_dir.glob(f"{temp_prefix}*") if p.is_file() and p.stat().st_size > 0],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not matches:
        raise RuntimeError(f"Не удалось скачать аудиофайл для трека {source_id}")

    downloaded = matches[0]
    temp_target = config.cache_dir / f".tmp_{cache_file.name}"
    if temp_target.exists():
        temp_target.unlink(missing_ok=True)

    downloaded.replace(temp_target)
    temp_target.replace(cache_file)
    return cache_file


async def download_and_cache_track(source_id: str, webpage_url: str) -> Path:
    return await asyncio.to_thread(_download_track_sync, source_id, webpage_url)


def cleanup_temp_audio(source_id: str) -> None:
    safe_id = _clean_filename_part(source_id)
    for file_path in config.temp_dir.glob(f"{safe_id}_*"):
        if file_path.is_file():
            file_path.unlink(missing_ok=True)