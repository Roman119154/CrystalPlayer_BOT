from __future__ import annotations

import asyncio
import html
import logging
import random
import uuid
from collections import OrderedDict
from typing import Any

from aiogram import F, Router
from aiogram.enums import ChatAction, ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

from bot.config import config
from bot.database import db
from bot.keyboards import (
    build_channel_ad_keyboard,
    build_search_results_keyboard,
    build_start_keyboard,
    build_subscribe_keyboard,
)
from bot.music import cleanup_temp_audio, download_and_cache_track, search_tracks

logger = logging.getLogger(__name__)
router = Router(name="crystal_player")

MAX_SEARCH_SESSIONS = 300
_search_sessions: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
_download_locks: dict[str, asyncio.Lock] = {}


def _detect_lang(language_code: str | None) -> str:
    code = (language_code or "").lower()
    if code.startswith("de"):
        return "de"
    if code.startswith("uk"):
        return "uk"
    return "en"


_TEXTS: dict[str, dict[str, str]] = {
    "uk": {
        "start": (
            "🎧 <b>Crystal Player</b> — швидкий музичний плеєр у Telegram.\n\n"
            "🔎 Просто надішли назву пісні або виконавця, щоб знайти трек і одразу отримати аудіофайл.\n\n"
            "⭐ <b>Підписка за зірки</b> прибирає рекламу та підтримує розвиток бота.\n"
            "Команда для підписки: /subscribe"
        ),
        "ad": "🔥 <b>Подобається Crystal Player?</b>\nПідписуйся на наш канал 👇",
        "sub_menu": (
            "⭐ <b>Підписка / Донат Crystal Player</b>\n\n"
            "Обери тариф за Telegram Stars (⭐):\n"
            "• 1 місяць — <b>30 ⭐</b>\n"
            "• 2 місяці — <b>55 ⭐</b>\n"
            "• 3 місяці — <b>75 ⭐</b>\n\n"
            "🚫 Підписка вимикає рекламу після завантаження треків.\n"
            "{status}"
        ),
        "status_active": "✅ Статус: <b>Активна</b> (до <code>{until}</code>)",
        "status_active_inf": "✅ Статус: <b>Активна</b>",
        "status_inactive": "❌ Статус: <b>Не активна</b>",
        "searching": "🔍 Шукаю треки...",
        "search_error": "⚠️ Сталася помилка під час пошуку. Спробуй інший запит.",
        "not_found": "😔 За твоїм запитом нічого не знайдено.",
        "results_title": "🔍 <b>Результати пошуку:</b> <i>{query}</i>",
        "expired_search": "Результати пошуку застаріли. Надішли запит ще раз.",
        "track_not_found": "Трек не знайдено.",
        "loading_toast": "⏳ Завантажую трек...",
        "downloading_msg": "⏳ Завантажую: <b>{title}</b> — {artist}...",
        "download_error": "⚠️ Не вдалося завантажити трек ({err}). Спробуй інший результат.",
        "paid_ok": (
            "🎉 <b>Дякуємо за підтримку!</b>\n"
            "Підписку активовано до <code>{until}</code>."
        ),
        "inv_1m_title": "Crystal Player — 1 місяць",
        "inv_1m_desc": "Підписка на 1 місяць без реклами",
        "inv_2m_title": "Crystal Player — 2 місяці",
        "inv_2m_desc": "Підписка на 2 місяці без реклами",
        "inv_3m_title": "Crystal Player — 3 місяці",
        "inv_3m_desc": "Підписка на 3 місяці без реклами",
    },
    "en": {
        "start": (
            "🎧 <b>Crystal Player</b> — fast music player right in Telegram.\n\n"
            "🔎 Just send a song title or artist name to search and get the audio file right away.\n\n"
            "⭐ <b>Stars Subscription</b> removes ads and supports the bot.\n"
            "Subscribe command: /subscribe"
        ),
        "ad": "🔥 <b>Enjoying Crystal Player?</b>\nJoin our channel 👇",
        "sub_menu": (
            "⭐ <b>Crystal Player Subscription / Donate</b>\n\n"
            "Choose a Telegram Stars (⭐) plan:\n"
            "• 1 Month — <b>30 ⭐</b>\n"
            "• 2 Months — <b>55 ⭐</b>\n"
            "• 3 Months — <b>75 ⭐</b>\n\n"
            "🚫 Subscription removes ads after track downloads.\n"
            "{status}"
        ),
        "status_active": "✅ Status: <b>Active</b> (until <code>{until}</code>)",
        "status_active_inf": "✅ Status: <b>Active</b>",
        "status_inactive": "❌ Status: <b>Inactive</b>",
        "searching": "🔍 Searching tracks...",
        "search_error": "⚠️ Search error occurred. Try another query.",
        "not_found": "😔 No tracks found for your query.",
        "results_title": "🔍 <b>Search results:</b> <i>{query}</i>",
        "expired_search": "Search results expired. Send your query again.",
        "track_not_found": "Track not found.",
        "loading_toast": "⏳ Loading track...",
        "downloading_msg": "⏳ Downloading: <b>{title}</b> — {artist}...",
        "download_error": "⚠️ Failed to download track ({err}). Try another result.",
        "paid_ok": (
            "🎉 <b>Thank you for your support!</b>\n"
            "Subscription active until <code>{until}</code>."
        ),
        "inv_1m_title": "Crystal Player — 1 Month",
        "inv_1m_desc": "1-month ad-free subscription",
        "inv_2m_title": "Crystal Player — 2 Months",
        "inv_2m_desc": "2-month ad-free subscription",
        "inv_3m_title": "Crystal Player — 3 Months",
        "inv_3m_desc": "3-month ad-free subscription",
    },
    "de": {
        "start": (
            "🎧 <b>Crystal Player</b> — schneller Musik-Player direkt in Telegram.\n\n"
            "🔎 Sende einfach einen Songtitel oder Künstlernamen, um Tracks zu suchen und sofort als Audio zu erhalten.\n\n"
            "⭐ <b>Abo für Sterne</b> entfernt Werbung und unterstützt den Bot.\n"
            "Befehl für das Abo: /subscribe"
        ),
        "ad": "🔥 <b>Gefällt dir Crystal Player?</b>\nAbonniere unseren Kanal 👇",
        "sub_menu": (
            "⭐ <b>Crystal Player Abo / Support</b>\n\n"
            "Wähle einen Tarif mit Telegram Stars (⭐):\n"
            "• 1 Monat — <b>30 ⭐</b>\n"
            "• 2 Monate — <b>55 ⭐</b>\n"
            "• 3 Monate — <b>75 ⭐</b>\n\n"
            "🚫 Das Abo entfernt Werbung nach dem Herunterladen.\n"
            "{status}"
        ),
        "status_active": "✅ Status: <b>Aktiv</b> (bis <code>{until}</code>)",
        "status_active_inf": "✅ Status: <b>Aktiv</b>",
        "status_inactive": "❌ Status: <b>Inaktiv</b>",
        "searching": "🔍 Suche Tracks...",
        "search_error": "⚠️ Fehler bei der Suche. Versuche einen anderen Begriff.",
        "not_found": "😔 Zu deiner Anfrage wurde nichts gefunden.",
        "results_title": "🔍 <b>Suchergebnisse:</b> <i>{query}</i>",
        "expired_search": "Suchergebnisse sind abgelaufen. Sende die Anfrage erneut.",
        "track_not_found": "Track nicht gefunden.",
        "loading_toast": "⏳ Lade Track...",
        "downloading_msg": "⏳ Lade herunter: <b>{title}</b> — {artist}...",
        "download_error": "⚠️ Track konnte nicht geladen werden ({err}). Probiere ein anderes Ergebnis.",
        "paid_ok": (
            "🎉 <b>Vielen Dank für den Support!</b>\n"
            "Abo aktiv bis <code>{until}</code>."
        ),
        "inv_1m_title": "Crystal Player — 1 Monat",
        "inv_1m_desc": "1 Monat ohne Werbung",
        "inv_2m_title": "Crystal Player — 2 Monate",
        "inv_2m_desc": "2 Monate ohne Werbung",
        "inv_3m_title": "Crystal Player — 3 Monate",
        "inv_3m_desc": "3 Monate ohne Werbung",
    },
}


