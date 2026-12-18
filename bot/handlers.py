from __future__ import annotations

import asyncio
import html
import logging
import re
import shutil
import tempfile
import time

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InlineQueryResultsButton,
    InputTextMessageContent,
    Message,
    ReplyKeyboardRemove,
)

from . import config, db
from . import youtube as yt
from .utils import bar, fmt_duration, fmt_size, fmt_views, safe_filename

log = logging.getLogger("tojjam")
router = Router()
esc = html.escape

BOT_USERNAME = "MediaGrabberXBot"  # overwritten at startup from get_me()
LIMIT = config.MAX_FILE_MB * 1024 * 1024
HISTORY_PAGE_SIZE = 5

_sem = asyncio.Semaphore(config.MAX_PARALLEL)
_active: set[int] = set()
_inline_token: dict[int, int] = {}


# ───────────────────────── helpers ─────────────────────────
SEP = "━━━━━━━━━━━━━━"
NUMS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]

# legacy reply-keyboard labels (old users may still have the old keyboard)
BTN_HISTORY = "📥 تاریخچه"
BTN_HELP = "📖 راهنما"
BTN_SHARE = "📤 معرفی به دوستان"


def instant_search_kb(extra_home: bool = False) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="⚡️ شروع جستجوی لحظه‌ای", switch_inline_query_current_chat="")]]
    if extra_home:
        rows.append([InlineKeyboardButton(text="🏠 منوی اصلی", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def welcome_text(name: str) -> str:
    return (
        f"سلام {esc(name)} 👋\n"
        "به <b>MediaGrabber</b> خوش اومدی!\n\n"
        f"{SEP}\n"
        "🔗 لینک یوتیوب بفرست\n"
        "🔎 اسم ویدیو یا آهنگ رو بنویس\n"
        "⚡️ یا جستجوی لحظه‌ای رو بزن\n"
        f"{SEP}\n"
        "🎵 خروجی MP3  •  🎬 ویدیو تا 1080p\n"
        "⚡️ ویدیوهای قبلاً دانلودشده فوری ارسال می‌شن"
    )


def start_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⚡️ شروع جستجوی لحظه‌ای", switch_inline_query_current_chat="")],
            [
                InlineKeyboardButton(text="📥 تاریخچه", callback_data="hist:p:0"),
                InlineKeyboardButton(text="📖 راهنما", callback_data="help"),
            ],
            [InlineKeyboardButton(text="📤 معرفی به دوستان", switch_inline_query="")],
        ]
    )


def card_text(v: yt.Video) -> str:
    views = fmt_views(v.views)
    info = []
    if v.channel:
        info.append(f"📺 {esc(v.channel)}")
    line2 = "  •  ".join(x for x in (f"⏱ {fmt_duration(v.duration)}" if v.duration else "", f"👁 {views}" if views else "") if x)
    if line2:
        info.append(line2)
    body = "\n".join(info)
    return f"🎬 <b>{esc(v.title)}</b>\n{SEP}\n{body}\n{SEP}\n👇 فرمت و کیفیت رو انتخاب کن"


def quality_kb(v: yt.Video) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    abr = yt.choose_abr(v.duration, LIMIT)
    if abr:
        est = fmt_size((v.duration or 0) * abr * 125)
        label = f"🎵 MP3 • {abr}kbps" + (f" • ~{est}" if est else "")
    else:
        label = "🎵 MP3 ⚠️ (خیلی طولانی)"
    rows.append([InlineKeyboardButton(text="── 🎧 صدا ──", callback_data="noop")])
    rows.append([InlineKeyboardButton(text=label, callback_data=f"dl:a:{v.id}:0")])

    rows.append([InlineKeyboardButton(text="── 🎬 ویدیو ──", callback_data="noop")])
    row: list[InlineKeyboardButton] = []
    for h, size in v.heights:
        big = size is not None and size > LIMIT
        text = f"{'🗜' if big else '🎬'} {h}p" + (f" • {fmt_size(size)}" if size else "")
        row.append(InlineKeyboardButton(text=text, callback_data=f"dl:v:{v.id}:{h}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    rows.append(
        [
            InlineKeyboardButton(text="🖼 کاور", callback_data=f"th:{v.id}"),
            InlineKeyboardButton(text="🔗 یوتیوب", url=f"https://youtu.be/{v.id}"),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text="⚡️ جستجوی لحظه‌ای", switch_inline_query_current_chat=""),
            InlineKeyboardButton(text="🏠 منو", callback_data="home"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def error_text(e: Exception) -> str:
    s = str(e).lower()
    if "private" in s:
        return "🔒 این ویدیو خصوصیه و قابل دانلود نیست."
    if "confirm your age" in s or "age-restricted" in s or "age restricted" in s:
        return "🔞 این ویدیو محدودیت سنی داره و بدون کوکی قابل دانلود نیست."
    if "not a bot" in s or "sign in" in s:
        return "🤖 یوتیوب موقتاً درخواست رو رد کرد. چند دقیقه بعد دوباره امتحان کن."
    if "unavailable" in s or "removed" in s or "copyright" in s or "blocked" in s:
        return "🚫 این ویدیو در دسترس نیست (حذف شده یا محدود به منطقه‌ای)."
    if "live" in s:
        return "🔴 پخش زنده پشتیبانی نمی‌شه."
    if "too large" in s:
        return f"⚠️ حجم فایل از حد مجاز تلگرام ({config.MAX_FILE_MB}MB) بیشتره. کیفیت پایین‌تر رو امتحان کن."
    return "❌ دانلود ناموفق بود. چند دقیقه بعد دوباره امتحان کن."


def _history_label(kind: str, quality: int) -> str:
    if kind == "a":
        return "MP3"
    return f"MP4 {quality}p"


def _format_ts(ts: int) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    except Exception:
        return str(ts)


def _history_text_and_kb(user_id: int, page: int) -> tuple[str, InlineKeyboardMarkup]:
    total = db.count_history(user_id)
    total_pages = max(1, (total + HISTORY_PAGE_SIZE - 1) // HISTORY_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    offset = page * HISTORY_PAGE_SIZE
    rows = db.get_history_page(user_id, HISTORY_PAGE_SIZE, offset)

    if not rows:
        text = "📥 <b>تاریخچه دانلودها</b>\n\nهنوز دانلود موفقی ثبت نشده."
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="⚡️ جستجوی لحظه‌ای", switch_inline_query_current_chat="")],
                [InlineKeyboardButton(text="🏠 منوی اصلی", callback_data="home")],
            ]
        )
        return text, kb

    lines = [f"📥 <b>تاریخچه دانلودها</b> (صفحه {page + 1}/{total_pages})", ""]
    item_buttons: list[list[InlineKeyboardButton]] = []
    for i, (_hid, video_id, title, kind, quality, source, created_at) in enumerate(rows, start=offset + 1):
        safe_title = esc((title or "بدون عنوان")[:60])
        label = _history_label(kind, int(quality))
        when = _format_ts(int(created_at))
        src = "کش" if source == "cache" else "دانلود"
        lines.append(f"{i}. <b>{safe_title}</b>\n   {label} • {src} • {when}")
        item_buttons.append(
            [InlineKeyboardButton(text=f"⬇️ دانلود مجدد ({label})", callback_data=f"dl:{kind}:{video_id}:{int(quality)}")]
        )

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️ قبلی", callback_data=f"hist:p:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="بعدی ➡️", callback_data=f"hist:p:{page + 1}"))

    kb_rows = item_buttons + [nav, [InlineKeyboardButton(text="⚡️ جستجوی لحظه‌ای", switch_inline_query_current_chat=""), InlineKeyboardButton(text="🏠 منو", callback_data="home")]]
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb_rows)


