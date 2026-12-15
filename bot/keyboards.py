from __future__ import annotations

import math
from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.config import config

_LABELS: dict[str, dict[str, str]] = {
    "uk": {
        "channel": "📢 Канал",
        "premium": "⭐ Підписка",
        "untitled": "Без назви",
        "unknown": "Невідомий",
        "m1": "1 місяць — 30 ⭐",
        "m2": "2 місяці — 55 ⭐",
        "m3": "3 місяці — 75 ⭐",
    },
    "en": {
        "channel": "📢 Channel",
        "premium": "⭐ Subscribe",
        "untitled": "Untitled",
        "unknown": "Unknown",
        "m1": "1 Month — 30 ⭐",
        "m2": "2 Months — 55 ⭐",
        "m3": "3 Months — 75 ⭐",
    },
    "de": {
        "channel": "📢 Kanal",
        "premium": "⭐ Abo",
        "untitled": "Ohne Titel",
        "unknown": "Unbekannt",
        "m1": "1 Monat — 30 ⭐",
        "m2": "2 Monate — 55 ⭐",
        "m3": "3 Monate — 75 ⭐",
    },
}


def _t(lang: str, key: str) -> str:
    pack = _LABELS.get(lang) or _LABELS["en"]
    return pack.get(key) or _LABELS["en"][key]


def format_duration(seconds: int | float | None) -> str:
    total = max(0, int(seconds or 0))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def build_start_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=_t(lang, "channel"), url=config.channel_url),
                InlineKeyboardButton(text=_t(lang, "premium"), callback_data="sub:menu"),
            ]
        ]
    )


def build_channel_ad_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=_t(lang, "channel"), url=config.channel_url),
            ]
        ]
    )


def build_subscribe_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=_t(lang, "m1"), callback_data="pay:30:30")],
            [InlineKeyboardButton(text=_t(lang, "m2"), callback_data="pay:60:55")],
            [InlineKeyboardButton(text=_t(lang, "m3"), callback_data="pay:90:75")],
            [InlineKeyboardButton(text=_t(lang, "channel"), url=config.channel_url)],
        ]
    )


def build_search_results_keyboard(
    search_id: str,
    tracks: list[dict[str, Any]],
    page: int = 1,
    page_size: int = config.page_size,
    lang: str = "en",
) -> InlineKeyboardMarkup:
    total_items = len(tracks)
    total_pages = max(1, math.ceil(total_items / page_size))
    current_page = min(max(1, page), total_pages)

    start_idx = (current_page - 1) * page_size
    end_idx = start_idx + page_size
    page_items = tracks[start_idx:end_idx]

    rows: list[list[InlineKeyboardButton]] = []
    for offset, item in enumerate(page_items):
        absolute_index = start_idx + offset
        dur_str = format_duration(item.get("duration", 0))
        title = str(item.get("title") or _t(lang, "untitled")).strip()
        artist = str(item.get("artist") or _t(lang, "unknown")).strip()
        label = f"{dur_str} | {title} — {artist}"
        if len(label) > 60:
            label = label[:57] + "..."

        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"trk:{search_id}:{absolute_index}",
                )
            ]
        )

    prev_page = total_pages if current_page <= 1 else current_page - 1
    next_page = 1 if current_page >= total_pages else current_page + 1

    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️",
                callback_data=f"pg:{search_id}:{prev_page}",
            ),
            InlineKeyboardButton(
                text=f"{current_page}/{total_pages}",
                callback_data="noop",
            ),
            InlineKeyboardButton(
                text="➡️",
                callback_data=f"pg:{search_id}:{next_page}",
            ),
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)