def _msg(lang: str, key: str, **kwargs: Any) -> str:
    pack = _TEXTS.get(lang) or _TEXTS["en"]
    template = pack.get(key) or _TEXTS["en"][key]
    return template.format(**kwargs) if kwargs else template


async def _resolve_lang(user: Any) -> str:
    if not user:
        return "en"
    detected = _detect_lang(getattr(user, "language_code", None))
    existing = await db.ensure_user(user.id)
    if existing.get("lang") in ("uk", "en", "de"):
        return str(existing["lang"])
    return await db.set_user_lang(user.id, detected)


def _store_search_session(tracks: list[dict[str, Any]]) -> str:
    search_id = uuid.uuid4().hex[:10]
    _search_sessions[search_id] = tracks
    while len(_search_sessions) > MAX_SEARCH_SESSIONS:
        _search_sessions.popitem(last=False)
    return search_id


def _get_download_lock(source_id: str) -> asyncio.Lock:
    lock = _download_locks.get(source_id)
    if lock is None:
        lock = asyncio.Lock()
        _download_locks[source_id] = lock
    return lock


async def _maybe_send_ad(bot: Any, chat_id: int, user_id: int, lang: str) -> None:
    try:
        is_premium = await db.has_active_premium(user_id)
        if is_premium:
            return
        if random.random() < config.ad_probability:
            await bot.send_message(
                chat_id=chat_id,
                text=_msg(lang, "ad"),
                reply_markup=build_channel_ad_keyboard(lang),
                parse_mode=ParseMode.HTML,
            )
    except Exception:
        logger.exception("Не удалось отправить рекламу пользователю %s", user_id)