# ───────────────────────── commands ─────────────────────────
@router.message(CommandStart())
async def cmd_start(msg: Message, command: CommandObject) -> None:
    db.touch_user(msg.from_user.id, msg.from_user.username)
    arg = command.args or ""
    if re.fullmatch(r"v_[A-Za-z0-9_-]{11}", arg):
        await show_video(msg, arg[2:])
        return
    await msg.answer(welcome_text(msg.from_user.first_name), reply_markup=start_kb())
    # clear the old persistent keyboard (if the user still has it)
    try:
        tmp = await msg.answer("⏳", reply_markup=ReplyKeyboardRemove())
        await tmp.delete()
    except TelegramAPIError:
        pass


HELP_TEXT = (
    "📖 <b>راهنما</b>\n"
    f"{SEP}\n"
    "🔗 لینک ویدیوی یوتیوب (watch / shorts / youtu.be) بفرست\n"
    "🔎 یا اسم ویدیو/آهنگ رو بنویس تا نتایج رو ببینی\n"
    "⚡️ دکمه «جستجوی لحظه‌ای» رو بزن؛ هر چی تایپ کنی همون لحظه نتیجه میاد\n"
    f"🌐 تو هر چتی هم می‌تونی بنویسی <code>@{{bot}} عبارت</code>\n"
    f"{SEP}\n"
    f"📦 حداکثر حجم فایل: {config.MAX_FILE_MB}MB (کیفیت‌های بزرگ‌تر علامت 🗜 دارن و فشرده می‌شن)\n"
    "⚡️ ویدیوهایی که قبلاً دانلود شدن، فوری ارسال می‌شن"
)


@router.message(Command("help"))
@router.message(F.chat.type == "private", F.text == BTN_HELP)
async def cmd_help(msg: Message) -> None:
    await msg.answer(HELP_TEXT.replace("{bot}", BOT_USERNAME), reply_markup=start_kb())


@router.message(Command("menu"))
async def cmd_menu(msg: Message) -> None:
    await msg.answer(welcome_text(msg.from_user.first_name), reply_markup=start_kb())


@router.message(Command("search"))
async def cmd_search(msg: Message) -> None:
    await msg.answer(
        "🔎 <b>جستجو</b>\n"
        f"{SEP}\n"
        "اسم ویدیو یا آهنگ رو همین‌جا بنویس،\n"
        "یا با دکمه زیر جستجوی لحظه‌ای رو باز کن تا نتایج همزمان با تایپ نشون داده بشن ⚡️",
        reply_markup=instant_search_kb(),
    )


@router.message(Command("history"))
@router.message(F.chat.type == "private", F.text == BTN_HISTORY)
async def cmd_history(msg: Message) -> None:
    db.touch_user(msg.from_user.id, msg.from_user.username)
    text, kb = _history_text_and_kb(msg.from_user.id, 0)
    await msg.answer(text, reply_markup=kb)


@router.message(F.chat.type == "private", F.text == BTN_SHARE)
async def cmd_share(msg: Message) -> None:
    await msg.answer(
        "📤 <b>معرفی به دوستان</b>\n\nروی دکمه بزن و یه چت انتخاب کن 👇",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="📤 انتخاب چت", switch_inline_query="")]]
        ),
    )


@router.message(Command("stats"))
async def cmd_stats(msg: Message) -> None:
    if msg.from_user.id not in config.ADMIN_IDS:
        return
    s = db.stats()
    await msg.answer(
        "📊 <b>آمار</b>\n"
        f"👥 کاربران: {s['users']}\n"
        f"🟢 فعال ۲۴ ساعت اخیر: {s['active_24h']}\n"
        f"⬇️ دانلودها: {s['downloads']}\n"
        f"⚡️ فایل‌های کش‌شده: {s['cached']}"
    )