async def _send_subscribe_menu(chat_or_msg: Message, user_id: int, lang: str) -> None:
    user = await db.ensure_user(user_id)
    is_premium = await db.has_active_premium(user_id)

    if is_premium and user.get("premium_until"):
        status = _msg(lang, "status_active", until=str(user["premium_until"])[:10])
    elif is_premium:
        status = _msg(lang, "status_active_inf")
    else:
        status = _msg(lang, "status_inactive")

    await chat_or_msg.answer(
        text=_msg(lang, "sub_menu", status=status),
        reply_markup=build_subscribe_keyboard(lang),
        parse_mode=ParseMode.HTML,
    )


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    lang = await _resolve_lang(message.from_user)
    if message.from_user and message.from_user.language_code:
        detected = _detect_lang(message.from_user.language_code)
        lang = await db.set_user_lang(message.from_user.id, detected)
    await message.answer(
        text=_msg(lang, "start"),
        reply_markup=build_start_keyboard(lang),
        parse_mode=ParseMode.HTML,
    )


@router.message(Command("subscribe"))
async def cmd_subscribe(message: Message) -> None:
    lang = await _resolve_lang(message.from_user)
    user_id = message.from_user.id if message.from_user else 0
    await _send_subscribe_menu(message, user_id, lang)


@router.callback_query(F.data == "sub:menu")
async def cb_sub_menu(callback: CallbackQuery) -> None:
    lang = await _resolve_lang(callback.from_user)
    user_id = callback.from_user.id if callback.from_user else 0
    if callback.message:
        await _send_subscribe_menu(callback.message, user_id, lang)
    await callback.answer()


@router.callback_query(F.data.startswith("pay:"))
async def cb_send_stars_invoice(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3 or not callback.message or not callback.bot:
        await callback.answer()
        return

    try:
        days = int(parts[1])
        stars = int(parts[2])
    except ValueError:
        await callback.answer()
        return

    lang = await _resolve_lang(callback.from_user)
    plan_map: dict[int, tuple[str, str]] = {
        30: (_msg(lang, "inv_1m_title"), _msg(lang, "inv_1m_desc")),
        60: (_msg(lang, "inv_2m_title"), _msg(lang, "inv_2m_desc")),
        90: (_msg(lang, "inv_3m_title"), _msg(lang, "inv_3m_desc")),
    }
    title, description = plan_map.get(days, (_msg(lang, "inv_1m_title"), _msg(lang, "inv_1m_desc")))

    await callback.bot.send_invoice(
        chat_id=callback.message.chat.id,
        title=title,
        description=description,
        payload=f"sub:{days}:{stars}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=title, amount=stars)],
    )
    await callback.answer()


@router.pre_checkout_query()
async def on_pre_checkout(pre_checkout_query: PreCheckoutQuery) -> None:
    await pre_checkout_query.answer(ok=True)


@router.message(F.successful_payment)
async def on_successful_payment(message: Message) -> None:
    if not message.from_user or not message.successful_payment:
        return

    user_id = message.from_user.id
    lang = await _resolve_lang(message.from_user)
    payload = message.successful_payment.invoice_payload or ""
    parts = payload.split(":")

    days = 30
    if len(parts) >= 2:
        try:
            days = max(1, int(parts[1]))
        except ValueError:
            days = 30

    new_until = await db.grant_premium_days(user_id=user_id, days=days)
    await message.answer(
        text=_msg(lang, "paid_ok", until=new_until[:10]),
        parse_mode=ParseMode.HTML,
    )


@router.callback_query(F.data == "noop")
async def cb_noop(callback: CallbackQuery) -> None:
    await callback.answer()


@router.message(F.text & ~F.text.startswith("/"))
async def handle_search_query(message: Message) -> None:
    query = (message.text or "").strip()
    if not query:
        return

    lang = await _resolve_lang(message.from_user)
    status_msg = await message.answer(_msg(lang, "searching"))
    try:
        tracks = await search_tracks(query, limit=config.search_limit)
    except Exception:
        logger.exception("Ошибка поиска по запросу: %s", query)
        await status_msg.edit_text(_msg(lang, "search_error"))
        return

    if not tracks:
        await status_msg.edit_text(_msg(lang, "not_found"))
        return

    search_id = _store_search_session(tracks)
    safe_query = html.escape(query)
    keyboard = build_search_results_keyboard(search_id=search_id, tracks=tracks, page=1, lang=lang)

    await status_msg.edit_text(
        text=_msg(lang, "results_title", query=safe_query),
        reply_markup=keyboard,
        parse_mode=ParseMode.HTML,
    )


@router.callback_query(F.data.startswith("pg:"))
async def cb_pagination(callback: CallbackQuery) -> None:
    lang = await _resolve_lang(callback.from_user)
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer()
        return

    _, search_id, page_str = parts
    tracks = _search_sessions.get(search_id)
    if not tracks:
        await callback.answer(_msg(lang, "expired_search"), show_alert=True)
        return

    try:
        page = int(page_str)
    except ValueError:
        await callback.answer()
        return

    keyboard = build_search_results_keyboard(
        search_id=search_id,
        tracks=tracks,
        page=page,
        lang=lang,
    )
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=keyboard)
        except Exception:
            pass
    await callback.answer()