# ───────────────────────── text / search ─────────────────────────
@router.message(F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def on_text(msg: Message) -> None:
    db.touch_user(msg.from_user.id, msg.from_user.username)
    text = msg.text.strip()

    vid = yt.extract_video_id(text)
    if vid:
        await show_video(msg, vid)
        return
    if re.match(r"https?://", text):
        await msg.answer("فعلاً فقط لینک‌های یوتیوب پشتیبانی می‌شن 🙏")
        return

    wait = await msg.answer("🔎 در حال جستجو…")
    try:
        results = await yt.search(text, 8)
    except Exception as e:  # noqa: BLE001
        log.exception("search failed")
        await wait.edit_text(error_text(e))
        return
    if not results:
        await wait.edit_text("چیزی پیدا نشد 😕 عبارت دیگه‌ای امتحان کن.")
        return

    results = results[: len(NUMS)]
    lines = [f"🔎 نتایج «{esc(text[:60])}»", SEP]
    for n, r in zip(NUMS, results):
        meta = "  •  ".join(
            x for x in (
                f"📺 {esc(r.channel[:30])}" if r.channel else "",
                f"⏱ {fmt_duration(r.duration)}" if r.duration else "",
                f"👁 {fmt_views(r.views)}" if r.views else "",
            ) if x
        )
        lines.append(f"{n} <b>{esc(r.title[:70])}</b>" + (f"\n      {meta}" if meta else ""))
    lines += [SEP, "👇 شماره ویدیو رو انتخاب کن"]

    num_buttons = [
        InlineKeyboardButton(text=n, callback_data=f"v:{r.id}") for n, r in zip(NUMS, results)
    ]
    rows = [num_buttons[i : i + 4] for i in range(0, len(num_buttons), 4)]
    rows.append(
        [
            InlineKeyboardButton(text="⚡️ جستجوی لحظه‌ای", switch_inline_query_current_chat=text[:60]),
            InlineKeyboardButton(text="🏠 منو", callback_data="home"),
        ]
    )
    await wait.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def show_video(msg: Message, vid: str) -> None:
    wait = await msg.answer("⏳ در حال دریافت اطلاعات…")
    try:
        v = await yt.get_info(vid)
    except Exception as e:  # noqa: BLE001
        log.exception("info failed")
        await wait.edit_text(error_text(e))
        return
    kb, caption = quality_kb(v), card_text(v)
    try:
        await msg.answer_photo(f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", caption=caption, reply_markup=kb)
        await wait.delete()
    except TelegramAPIError:
        await wait.edit_text(caption, reply_markup=kb)


@router.callback_query(F.data.startswith("v:"))
async def cb_pick(cb: CallbackQuery) -> None:
    await cb.answer()
    if cb.message:
        await show_video(cb.message, cb.data[2:])


@router.callback_query(F.data.startswith("th:"))
async def cb_thumb(cb: CallbackQuery, bot: Bot) -> None:
    await cb.answer()
    if not cb.message:
        return
    vid = cb.data[3:]
    for name in ("maxresdefault", "hqdefault"):
        data = await yt.fetch_bytes(f"https://i.ytimg.com/vi/{vid}/{name}.jpg")
        if data and len(data) > 2000:
            await bot.send_photo(cb.message.chat.id, BufferedInputFile(data, f"{vid}.jpg"), caption="🖼 کاور")
            return
    await cb.message.answer("کاور پیدا نشد 😕")


@router.callback_query(F.data == "noop")
async def cb_noop(cb: CallbackQuery) -> None:
    await cb.answer()


@router.callback_query(F.data == "home")
async def cb_home(cb: CallbackQuery) -> None:
    await cb.answer()
    if not cb.message:
        return
    text = welcome_text(cb.from_user.first_name)
    try:
        await cb.message.edit_text(text, reply_markup=start_kb())
    except TelegramAPIError:
        await cb.message.answer(text, reply_markup=start_kb())


@router.callback_query(F.data == "help")
async def cb_help(cb: CallbackQuery) -> None:
    await cb.answer()
    if not cb.message:
        return
    text = HELP_TEXT.replace("{bot}", BOT_USERNAME)
    try:
        await cb.message.edit_text(text, reply_markup=instant_search_kb(extra_home=True))
    except TelegramAPIError:
        await cb.message.answer(text, reply_markup=instant_search_kb(extra_home=True))


@router.callback_query(F.data.startswith("hist:p:"))
async def cb_history(cb: CallbackQuery) -> None:
    await cb.answer()
    if not cb.message:
        return
    try:
        page = int(cb.data.rsplit(":", 1)[-1])
    except ValueError:
        page = 0
    text, kb = _history_text_and_kb(cb.from_user.id, page)
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramAPIError:
        await cb.message.answer(text, reply_markup=kb)


# ───────────────────────── download flow ─────────────────────────
async def _progress_loop(status: Message, title: str, state: dict) -> None:
    last = None
    while True:
        await asyncio.sleep(2.5)
        stage = state["stage"]
        if stage == "download":
            body = f"⬇️ در حال دانلود…\n{bar(state['pct'])} {state['pct']:.0f}%"
        elif stage == "process":
            body = "⚙️ در حال پردازش و تبدیل…"
        elif stage == "compress":
            body = f"🗜 حجم زیاده؛ در حال فشرده‌سازی…\n{bar(state['pct'])} {state['pct']:.0f}%"
        else:
            body = "📤 در حال ارسال به تلگرام…"
        text = f"<b>{esc(title[:80])}</b>\n\n{body}"
        if text != last:
            try:
                await status.edit_text(text)
                last = text
            except TelegramAPIError:
                pass


def _caption(title: str, kind: str, quality: int) -> str:
    icon = "🎵" if kind == "a" else "🎬"
    q = "" if kind == "a" else f" • {quality}p"
    return f"{icon} <b>{esc(title)}</b>{q}\n\n🤖 @{BOT_USERNAME}"


async def _send_cached(bot: Bot, chat_id: int, hit: tuple, kind: str, quality: int) -> bool:
    file_id, ftype, title = hit
    try:
        if ftype == "audio":
            await bot.send_audio(chat_id, file_id, caption=_caption(title, kind, quality))
        else:
            await bot.send_video(chat_id, file_id, caption=_caption(title, kind, quality))
        return True
    except TelegramAPIError:
        log.warning("cached file_id failed, re-downloading")
        return False


async def _send_file(bot: Bot, chat_id: int, v: yt.Video, kind: str, quality: int, res: yt.Result) -> tuple[str, str]:
    caption = _caption(v.title, kind, quality)
    if kind == "a":
        data = await yt.fetch_bytes(f"https://i.ytimg.com/vi/{v.id}/mqdefault.jpg")
        thumb = BufferedInputFile(data, "thumb.jpg") if data else None
        m = await bot.send_audio(
            chat_id,
            FSInputFile(res.path, filename=safe_filename(v.title, "mp3")),
            caption=caption,
            title=v.title[:64],
            performer=(v.channel.replace(" - Topic", "") or None),
            duration=res.duration,
            thumbnail=thumb,
            request_timeout=600,
        )
        return m.audio.file_id, "audio"
    m = await bot.send_video(
        chat_id,
        FSInputFile(res.path, filename=safe_filename(v.title, "mp4")),
        caption=caption,
        duration=res.duration,
        width=res.width,
        height=res.height,
        supports_streaming=True,
        request_timeout=600,
    )
    return m.video.file_id, "video"


async def _do_download(bot: Bot, chat_id: int, user_id: int, v: yt.Video, kind: str, quality: int) -> None:
    status = await bot.send_message(chat_id, f"<b>{esc(v.title[:80])}</b>\n\n⏳ در صف…")
    progress: asyncio.Task | None = None
    workdir: str | None = None
    try:
        async with _sem:
            state = {"pct": 0.0, "stage": "download"}
            progress = asyncio.create_task(_progress_loop(status, v.title, state))
            workdir = tempfile.mkdtemp(dir=config.DOWNLOAD_DIR)
            abr = yt.choose_abr(v.duration, LIMIT) or 64
            res = await asyncio.to_thread(yt.download, v.id, kind, quality, workdir, state, abr)

            size = res.path.stat().st_size
            if kind == "v" and size > LIMIT:
                res.path = await asyncio.to_thread(yt.compress, res.path, res.duration or v.duration, LIMIT, state)
                size = res.path.stat().st_size
            if size > LIMIT:
                await bot.send_message(
                    chat_id,
                    f"⚠️ حجم فایل ({fmt_size(size)}) از حد مجاز ({config.MAX_FILE_MB}MB) بیشتره. "
                    "کیفیت پایین‌تر رو امتحان کن.",
                )
                return

            state["stage"] = "upload"
            file_id, ftype = await _send_file(bot, chat_id, v, kind, quality, res)
            db.add_history(user_id, v.id, v.title, kind, quality, "fresh")
            db.set_cached(v.id, kind, quality, file_id, ftype, v.title)
            db.add_download(user_id)
    except Exception as e:  # noqa: BLE001
        log.exception("download failed for %s", v.id)
        await bot.send_message(chat_id, error_text(e))
    finally:
        if progress:
            progress.cancel()
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
        try:
            await status.delete()
        except TelegramAPIError:
            pass


@router.callback_query(F.data.startswith("dl:"))
async def cb_download(cb: CallbackQuery, bot: Bot) -> None:
    if cb.message is None:
        await cb.answer()
        return
    _, kind, vid, q = cb.data.split(":")
    quality = int(q)
    chat_id, uid = cb.message.chat.id, cb.from_user.id
    db.touch_user(uid, cb.from_user.username)
    answered = False

    async def warn(text: str) -> None:
        if answered:
            await bot.send_message(chat_id, text)
        else:
            await cb.answer(text, show_alert=True)

    # 1) instant resend from file_id cache
    hit = db.get_cached(vid, kind, quality)
    if hit:
        await cb.answer("⚡️ ارسال فوری")
        answered = True
        if await _send_cached(bot, chat_id, hit, kind, quality):
            db.add_history(uid, vid, hit[2], kind, quality, "cache")
            db.add_download(uid)
            return

    # 2) one active download per user
    if uid in _active:
        await warn("یه دانلود در جریان داری، چند لحظه صبر کن ⏳")
        return

    try:
        v = await yt.get_info(vid)
    except Exception as e:  # noqa: BLE001
        log.exception("info failed")
        await warn(error_text(e))
        return

    # 3) size guards
    if kind == "a":
        if yt.choose_abr(v.duration, LIMIT) is None:
            await warn("این ویدیو برای MP3 خیلی طولانیه و از حد مجاز تلگرام بیشتر می‌شه.")
            return
    else:
        size = dict(v.heights).get(quality)
        if size and size > LIMIT:
            if yt.compress_bitrate(v.duration, LIMIT) is None or size > yt.MAX_COMPRESS_SOURCE_MB * 1024 * 1024:
                await warn("این ویدیو برای فشرده‌سازی خیلی طولانی/بزرگه. کیفیت پایین‌تر رو بزن.")
                return

    if not answered:
        await cb.answer("✅ شروع شد")
    _active.add(uid)
    try:
        await _do_download(bot, chat_id, uid, v, kind, quality)
    finally:
        _active.discard(uid)


# ───────────────────────── inline mode ─────────────────────────
def _article(v: yt.Video) -> InlineQueryResultArticle:
    views = fmt_views(v.views)
    desc = " • ".join(x for x in (v.channel, fmt_duration(v.duration), f"👁 {views}" if views else "") if x)
    return InlineQueryResultArticle(
        id=v.id,
        title=v.title[:100],
        description=desc,
        thumbnail_url=f"https://i.ytimg.com/vi/{v.id}/mqdefault.jpg",
        thumbnail_width=320,
        thumbnail_height=180,
        input_message_content=InputTextMessageContent(
            message_text=f"🎬 <b>{esc(v.title)}</b>\n{esc(v.channel)}\nhttps://youtu.be/{v.id}",
        ),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="⬇️ دانلود MP3 / ویدیو",
                        url=f"https://t.me/{BOT_USERNAME}?start=v_{v.id}",
                    )
                ]
            ]
        ),
    )


@router.inline_query()
async def on_inline(q: InlineQuery) -> None:
    text = (q.query or "").strip()
    uid = q.from_user.id
    token = time.monotonic_ns()
    _inline_token[uid] = token
    button = InlineQueryResultsButton(text="🤖 باز کردن ربات", start_parameter="start")

    if len(text) < 2:
        await q.answer([], button=button, cache_time=1, is_personal=True)
        return

    # debounce: if the user typed another character meanwhile, skip this query
    await asyncio.sleep(0.45)
    if _inline_token.get(uid) != token:
        return

    try:
        vid = yt.extract_video_id(text)
        videos = [await yt.get_info(vid)] if vid else await yt.search(text, 20)
    except Exception:  # noqa: BLE001
        log.exception("inline search failed")
        await q.answer([], button=button, cache_time=1, is_personal=True)
        return

    await q.answer([_article(v) for v in videos], button=button, cache_time=300, is_personal=False)