@router.callback_query(F.data.startswith("trk:"))
async def cb_select_and_send_track(callback: CallbackQuery) -> None:
    if not callback.message or not callback.from_user or not callback.bot:
        await callback.answer()
        return

    user_id = callback.from_user.id
    chat_id = callback.message.chat.id
    lang = await _resolve_lang(callback.from_user)

    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer()
        return

    _, search_id, idx_str = parts
    tracks = _search_sessions.get(search_id)
    if not tracks:
        await callback.answer(_msg(lang, "expired_search"), show_alert=True)
        return

    try:
        index = int(idx_str)
    except ValueError:
        await callback.answer()
        return

    if index < 0 or index >= len(tracks):
        await callback.answer(_msg(lang, "track_not_found"), show_alert=True)
        return

    track = tracks[index]
    source_id = str(track["sourceid"])
    title = str(track["title"])
    artist = str(track["artist"])
    duration = int(track.get("duration") or 0)
    webpage_url = str(track["webpageurl"])

    await db.upsert_track(
        source_id=source_id,
        title=title,
        artist=artist,
        duration=duration,
        webpage_url=webpage_url,
    )

    await callback.answer(_msg(lang, "loading_toast"))

    cached_file_id = await db.get_cached_file_id(source_id)
    if cached_file_id:
        try:
            await callback.bot.send_chat_action(chat_id=chat_id, action=ChatAction.UPLOAD_VOICE)
            await callback.bot.send_audio(
                chat_id=chat_id,
                audio=cached_file_id,
                title=title,
                performer=artist,
                duration=duration if duration > 0 else None,
            )
            await db.add_history(user_id=user_id, track_title=f"{artist} - {title}")
            await _maybe_send_ad(callback.bot, chat_id, user_id, lang)
            return
        except Exception:
            logger.warning("Кэшированный file_id недействителен для %s, перекачиваю", source_id)

    safe_title = html.escape(title)
    safe_artist = html.escape(artist)
    status_msg = await callback.message.answer(
        _msg(lang, "downloading_msg", title=safe_title, artist=safe_artist),
        parse_mode=ParseMode.HTML,
    )
    lock = _get_download_lock(source_id)

    try:
        async with lock:
            cached_after_wait = await db.get_cached_file_id(source_id)
            if cached_after_wait:
                await callback.bot.send_audio(
                    chat_id=chat_id,
                    audio=cached_after_wait,
                    title=title,
                    performer=artist,
                    duration=duration if duration > 0 else None,
                )
                await status_msg.delete()
                await db.add_history(user_id=user_id, track_title=f"{artist} - {title}")
                await _maybe_send_ad(callback.bot, chat_id, user_id, lang)
                return

            audio_path = await download_and_cache_track(
                source_id=source_id,
                webpage_url=webpage_url,
            )

            await callback.bot.send_chat_action(chat_id=chat_id, action=ChatAction.UPLOAD_VOICE)
            sent_msg = await callback.bot.send_audio(
                chat_id=chat_id,
                audio=FSInputFile(audio_path),
                title=title,
                performer=artist,
                duration=duration if duration > 0 else None,
            )

            if sent_msg.audio and sent_msg.audio.file_id:
                await db.save_cached_file_id(
                    source_id=source_id,
                    title=title,
                    artist=artist,
                    duration=duration,
                    webpage_url=webpage_url,
                    file_id=sent_msg.audio.file_id,
                )

            await status_msg.delete()
            await db.add_history(user_id=user_id, track_title=f"{artist} - {title}")
            await _maybe_send_ad(callback.bot, chat_id, user_id, lang)

    except Exception as exc:
        logger.exception("Ошибка скачивания трека %s", source_id)
        safe_err = html.escape(str(exc)[:200])
        await status_msg.edit_text(_msg(lang, "download_error", err=safe_err))
    finally:
        cleanup_temp_audio(source_id)