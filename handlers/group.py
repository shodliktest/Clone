"""👥 GURUH REJIMI — faqat Quiz Poll (Telegram native poll)
================================================================
POLL USULI:   group_start_<tid>  → Telegram native poll

Guruhda INLINE (tugmali) rejim olib tashlangan. Eski xabarlardagi inline tugma/havolalar
(group_inline_, ginline_, "inline" rejimi) xatosiz ishlashi uchun Poll rejimiga yo'naltiriladi.

  - "📊 Quiz Poll"          → start_poll_ (private) yoki group_start_ (guruh)
  - "👥 Guruhda Poll Test"  → startgroup=gpoll_<tid>

Natijalar:
  - Poll usuli: PollAnswer orqali kim qaysi variantni bosganini bilamiz
  - Inline usuli: callback_query orqali
  - Ikkalasida ham: calculate_score → save_result → rasm leaderboard
"""
import asyncio
import html
import logging
import re
import time
from typing import Dict, Optional

from utils.poll_safe import sanitize_poll, sanitize_explanation
from utils.display_name import user_display_name, clean_text, has_letters, FALLBACK

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery, PollAnswer,
    InlineKeyboardButton, InlineKeyboardMarkup, ChatMemberUpdated
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from utils.ram_cache import get_test_by_id, is_test_paused, is_protect_content
from utils.db import get_test_full, save_result
from utils.scoring import calculate_score

log    = logging.getLogger(__name__)

def _shuffle_options(qs):
    """Variantlarni aralashtiradi, label qayta tartiblanadi (A B C D o'z joyida)."""
    import re as _re, random
    LABELS = ["A","B","C","D","E","F","G","H"]
    def strip_lbl(o):
        return _re.sub(r"^[A-Ha-h]\s*[).:]\s*", "", str(o)).strip()
    for q in qs:
        if q.get("type") not in ("multiple_choice", "multiple", "multi_select"):
            continue
        opts = q.get("options", [])
        if len(opts) < 2:
            continue
        pure     = [strip_lbl(o) for o in opts]
        corr_val = q.get("correct")
        if isinstance(corr_val, int) and 0 <= corr_val < len(pure):
            corr_text = pure[corr_val]
        elif isinstance(corr_val, str):
            corr_text = strip_lbl(corr_val)
        else:
            corr_text = None
        _cidx = q.get("correct_index")
        if isinstance(_cidx, int) and 0 <= _cidx < len(pure):
            corr_text = pure[_cidx]
        random.shuffle(pure)
        q["options"] = [f"{LABELS[i]}) {t}" for i, t in enumerate(pure)]
        if corr_text is not None:
            new_idx = next((i for i,t in enumerate(pure) if t == corr_text), 0)
            q["correct"] = f"{LABELS[new_idx]}) {corr_text}"
            q["correct_index"] = new_idx



from utils.quiz_model import strip_label as _strip_label_fn

router = Router()

LETTERS      = ["A","B","C","D","E","F","G","H","I","J"]
COUNT_EMOJIS = ["3️⃣", "2️⃣", "1️⃣", "🎯"]

# ─── Sessiyalar ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━────
# Poll sessiyasi: {chat_id: {...}}
_group_sessions: Dict[int, dict] = {}

# Inline sessiyasi: {chat_id: {...}}
_inline_sessions: Dict[int, dict] = {}

# Lobby (tayyorgarlik): {chat_id: {...}} — test "Tayyorman" bosilishini kutadi
_lobby_sessions: Dict[int, dict] = {}
LOBBY_TIMEOUT_SEC      = 600   # shu vaqt ichida boshlanmasa lobby yopiladi
LOBBY_EDIT_MIN_SEC     = 2.0   # lobby xabarini tahrirlash orasidagi minimal vaqt
LOBBY_MIN_READY        = 2     # shuncha kishi "Tayyorman" bossa test avtomatik boshlanadi
LOBBY_START_DELAY_SEC  = 10    # kamida LOBBY_MIN_READY yig'ilgach, boshlanishgacha kutish (kechikkanlar ulgursin)

# ─── Bitta guruhda bir vaqtda faqat BITTA faol test ━━━━━━━━━━━━━━
# _starting — test boshlanish jarayonidagi chatlar (ikki kishi bir vaqtda
# bosganda ikkala test ham ochilib ketmasligi uchun, race-condition himoyasi)
_starting: set = set()
_busy_warn_ts: Dict[int, float] = {}   # ogohlantirish spami oldini olish

STOP_HINT = (
    "⏹ To'xtatish uchun guruhda <code>/quiz_stop</code> deb yozing "
    "(faqat testni boshlagan odam yoki guruh admini)."
)


def _active_session(chat_id: int):
    """('poll'|'inline'|'lobby', session) yoki (None, None)"""
    if chat_id in _group_sessions:
        return "poll", _group_sessions[chat_id]
    if chat_id in _inline_sessions:
        return "inline", _inline_sessions[chat_id]
    if chat_id in _lobby_sessions:
        return "lobby", _lobby_sessions[chat_id]
    return None, None


def _is_busy(chat_id: int) -> bool:
    return (chat_id in _group_sessions
            or chat_id in _inline_sessions
            or chat_id in _lobby_sessions
            or chat_id in _starting)


async def _warn_busy(bot, chat_id: int, callback: CallbackQuery = None):
    """Guruhda faol test bor — yangisini boshlab bo'lmaydi. Variantlar ko'rsatiladi."""
    import time, html
    if callback is not None:
        try:
            await callback.answer(
                "⚠️ Guruhda test ketmoqda! Avval uni to'xtating yoki tugashini kuting.",
                show_alert=True)
        except Exception:
            pass

    now = time.time()
    if now - _busy_warn_ts.get(chat_id, 0) < 10:
        return                      # guruhni spam qilmaymiz
    _busy_warn_ts[chat_id] = now

    kind, session = _active_session(chat_id)
    markup = None
    if session is None:
        text = "⏳ <b>Test hozirgina boshlanmoqda...</b>\nBir necha soniya kuting."
    elif kind == "lobby":
        title = html.escape(str((session.get("test") or {}).get("title", "Test")))
        text = (
            f"⏳ <b>Guruhda test tayyorlanmoqda!</b>\n\n"
            f"📝 <b>{title}</b>\n\n"
            f"Yangi test boshlash uchun avval joriy lobbyni yoping yoki "
            f"test boshlanguncha kuting.\n\n"
            f"{STOP_HINT}"
        )
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="❌ Lobbyni bekor qilish",
                                   callback_data=f"gl_cancel_{chat_id}"))
        markup = b.as_markup()
    else:
        title = html.escape(str((session.get("test") or {}).get("title", "Test")))
        host  = session.get("host_id")
        mode  = "Poll" if kind == "poll" else "Inline"
        total = len(session.get("questions", []))
        text = (
            f"⚠️ <b>Guruhda allaqachon faol test ketmoqda!</b>\n\n"
            f"📝 <b>{title}</b> ({mode}, {total} ta savol)\n"
            f"👤 Boshlovchi: <a href=\"tg://user?id={host}\">profil</a>\n\n"
            f"Yangi test boshlash uchun avval:\n"
            f"• ⏹ joriy testni to'xtating, yoki\n"
            f"• ⏳ uning yakunlanishini kuting.\n\n"
            f"{STOP_HINT}"
        )
        b = InlineKeyboardBuilder()
        stop_cb = f"gstop_{host}" if kind == "poll" else f"gi_stop_{host}"
        b.row(InlineKeyboardButton(text="⏹ Testni to'xtatish", callback_data=stop_cb))
        b.row(InlineKeyboardButton(text="⏳ Yakunlanishini kutaman", callback_data="gwait"))
        markup = b.as_markup()
    try:
        await bot.send_message(chat_id, text, reply_markup=markup,
                               protect_content=is_protect_content())
    except Exception as e:
        log.warning("busy ogohlantirish yuborilmadi: %s", e)


_join_dm_ts: Dict[int, float] = {}


def cleanup_group_caches() -> int:
    """Throttle lug'atlari (uid / chat bo'yicha) — 1 soatdan eskilari o'chiriladi."""
    import time
    now = time.time()
    n = 0
    for d in (_join_dm_ts, _busy_warn_ts):
        for k in [k for k, ts in d.items() if now - ts > 3600]:
            d.pop(k, None)
            n += 1
    return n


POPUP_TEXT = ("🔒 Avval majburiy obunaga a'zo bo'ling!\n"
              "Botga o'tib /start bosing — havolalar yuboriladi.")


async def _deny_not_joined(bot, uid: int, chat_id: int = None, callback: CallbackQuery = None,
                           name: str = "", notify_group: bool = False):
    """Faqat SHAXSIY chat poll testi ishlatadi: obunasiz foydalanuvchiga shaxsiy xabar
    (10 daqiqada bir marta). Guruhda majburiy obuna tekshirilmaydi."""
    import time
    from utils.force_join import check_user_joined, send_join_request
    if callback is not None:
        try:
            await callback.answer(POPUP_TEXT, show_alert=True)
        except Exception:
            pass
    now = time.time()
    if now - _join_dm_ts.get(uid, 0) < 600:
        return
    _join_dm_ts[uid] = now
    try:
        not_joined = await check_user_joined(bot, uid, use_cache=False)
        if not_joined:
            await send_join_request(uid, not_joined, bot)
    except Exception as e:
        log.debug("join DM yuborilmadi uid=%s: %s", uid, e)


READY_START_PARAM = "tayyor"          # t.me/<bot>?start=tayyor  → oddiy salomlashuv (handlers/start.py)


async def _bot_started(bot, uid: int) -> bool:
    """Foydalanuvchi botga /start bosganmi (bot unga shaxsiy yoza oladimi).

    Avval bot bazasi (RAM kesh); topilmasa Telegramdan so'raymiz: start bosmagan yoki botni
    bloklagan odamga send_chat_action 403/'chat not found' beradi. Kutilmagan xatoda
    odamni bloklab qo'ymaymiz (True)."""
    try:
        from utils import ram_cache as ram
        if ram.get_user(uid):
            return True
    except Exception:
        pass
    try:
        await bot.send_chat_action(uid, "typing")
        return True
    except TelegramForbiddenError:
        return False
    except TelegramBadRequest as e:
        return "chat not found" not in str(e).lower()
    except Exception as e:
        log.debug("bot start tekshiruvi uid=%s: %s", uid, e)
        return True


def _join_popup(not_joined: list) -> str:
    """Telegram alert limiti — 200 belgi."""
    def _t(ch):
        t = str(ch.get("title") or "kanal")
        return t if len(t) <= 22 else t[:21] + "…"
    names = ", ".join(_t(c) for c in not_joined[:3])
    if len(not_joined) > 3:
        names += f" +{len(not_joined) - 3}"
    text = (f"🔒 Majburiy obuna! Siz a'zo emassiz: {names}.\n"
            f"Botga yuborilgan xabardagi tugmalar orqali a'zo bo'ling, so'ng «Tayyorman» ni qayta bosing.")
    return text if len(text) <= 200 else text[:199] + "…"


async def _ready_gate(callback: CallbackQuery) -> bool:
    """«✋ Tayyorman» uchun shartlar: (1) botga /start bosgan, (2) majburiy obunaga a'zo.
    False — foydalanuvchiga FAQAT o'ziga ko'rinadigan oyna (alert/havola) ko'rsatildi."""
    bot, user = callback.bot, callback.from_user

    # 1) Botga start bosmagan: tugma o'rniga botni ochuvchi havola (faqat shu odamga)
    if not await _bot_started(bot, user.id):
        try:
            uname = (await bot.me()).username
            await callback.answer("🤖 Avval botga o'tib /start bosing, so'ng guruhga qaytib «Tayyorman» ni bosing.",
                                  url=f"https://t.me/{uname}?start={READY_START_PARAM}")
        except Exception as e:
            log.debug("start havolasi yuborilmadi: %s", e)
            try:
                await callback.answer("🤖 Avval botga o'tib /start bosing, so'ng guruhga qaytib «Tayyorman» ni bosing.",
                                      show_alert=True)
            except Exception:
                pass
        return False

    # 2) Majburiy obuna: guruhda oyna (alert) + shaxsiy chatga havolalar
    try:
        from utils.force_join import user_allowed, check_user_joined, send_join_request
        if not await user_allowed(bot, user.id):
            not_joined = await check_user_joined(bot, user.id, use_cache=False)
            if not_joined:
                try:
                    await callback.answer(_join_popup(not_joined), show_alert=True)
                except Exception:
                    pass
                now = time.time()
                if now - _join_dm_ts.get(user.id, 0) > 30:          # DM spamga aylanmasin
                    _join_dm_ts[user.id] = now
                    await send_join_request(user.id, not_joined, bot)
                return False
    except Exception as e:
        log.warning("Tayyorman: majburiy obuna tekshiruvi ishlamadi uid=%s: %s", user.id, e)
    return True


async def _guarded_callback_start(callback: CallbackQuery, impl):
    """Guruh tugmasi orqali test boshlashda: band bo'lsa ogohlantiradi, bo'lmasa joyni band qiladi."""
    msg = callback.message
    if msg is not None and msg.chat.type in ("group", "supergroup"):
        chat_id = msg.chat.id
        if _is_busy(chat_id):
            return await _warn_busy(callback.bot, chat_id, callback)
        _starting.add(chat_id)       # tekshiruv va band qilish orasida await yo'q
        try:
            return await impl(callback)
        finally:
            _starting.discard(chat_id)
    return await impl(callback)


@router.callback_query(F.data == "gwait")
async def group_wait(callback: CallbackQuery):
    await callback.answer(
        "⏳ Yaxshi, test tugashini kuting.\n"
        "Shoshilinch bo'lsa — boshlovchi yoki admin /quiz_stop yozadi.",
        show_alert=True)


# ══════════════════════════════════════════════════════════════
# POLL ANSWER ROUTING (poll_router.py dan chaqiriladi)
# ══════════════════════════════════════════════════════════════

async def route_poll_answer(poll_answer: PollAnswer) -> bool:
    poll_id     = poll_answer.poll_id
    target_chat = None
    for chat_id, session in _group_sessions.items():
        if poll_id in session.get("poll_map", {}):
            target_chat = chat_id
            break
    if target_chat is None:
        return False
    if not poll_answer.option_ids:
        return True
    session = _group_sessions[target_chat]
    uid_str = str(poll_answer.user.id)
    q_idx   = session["poll_map"][poll_id]
    if uid_str not in session["answers"]:
        session["answers"][uid_str] = {}
    session["names"][uid_str] = user_display_name(poll_answer.user)
    opt_idx = poll_answer.option_ids[0]
    q = session["questions"][q_idx] if q_idx < len(session["questions"]) else {}
    if q.get("type") == "true_false":
        letter = "Ha" if opt_idx == 0 else "Yo'q"
    else:
        letter = LETTERS[opt_idx] if opt_idx < len(LETTERS) else str(opt_idx)
    session["answers"][uid_str][str(q_idx)] = letter
    return True


# ══════════════════════════════════════════════════════════════
# YORDAMCHI: TEST YUKLASH
# ══════════════════════════════════════════════════════════════

async def _load_test(bot, chat_id: int, tid: str) -> Optional[dict]:
    """Test RAMdan yoki TGdan yuklanadi."""
    test = get_test_by_id(tid)
    if not test or not test.get("questions"):
        try:
            wm = await bot.send_message(chat_id, "⏳ <b>Test yuklanmoqda...</b>", protect_content=is_protect_content())
        except Exception:
            wm = None
        test = await get_test_full(tid)
        if wm:
            try: await wm.delete()
            except: pass
    return test or None


# ══════════════════════════════════════════════════════════════
# POLL USULI
# ══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("group_start_"))
async def group_start_poll(callback: CallbackQuery):
    await _guarded_callback_start(callback, _group_start_poll_impl)


async def _group_start_poll_impl(callback: CallbackQuery):
    await callback.answer()
    tid = callback.data.split("_", 2)[2]      # group_start_<tid> va eski group_inline_<tid> uchun
    uid = callback.from_user.id

    # Inline message dan kelganda callback.message = None
    if callback.message is None:
        return await callback.answer(
            "⚠️ Bu tugma faqat guruhda ishlaydi!\n"
            "Testni guruhga yuboring va o'sha yerda bosing.",
            show_alert=True
        )

    chat    = callback.message.chat
    chat_id = chat.id

    if chat.type not in ("group","supergroup"):
        return await callback.answer(
            "⚠️ Bu tugma faqat guruhda ishlaydi!\n"
            "Testni guruhga yuboring va u yerda bosing.",
            show_alert=True
        )

    # Test darhol boshlanmaydi — avval "✋ Tayyorman" lobbisi ochiladi
    if await _open_lobby(callback.bot, chat_id, uid, tid):
        await _delete_quiet(callback.bot, chat_id, callback.message.message_id)


async def _run_group_polls(bot, chat_id: int, tid: str, qs: list, poll_time: int):
    for i, q in enumerate(qs):
        if chat_id not in _group_sessions:
            return
        session = _group_sessions[chat_id]
        qtype   = q.get("type","multiple_choice")
        opts    = q.get("options",[])
        if qtype == "true_false":
            opts = ["Ha","Yo'q"]
        from utils.quiz_model import poll_payload
        if qtype == "true_false":
            clean_opts = ["Ha","Yo'q"]
            ci = 0 if "ha" in str(q.get("correct","")).lower() else 1
        else:
            _texts, _ci = poll_payload(q)
            clean_opts = [t[:100] for t in _texts]
            ci = _ci if _ci is not None else 0
        if not clean_opts:
            continue
        ci = max(0, min(ci, len(clean_opts)-1))

        expl = q.get("explanation") or None
        if expl and expl in ("Izoh kiritilmagan.","Izoh yo'q","Izoh kiritilmagan"):
            expl = None
        if expl and len(expl) > 195:
            expl = expl[:195] + "..."

        qtxt = q.get("question", q.get("text","Savol"))
        qtxt = re.sub(r'^\[\d+/\d+\]\s*', '', qtxt).strip()

        # Savol ichidan [rasm: file_id] ni ajratib olish
        photo_id = q.get("photo") or q.get("image") or None
        if not photo_id:
            pm_match = re.match(r'^\[rasm:\s*([^\]]+)\]\s*', qtxt)
            if pm_match:
                photo_id = pm_match.group(1).strip()
                qtxt     = qtxt[pm_match.end():].strip()

        total    = len(qs)
        current  = i + 1
        hdr_poll = f"【{current}/{total}】"

        prog_msg = None

        # Rasm bo'lsa — poll oldidan yuborish
        if photo_id:
            try:
                await bot.send_photo(chat_id, photo_id, protect_content=is_protect_content())
                await asyncio.sleep(0.5)
            except Exception as e:
                log.error(f"Rasm yuborishda xato (savol {current}): {e}")

        # Savol matni uzun bo'lsa — to'liq matnni alohida xabar qilib
        # yuboramiz, poll'ga esa qisqa sarlavha ketadi. Variantlarni va
        # umumiy xavfsizlikni baribir sanitize_poll orqali o'tkazamiz,
        # so'ng savol matnini (agar bo'lingan bo'lsa) almashtiramiz.
        from utils.poll_safe import split_long_question
        full_text, poll_qtxt = split_long_question(qtxt, hdr_poll)
        if full_text:
            try:
                await bot.send_message(chat_id, full_text, protect_content=is_protect_content())
                await asyncio.sleep(0.3)
            except Exception as e:
                log.error(f"Uzun savol matnini yuborishda xato (savol {current}): {e}")

        # ── Telegram cheklovlariga moslab xavfsizlantirish ──
        question, clean_opts, ci = sanitize_poll(
            hdr_poll + qtxt, clean_opts, ci, true_false=(qtype == "true_false")
        )
        if full_text:
            question = poll_qtxt   # split_long_question'dan chiqqan, allaqachon escape qilingan qisqa sarlavha
        expl = sanitize_explanation(expl)

        try:
            _poll_kwargs = dict(
                chat_id=chat_id,
                question=question,
                options=clean_opts,
                type="quiz",
                correct_option_id=ci,
                explanation=expl,
                open_period=poll_time if poll_time > 0 else None,
                is_anonymous=False,
                allows_multiple_answers=False,
                protect_content=is_protect_content(),
            )
            pm = await bot.send_poll(**_poll_kwargs)
            if chat_id in _group_sessions:
                _group_sessions[chat_id]["poll_map"][pm.poll.id] = i
            wait = (poll_time + 2) if poll_time > 0 else 10
            await asyncio.sleep(wait)
            # Progress xabarni o'chir
            if prog_msg:
                try: await bot.delete_message(chat_id, prog_msg.message_id)
                except: pass
        except TelegramBadRequest as e:
            log.error(f"Guruh poll xato (savol {i+1}): {e}")
            if "not enough rights" in str(e).lower():
                try:
                    await bot.send_message(
                        chat_id,
                        "❌ <b>Bot poll yubora olmadi!</b>\n"
                        "Botga guruhda admin yoki poll yuborish huquqi bering."
                    ,
                        protect_content=is_protect_content())
                except: pass
                _group_sessions.pop(chat_id, None)
                return
            await asyncio.sleep(2)
        except Exception as e:
            log.error(f"Poll xato: {e}")
            await asyncio.sleep(2)

    if chat_id in _group_sessions:
        await asyncio.sleep(3)
        await _show_group_leaderboard(bot, chat_id, tid)
        _group_sessions.pop(chat_id, None)


# ══════════════════════════════════════════════════════════════
# INLINE USULI (tugmalar + countdown timer)
# ══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("group_inline_"))
async def group_start_inline(callback: CallbackQuery):
    # Inline rejim olib tashlangan — eski tugma bosilsa Poll rejimi ishga tushadi
    await _guarded_callback_start(callback, _group_start_poll_impl)


async def _group_start_inline_impl(callback: CallbackQuery):
    await callback.answer()
    tid = callback.data[13:]
    uid = callback.from_user.id

    # Inline message dan kelganda callback.message = None
    if callback.message is None:
        return await callback.answer(
            "⚠️ Bu tugma faqat guruhda ishlaydi!\n"
            "Testni guruhga yuboring va o'sha yerda bosing.",
            show_alert=True
        )

    chat    = callback.message.chat
    chat_id = chat.id

    if chat.type not in ("group","supergroup"):
        return await callback.answer(
            "⚠️ Bu tugma faqat guruhda ishlaydi!\n"
            "Testni guruhga yuboring va u yerda bosing.",
            show_alert=True
        )
    if is_test_paused(tid):
        return await callback.answer("⚠️ Bu test vaqtincha to'xtatilgan!", show_alert=True)
    if chat_id in _group_sessions:
        return await callback.answer(
            "⚠️ Guruhda poll testi ketmoqda!\nAvval uni tugating.", show_alert=True
        )
    if chat_id in _inline_sessions:
        return await callback.answer(
            "⚠️ Guruhda allaqachon test ketmoqda!\nAvval uni tugating.", show_alert=True
        )

    test = await _load_test(callback.bot, chat_id, tid)
    if not test:
        return await callback.answer("❌ Test topilmadi.", show_alert=True)

    if not await _group_test_access(tid, uid, test):
        return await callback.answer("🔐 Bu testni guruhda boshlash uchun sizga ruxsat berilmagan.", show_alert=True)

    qs = test.get("questions", [])
    if not qs:
        return await callback.answer("⚠️ Bu testda savollar yo'q!", show_alert=True)

    import random, copy
    qs = copy.deepcopy(qs)
    if test.get("shuffle_questions", True):
        random.shuffle(qs)
    _shuffle_options(qs)

    poll_time     = test.get("poll_time", 30) or 30
    passing_score = float(test.get("passing_score", 60))

    _inline_sessions[chat_id] = {
        "tid":           tid,
        "test":          test,
        "questions":     qs,
        "answers":       {},          # {uid_str: {q_idx_str: answer_letter}}
        "names":         {},          # {uid_str: full_name}
        "host_id":       uid,
        "poll_time":     poll_time,
        "passing_score": passing_score,
        "cur_q":         0,
        "q_msg_id":      None,
        "task":          None,
        "locked":        False,
    }

    try: await callback.message.delete()
    except: pass

    # Countdown
    cdown = await callback.bot.send_message(chat_id, f"📝 <b>{test.get('title')}</b>", protect_content=is_protect_content())
    for emoji in COUNT_EMOJIS:
        await asyncio.sleep(0.8)
        try: await cdown.edit_text(emoji)
        except: pass
    await asyncio.sleep(0.5)
    try: await cdown.delete()
    except: pass

    # Boshlanish xabari
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⏹ To'xtatish", callback_data=f"gi_stop_{uid}"))
    await callback.bot.send_message(
        chat_id,
        f"🚀 <b>INLINE TEST BOSHLANDI!</b>\n"
        f"📝 {test.get('title')} | {len(qs)} savol | ⏱{poll_time}s\n"
        f"📢 Tugmalar orqali javob bering!\n{STOP_HINT}",
        reply_markup=b.as_markup()
    ,
        protect_content=is_protect_content())

    task = asyncio.create_task(
        _run_inline_session(callback.bot, chat_id, tid, qs, poll_time, passing_score)
    )
    _inline_sessions[chat_id]["task"] = task


async def _flood_safe_send(bot, chat_id: int, text: str,
                            reply_markup=None, max_retries: int = 4):
    """Flood control ni hisobga olgan holda xabar yuboradi."""
    for attempt in range(max_retries):
        try:
            return await bot.send_message(
                chat_id, text,
                parse_mode="HTML", reply_markup=reply_markup
            ,
                protect_content=is_protect_content())
        except TelegramBadRequest as e:
            log.error(f"Bad request: {e}")
            return None
        except Exception as e:
            err = str(e).lower()
            if "retry after" in err or "flood" in err or "too many" in err:
                m    = re.search(r"retry after (\d+)", err)
                wait = int(m.group(1)) + 2 if m else 25
                log.warning(f"⏳ Flood control — {wait}s (urinish {attempt+1}/{max_retries})")
                await asyncio.sleep(wait)
            else:
                log.error(f"SendMessage xato: {e}")
                return None
    log.error(f"Flood: {max_retries} urinishdan keyin ham yuborilmadi")
    return None


async def _run_inline_session(
    bot, chat_id: int, tid: str,
    qs: list, poll_time: int, passing_score: float
):
    """Inline sessiya: har savol uchun tugmalar + countdown."""
    for i, q in enumerate(qs):
        # Sessiya hali ham aktiv ekanligini tekshirish
        if chat_id not in _inline_sessions:
            return

        session = _inline_sessions[chat_id]
        session["cur_q"]  = i
        session["locked"] = False

        opts  = q.get("options", [])
        qtype = q.get("type","multiple_choice")
        if qtype == "true_false":
            opts = ["Ha","Yo'q"]
        qtxt = q.get("question", q.get("text","Savol"))
        qtxt = re.sub(r'^\[\d+/\d+\]\s*', '', qtxt).strip()

        # ── Rasm bo'lsa — savol oldidan yuborish ──
        photo_id = q.get("photo") or q.get("image") or None
        if not photo_id:
            pm_match = re.match(r'^\[rasm:\s*([^\]]+)\]\s*', qtxt)
            if pm_match:
                photo_id = pm_match.group(1).strip()
                qtxt     = qtxt[pm_match.end():].strip()
        if photo_id:
            try:
                await bot.send_photo(chat_id, photo_id, protect_content=is_protect_content())
                await asyncio.sleep(0.5)
            except Exception as e:
                log.error(f"Inline rasm yuborishda xato (savol {i+1}): {e}")

        # ── Savol xabarini yasash ──
        def _q_text(remaining: int) -> str:
            filled = int((poll_time - remaining) / poll_time * 10) if poll_time else 0
            bar    = "■" * filled + "□" * (10 - filled)
            pct    = int((poll_time - remaining) / poll_time * 100) if poll_time else 0
            opt_labels = ["🅐","🅑","🅒","🅓","🅔","🅕"]
            opts_disp  = "\n".join(
                f"  {opt_labels[j]}  {str(o).split(')',1)[-1].strip() if ')' in str(o) else str(o)}"
                for j, o in enumerate(opts[:6])
            )
            return (
                f"❓ <b>{i+1}/{len(qs)}. Savol</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"{qtxt}\n\n"
                f"{opts_disp}\n\n"
                f"{bar} {pct}%  ⏱ <b>{remaining}s</b>"
            )

        # ── Klaviatura ──
        def _build_kb():
            labels = ["🅐","🅑","🅒","🅓","🅔","🅕"]
            btns   = []
            for j, opt in enumerate(opts[:6]):
                opt_clean = _strip_label_fn(opt)
                btns.append([InlineKeyboardButton(
                    text=f"{labels[j]}  {opt_clean[:40]}",
                    callback_data=f"gi_ans:{chat_id}:{i}:{j}"
                )])
            return InlineKeyboardMarkup(inline_keyboard=btns)

        kb  = _build_kb()
        msg = await _flood_safe_send(bot, chat_id, _q_text(poll_time), reply_markup=kb)

        if not msg:
            # Yuborib bo'lmadi — sessiyani tugatish
            log.error(f"Savol {i+1} yuborilmadi — sessiya tugatilmoqda")
            _inline_sessions.pop(chat_id, None)
            return

        session["q_msg_id"] = msg.message_id

        # ── Countdown timer (flood-safe) ──
        # Checkpointlar: poll_time, ..., 10, 5, 2, 1
        # Misol: 12s → [12, 5, 2, 1] | 30s → [30, 25, 20, 15, 10, 5, 2, 1]
        five_steps = list(range(poll_time - 5, 10 - 1, -5))
        checkpoints = [poll_time] + five_steps + [5, 2, 1]
        seen = set(); clean = []
        for c in checkpoints:
            if 0 < c <= poll_time and c not in seen:
                seen.add(c); clean.append(c)
        checkpoints = sorted(clean, reverse=True)
        # Birinchi nuqta (poll_time) allaqachon ko'rsatilgan — skip
        prev = poll_time
        for target in checkpoints[1:]:
            sleep_for = prev - target
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)
            if chat_id not in _inline_sessions:
                return
            if _inline_sessions[chat_id].get("locked"):
                break
            try:
                await bot.edit_message_text(
                    text=_q_text(target),
                    chat_id=chat_id,
                    message_id=msg.message_id,
                    parse_mode="HTML",
                    reply_markup=kb
                )
            except TelegramBadRequest:
                pass
            except Exception as e:
                err = str(e).lower()
                if "retry after" in err or "flood" in err or "too many" in err:
                    m    = re.search(r"retry after (\d+)", err)
                    wait = int(m.group(1)) + 1 if m else 10
                    log.warning(f"⏳ Timer flood — {wait}s")
                    await asyncio.sleep(wait)
            prev = target
        # Oxirgi 1 soniya kutib, vaqt tugadi
        await asyncio.sleep(1)

        if chat_id not in _inline_sessions:
            return

        # ── Vaqt tugadi → to'g'ri javobni ko'rsat ──
        session["locked"] = True
        await _reveal_inline_answer(bot, chat_id, i, q, opts, msg.message_id)
        await asyncio.sleep(3)

    # ── Test tugadi ──
    if chat_id in _inline_sessions:
        session = _inline_sessions[chat_id]
        await asyncio.sleep(1)
        await _show_group_leaderboard(
            bot, chat_id, session["tid"],
            session=session, mode="inline"
        )
        _inline_sessions.pop(chat_id, None)


async def _reveal_inline_answer(
    bot, chat_id: int, q_idx: int, q: dict, opts: list, msg_id: int
):
    """Savol vaqti tugagach to'g'ri javobni ko'rsatadi."""
    session     = _inline_sessions.get(chat_id, {})
    answers_map = session.get("answers", {})
    corr        = q.get("correct","")
    qtype       = q.get("type","multiple_choice")

    if qtype == "true_false":
        ci = 0 if "ha" in str(corr).lower() else 1
    elif isinstance(corr, int):
        ci = corr
    else:
        m  = re.match(r"^([A-Za-z])", str(corr).strip())
        ci = (ord(m.group(1).upper()) - ord("A")) if m else 0
    ci = max(0, min(ci, len(opts)-1))

    # Ovozlar soni
    vote_counts = [0] * len(opts)
    total_ans   = 0
    for uid_str, uanswers in answers_map.items():
        ans = uanswers.get(str(q_idx))
        if ans is not None:
            total_ans += 1
            # ans — harf (A,B...) yoki "Ha"/"Yo'q"
            if qtype == "true_false":
                ai = 0 if ans == "Ha" else 1
            else:
                m = re.match(r"^([A-Za-z])", str(ans))
                ai = ord(m.group(1).upper()) - ord("A") if m else -1
            if 0 <= ai < len(vote_counts):
                vote_counts[ai] += 1

    labels     = ["🅐","🅑","🅒","🅓","🅔","🅕"]
    opt_lines  = []
    for j, opt in enumerate(opts[:6]):
        cnt   = vote_counts[j] if j < len(vote_counts) else 0
        pct   = round(cnt / total_ans * 100) if total_ans else 0
        bar_n = int(pct / 10)
        bar   = "🟩" * bar_n + "⬜" * (10 - bar_n)
        lbl   = labels[j] if j < len(labels) else str(j+1)
        mark  = "✅ " if j == ci else "    "
        opt_clean = _strip_label_fn(opt)
        opt_lines.append(
            f"{mark}{lbl}  {opt_clean}\n"
            f"        {bar}  {pct}%  ({cnt} kishi)"
        )

    qtxt = q.get("question", q.get("text","Savol"))
    qtxt = re.sub(r'^\[\d+/\d+\]\s*','',qtxt).strip()
    expl = q.get("explanation","").strip()

    revealed = (
        f"🏁 <b>Savol {q_idx+1}</b>  —  Vaqt tugadi!\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"{qtxt}\n\n"
        f"{chr(10).join(opt_lines)}\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Javob berdi: <b>{total_ans}</b>"
    )

    try:
        await bot.edit_message_text(
            text=revealed, chat_id=chat_id, message_id=msg_id,
            parse_mode="HTML", reply_markup=None
        )
    except Exception:
        try:
            await bot.send_message(chat_id, revealed, parse_mode="HTML", protect_content=is_protect_content())
        except Exception: pass

    # Izoh
    if expl and expl not in ("Izoh kiritilmagan.","Izoh yo'q","Izoh kiritilmagan"):
        try:
            await bot.send_message(
                chat_id,
                f"<blockquote>💡 {expl}</blockquote>",
                parse_mode="HTML"
            ,
                protect_content=is_protect_content())
        except Exception: pass


# ── Inline javob callback ━━━━━━━━━━━━━━━━━━━━━━━━────────────────

@router.callback_query(F.data.startswith("gi_ans:"))
async def handle_inline_answer(callback: CallbackQuery):
    """Guruh inline testida foydalanuvchi javob bosadi."""
    parts = callback.data.split(":")
    if len(parts) != 4:
        return await callback.answer("❌", show_alert=False)

    _, chat_id_str, q_idx_str, ans_idx_str = parts
    chat_id  = int(chat_id_str)
    q_idx    = int(q_idx_str)
    ans_idx  = int(ans_idx_str)
    user     = callback.from_user
    uid_str  = str(user.id)

    session = _inline_sessions.get(chat_id)
    if not session:
        return await callback.answer("❌ Faol test sessiyasi yo'q.", show_alert=False)
    if session.get("locked"):
        return await callback.answer("🔒 Vaqt tugadi!", show_alert=True)
    if session.get("cur_q") != q_idx:
        return await callback.answer("⏰ Bu savol o'tib ketdi.", show_alert=True)

    # Allaqachon javob berganmi?
    if uid_str in session["answers"] and str(q_idx) in session["answers"][uid_str]:
        return await callback.answer("✋ Siz allaqachon javob bergansiz!", show_alert=False)

    # Javobni saqlash
    if uid_str not in session["answers"]:
        session["answers"][uid_str] = {}
    session["names"][uid_str] = user_display_name(user)

    qs    = session["questions"]
    q     = qs[q_idx] if q_idx < len(qs) else {}
    qtype = q.get("type","multiple_choice")
    opts  = q.get("options",[])
    if qtype == "true_false":
        opts = ["Ha","Yo'q"]

    # ans_idx → harf yoki "Ha"/"Yo'q"
    if qtype == "true_false":
        letter = "Ha" if ans_idx == 0 else "Yo'q"
    else:
        letter = LETTERS[ans_idx] if ans_idx < len(LETTERS) else str(ans_idx)
    session["answers"][uid_str][str(q_idx)] = letter

    # To'g'ri yoki yo'q?
    corr = q.get("correct","")
    if qtype == "true_false":
        ci = 0 if "ha" in str(corr).lower() else 1
        is_correct = ans_idx == ci
    elif isinstance(corr, int):
        is_correct = ans_idx == corr
    else:
        m  = re.match(r"^([A-Za-z])", str(corr).strip())
        ci = (ord(m.group(1).upper()) - ord("A")) if m else 0
        is_correct = ans_idx == ci

    if is_correct:
        await callback.answer("✅ To'g'ri! Ajoyib!", show_alert=False)
    else:
        corr_opt = opts[ci] if 0 <= ci < len(opts) else "?"
        corr_clean = _strip_label_fn(corr_opt)
        await callback.answer(
            f"❌ Noto'g'ri!\n✅ To'g'ri javob: {corr_clean}",
            show_alert=True
        )


# ── Inline to'xtatish ━━━━━━━━━━━━━━━━━━━━━━━━───────────────────

@router.callback_query(F.data.startswith("gi_stop_"))
async def group_inline_stop(callback: CallbackQuery):
    host_id = int(callback.data[8:])
    chat_id = callback.message.chat.id
    uid     = callback.from_user.id
    _s = _inline_sessions.get(chat_id)
    if _s and _s.get("host_id") is not None:
        host_id = _s["host_id"]      # haqiqiy boshlovchi (eski tugma aldamasin)

    if uid != host_id:
        try:
            member = await callback.bot.get_chat_member(chat_id, uid)
            if member.status not in ("administrator","creator"):
                return await callback.answer("⚠️ Faqat boshlovchi yoki admin!", show_alert=True)
        except Exception:
            return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    await callback.answer("⏹ To'xtatilmoqda...")
    session = _inline_sessions.get(chat_id)
    if session:
        task = session.get("task")
        if task and not task.done():
            task.cancel()
        tid = session.get("tid","")
        await _show_group_leaderboard(
            callback.bot, chat_id, tid,
            session=session, mode="inline", stopped_early=True
        )
        _inline_sessions.pop(chat_id, None)
    else:
        await callback.bot.send_message(chat_id, "⏹ Test to'xtatildi.", protect_content=is_protect_content())


# ══════════════════════════════════════════════════════════════
# POLL TO'XTATISH
# ══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("gstop_"))
async def group_stop(callback: CallbackQuery):
    host_id = int(callback.data[6:])
    chat_id = callback.message.chat.id
    uid     = callback.from_user.id
    _s = _group_sessions.get(chat_id)
    if _s and _s.get("host_id") is not None:
        host_id = _s["host_id"]      # haqiqiy boshlovchi (eski tugma aldamasin)
    if uid != host_id:
        try:
            member = await callback.bot.get_chat_member(chat_id, uid)
            if member.status not in ("administrator","creator"):
                return await callback.answer("⚠️ Faqat boshlovchi yoki admin!", show_alert=True)
        except Exception:
            return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    await callback.answer("⏹ To'xtatilmoqda...")
    if chat_id in _group_sessions:
        session = _group_sessions[chat_id]
        task    = session.get("task")
        if task and not task.done():
            task.cancel()
        tid = session.get("tid","")
        await _show_group_leaderboard(callback.bot, chat_id, tid, stopped_early=True)
        _group_sessions.pop(chat_id, None)
    else:
        try: await callback.message.delete()
        except: pass
        await callback.bot.send_message(chat_id, "⏹ Test to'xtatildi.", protect_content=is_protect_content())


# ══════════════════════════════════════════════════════════════
# LEADERBOARD — RASM + MATN FALLBACK
# ══════════════════════════════════════════════════════════════

async def _show_group_leaderboard(
    bot, chat_id: int, tid: str,
    session: dict = None, mode: str = "poll",
    stopped_early: bool = False
):
    """
    Test natijalari: avval rasm leaderboard, fallback — matn.
    mode: "poll" yoki "inline"
    """
    if session is None:
        # Poll sessiyasi
        session = _group_sessions.get(chat_id, {})

    names   = session.get("names", {})
    answers = session.get("answers", {})
    test    = session.get("test", {})
    qs      = session.get("questions", [])
    passing = float(session.get("passing_score", test.get("passing_score", 60)))

    bot_info  = await bot.me()
    bot_uname = bot_info.username

    if not answers:
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(
            text="▶️ Boshlash",
            url=f"https://t.me/{bot_uname}?start={tid}"
        ))
        stop_txt = "⛔ Test to'xtatildi!\n\n" if stopped_early else ""
        await bot.send_message(
            chat_id,
            f"🏁 <b>TEST YAKUNLANDI!</b>\n📝 {test.get('title','Test')}\n\n{stop_txt}😔 Hech kim javob bermadi.",
            reply_markup=b.as_markup()
        ,
            protect_content=is_protect_content())
        return

    # ── Natijalarni hisoblash ──
    results_for_card = []
    for uid_str, user_answers in answers.items():
        scored = calculate_score(qs, user_answers)
        results_for_card.append({
            "first_name": names.get(uid_str, f"User {uid_str}"),
            "username":   names.get(uid_str, f"User {uid_str}"),
            "score":      scored.get("percentage", 0),
            "correct":    scored.get("correct_count", 0),
            "total":      len(qs),
            "uid":        int(uid_str),
            "scored":     scored,
        })
        try:
            import inspect as _ins
            _sr = await save_result(int(uid_str), tid, {**scored, "mode": f"group_{mode}"})
            if _ins.isawaitable(_sr):
                await _sr
        except Exception as e:
            import traceback
            log.error(f"Natija saqlash: {e}\n{traceback.format_exc()}")

    results_for_card.sort(key=lambda x: x["score"], reverse=True)

    # ── Natijalarni tayyorlaymiz ──
    caption_txt = _build_text_leaderboard(
        tid, results_for_card, test, qs, bot_uname, stopped_early, passing, mode
    )
    # Caption 1024 belgidan oshsa — sig'gan odamlarni to'liq ko'rsatamiz
    caption_txt = _trim_caption(caption_txt, limit=1024)

    # ── Qayta boshlash + Ulashish tugmalari ──
    btn_kb = InlineKeyboardBuilder()
    btn_kb.row(InlineKeyboardButton(
        text="🔄 Qayta boshlash (Poll)",
        url=f"https://t.me/{bot_uname}?startgroup=gpoll_{tid}"
    ))
    btn_kb.row(InlineKeyboardButton(
        text="📤 Ulashish",
        switch_inline_query=f"test_{tid}"
    ))

    # ── Guruh natijalarini RAMdan o'chirish + guruh lb yangilash ──
    from utils import ram_cache as ram
    for uid_str, user_answers in answers.items():
        # Tahlilni RAMdan o'chirish
        with ram._lck:
            ram._RAM.pop(f"analysis_{uid_str}", None)
            ram._RAM.pop(f"ana_access_{uid_str}", None)
        # Guruh leaderboard yangilash
        scored_entry = results_for_card[0] if results_for_card else {}
        for r in results_for_card:
            if r.get("uid") == int(uid_str):
                scored_entry = r
                break
        user = ram.get_user(uid_str) or {}
        # Kunlik guruh reytingi ham test paytidagi toza ismni oladi (ism→familiya→username)
        ram.update_group_leaderboard(
            uid_str,
            scored_entry.get("first_name") or user.get("name", f"User {uid_str}"),
            scored_entry.get("score", 0),
            scored_entry.get("correct", 0),
            scored_entry.get("total", len(qs)),
        )
        # Darhol background'da Supabase'ga ham yozamiz — bot o'chsa
        # kunlik guruh reytingi yo'qolib qolmasin
        try:
            import asyncio as _aio
            from utils import tg_db as _tgdb
            loop = _aio.get_event_loop()
            if loop.is_running():
                loop.create_task(_tgdb.save_group_leaderboard())
        except Exception:
            pass

    # ── Rasm + caption + tugmalar ──
    try:
        from utils.leaderboard_card import send_leaderboard_card
        await send_leaderboard_card(
            bot=bot,
            chat_id=chat_id,
            quiz_title=test.get("title","Test"),
            results=results_for_card,
            passing_score=passing,
            total_questions=len(qs),
            caption=caption_txt,
            delete_after=0,
            reply_markup=btn_kb.as_markup(),
        )
    except Exception as e:
        log.warning(f"Rasm leaderboard xato: {e}")
        # Rasm ishlamasa — faqat matn + tugmalar
        await _send_text_leaderboard(
            bot, chat_id, tid, results_for_card,
            test, qs, bot_uname, stopped_early, passing,
            mode=mode, reply_to=None
        )
        try:
            await bot.send_message(chat_id, "👇", reply_markup=btn_kb.as_markup())
        except Exception:
            pass


def _trim_caption(text: str, limit: int = 1024) -> str:
    """
    Caption limitga sig'masa — to'liq qatorlarni qoldiradi.
    Yarim qolgan qator chiqmaydi, oxirgi to'liq qator bilan tugaydi.
    """
    if len(text) <= limit:
        return text
    lines  = text.split("\n")
    result = []
    total  = 0
    for line in lines:
        needed = len(line) + (1 if result else 0)  # \n uchun +1
        if total + needed > limit:
            break
        result.append(line)
        total += needed
    return "\n".join(result)


def _clean_name(name: str, max_len: int) -> str:
    """Ismni tozalaydi (emoji/maxsus belgilar olib tashlanadi, fancy yozuv NFKC bilan o'qiladi).
    Harf qolmasa — NoName."""
    cleaned = clean_text(name, max_len)
    return cleaned if has_letters(cleaned) else FALLBACK


def _build_caption(results, title, passing, stopped_early):
    if not results:
        return f"🏁 <b>{title}</b>"
    passed   = sum(1 for r in results if r["score"] >= passing)
    avg      = sum(r["score"] for r in results) / len(results)
    top      = results[0]
    top_name = html.escape(_clean_name(top.get("username") or top.get("first_name") or "?", 25))
    stop_txt = "\n⛔ <i>Test to'xtatildi</i>" if stopped_early else ""
    return (
        f"🏁 <b>{title}</b>\n\n"
        f"🥇 <b>{top_name}</b> — {top['score']:.0f}%\n"
        f"👥 {len(results)} ishtirokchi  •  ✅ {passed} o'tdi  •  📊 {avg:.0f}% o'rtacha"
        f"{stop_txt}"
    )


def _build_text_leaderboard(tid, results, test, qs, bot_uname, stopped_early, passing, mode):
    """Rasm caption uchun matn natijalar."""
    medals  = ["🥇","🥈","🥉"]
    avg     = sum(r["score"] for r in results) / len(results) if results else 0
    passed  = sum(1 for r in results if r["score"] >= passing)

    stop_h  = "⛔️ <b>Test to'xtatildi!</b>" if stopped_early else "🏁 <b>Test tugadi!</b>"
    text    = (
        f"{stop_h}\n"
        f"📚 <b>{test.get('title','Test')}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🏆 <b>Natijalar jadvali:</b>\n\n"
    )

    show = results[:15]
    for i, r in enumerate(show):
        medal   = medals[i] if i < 3 else f"{i+1}."
        pct     = r["score"]
        correct = r["correct"]
        total   = r["total"]
        filled  = round(pct / 10)
        bar     = "🟩" * filled + "⬜️" * (10 - filled)
        raw     = r.get("first_name") or r.get("username") or "O'quvchi"
        name    = html.escape(_clean_name(raw, 20))
        text   += (
            f"{medal} <b>{name}</b>\n"
            f"    {bar}  {pct:.0f}%  ({correct}/{total} ✅)\n\n"
        )

    if len(results) > 15:
        text += f"<i>...va yana {len(results)-15} ta qatnashchi</i>\n\n"

    text += (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Ishtirokchilar: <b>{len(results)} kishi</b>\n"
        f"📊 O'rtacha natija: <b>{avg:.1f}%</b>\n\n"
        f"🎉 Barcha ishtirokchilarga rahmat!"
    )
    return text


async def _send_text_leaderboard(
    bot, chat_id, tid, results, test, qs,
    bot_uname, stopped_early, passing, mode="poll", reply_to=None
):
    medals = ["🥇","🥈","🥉"]
    avg    = sum(r["score"] for r in results) / len(results) if results else 0
    passed = sum(1 for r in results if r["score"] >= passing)

    stop_h = "⛔️ <b>Test to'xtatildi!</b>" if stopped_early else "🏁 <b>Test tugadi!</b>"

    text = (
        f"{stop_h}\n"
        f"📚 <b>{test.get('title','Test')}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🏆 <b>Natijalar jadvali:</b>\n\n"
    )

    show = results[:15]
    for i, r in enumerate(show):
        medal   = medals[i] if i < 3 else f"{i+1}."
        pct     = r["score"]
        correct = r["correct"]
        total   = r["total"]
        filled  = round(pct / 10)
        bar     = "🟩" * filled + "⬜️" * (10 - filled)
        raw     = r.get("first_name") or r.get("username") or "O'quvchi"
        name    = html.escape(_clean_name(raw, 20))
        text   += (
            f"{medal} <b>{name}</b>\n"
            f"    {bar}  {pct:.0f}%  ({correct}/{total} ✅)\n\n"
        )

    if len(results) > 15:
        text += f"<i>...va yana {len(results)-15} ta qatnashchi</i>\n\n"

    text += (
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Ishtirokchilar: <b>{len(results)} kishi</b>\n"
        f"📊 O'rtacha natija: <b>{avg:.1f}%</b>\n\n"
        f"🎉 Barcha ishtirokchilarga rahmat!"
    )

    mode_suffix = "poll"
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(
            text="🔄 Yana bir marta",
            callback_data=f"grestart_{tid}_{mode_suffix}"
        ),
        InlineKeyboardButton(
            text="📤 Ulashish",
            switch_inline_query=f"test_{tid}"
        ),
    )

    from aiogram.types import ReplyParameters
    try:
        await bot.send_message(
            chat_id, text,
            reply_markup=b.as_markup(),
            reply_parameters=ReplyParameters(message_id=reply_to) if reply_to else None
        ,
            protect_content=is_protect_content())
    except Exception:
        await bot.send_message(chat_id, text, reply_markup=b.as_markup(), protect_content=is_protect_content())



# ══════════════════════════════════════════════════════════════
# GURUHDA ISHLASH TUGMASI — bot o'zi /quiz_start yozadi
# ══════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("grestart_"))
async def grestart(callback: CallbackQuery):
    """Test tugagach 'Yana bir marta' — o'sha guruhga avto-buyruq."""
    await callback.answer()
    parts = callback.data[9:].rsplit("_", 1)  # grestart_TID_mode
    if len(parts) != 2:
        return
    tid, mode_sfx = parts
    chat_id = callback.message.chat.id if callback.message else None
    if not chat_id:
        return
    await callback.bot.send_message(
        chat_id,
        f"/quiz_start {tid} {mode_sfx}"
    ,
        protect_content=is_protect_content())


@router.callback_query(F.data.startswith("gsend_poll_"))
async def gsend_poll(callback: CallbackQuery):
    tid = callback.data[11:]
    await callback.answer()
    uid = callback.from_user.id
    # Guruhga nusxa-paste usuli: <code> tag — bir teginishda nusxa olinadi
    try:
        await callback.bot.send_message(
            uid,
            f"👇 Quyidagi buyruqni <b>nusxa oling</b> va guruhga yuboring:\n\n"
            f"<code>/quiz_start {tid} poll</code>\n\n"
            f"💡 Matnni bosing — avtomatik nusxa olinadi",
            parse_mode="HTML"
        ,
            protect_content=is_protect_content())
    except Exception:
        await callback.answer(
            f"/quiz_start {tid} poll",
            show_alert=True
        )


@router.callback_query(F.data.startswith("gsend_inline_"))
async def gsend_inline(callback: CallbackQuery):
    tid = callback.data[13:]
    await callback.answer()
    uid = callback.from_user.id
    try:
        await callback.bot.send_message(
            uid,
            f"👇 Quyidagi buyruqni <b>nusxa oling</b> va guruhga yuboring:\n\n"
            f"<code>/quiz_start {tid} inline</code>\n\n"
            f"💡 Matnni bosing — avtomatik nusxa olinadi",
            parse_mode="HTML"
        ,
            protect_content=is_protect_content())
    except Exception:
        await callback.answer(
            f"/quiz_start {tid} inline",
            show_alert=True
        )


# ══════════════════════════════════════════════════════════════
# /quiz_start — GURUHDA BUYRUQ ORQALI TEST BOSHLASH
# ══════════════════════════════════════════════════════════════

@router.message(Command("quiz_start_poll"))
async def cmd_quiz_start_poll(message: Message):
    """Guruhda: /quiz_start_poll KOD — poll usuli"""
    args = message.text.split()
    if len(args) < 2:
        return await message.answer("❌ Foydalanish: <code>/quiz_start_poll KOD</code>")
    # /quiz_start KOD poll ga yo'naltirish
    message.text = f"/quiz_start {args[1]} poll"
    await cmd_quiz_start(message)


@router.message(Command("quiz_start_inline"))
async def cmd_quiz_start_inline(message: Message):
    """Eski buyruq: inline rejim olib tashlangan — Poll rejimi ishga tushadi."""
    args = message.text.split()
    if len(args) < 2:
        return await message.answer("❌ Foydalanish: <code>/quiz_start_inline KOD</code>")
    message.text = f"/quiz_start {args[1]} inline"
    await cmd_quiz_start(message)




# ══════════════════════════════════════════════════════════════
# LOBBY — "✋ Tayyorman" (Native QuizBot kabi: test darhol boshlanmaydi)
# ══════════════════════════════════════════════════════════════
# Guruhda test chaqirilganda avval lobby ochiladi: ishtirokchilar
# "✋ Tayyorman" bosib tayyorligini bildiradi. Kamida LOBBY_MIN_READY kishi
# tayyor bo'lgach, LOBBY_START_DELAY_SEC soniyadan keyin test AVTOMATIK
# (sanoq bilan) boshlanadi. "Boshlash" tugmasi yo'q; "❌ Bekor qilish" —
# boshlovchi yoki admin. Yetarli odam yig'ilmasa, LOBBY_TIMEOUT_SEC dan
# keyin lobby avtomatik yopiladi.

_bg_tasks: set = set()   # fon tasklari ustidan GC ketmasligi uchun


def _spawn(coro):
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return task


def _lobby_hint(lobby: dict) -> str:
    n = len(lobby["ready"])
    if lobby.get("blocked"):
        return ("⛔ <b>Test boshlanmaydi</b> — ruxsatsiz ishtirokchilar bor.\n"
                "Ular ruxsat olishi yoki guruhni tark etishi kerak, so'ng «🔄 Qayta tekshirish» ni bosing.")
    if lobby.get("start_task"):
        return f"🚀 <b>Test {LOBBY_START_DELAY_SEC} soniyadan keyin boshlanadi!</b>\n✋ Ulgurmaganlar tezroq «Tayyorman» ni bosing."
    need = max(LOBBY_MIN_READY - n, 0)
    return (f"👉 Tayyor bo'lganlar «✋ Tayyorman» ni bosing.\n"
            f"⏳ Test kamida {LOBBY_MIN_READY} kishi tayyor bo'lganda boshlanadi"
            f"{f' (yana {need} kishi kerak)' if need else ''}.")


def _blocked_block(lobby: dict) -> str:
    """Ruxsati yo'q ishtirokchilar ro'yxati + nima qilish kerakligi."""
    blocked = lobby.get("blocked") or {}
    if not blocked:
        return ""
    try:
        from config import ADMIN_USERNAME
    except Exception:
        ADMIN_USERNAME = ""
    rows = "\n".join(f"{i}. {html.escape(n)} — <code>{u}</code>"
                     for i, (u, n) in enumerate(list(blocked.items())[:20], 1))
    more = f"\n<i>...va yana {len(blocked) - 20} kishi</i>" if len(blocked) > 20 else ""
    adm  = f"@{html.escape(str(ADMIN_USERNAME))} dan ruxsat olishi" if ADMIN_USERNAME else "adminlardan ruxsat olishi"
    return (
        f"🚫 <b>Bu testga ruxsati yo'q ({len(blocked)} kishi):</b>\n{rows}{more}\n\n"
        f"📩 Ular {adm} yoki <b>guruhni tark etishi</b> kerak — shunda qolganlar testni yecha oladi.\n\n"
    )


def _lobby_text(lobby: dict) -> str:
    test  = lobby["test"]
    title = html.escape(str(test.get("title", "Test")))
    ps    = test.get("passing_score", 60)
    names = list(lobby["ready"].values())
    rows  = "\n".join(f"{i}. {html.escape(n)}" for i, n in enumerate(names[:30], 1))
    rows  = rows or "<i>Hali hech kim tayyor emas</i>"
    more  = f"\n<i>...va yana {len(names) - 30} kishi</i>" if len(names) > 30 else ""
    skip  = f"\n⚠️ {lobby['skipped']} ta matn savol o'tkazildi" if lobby.get("skipped") else ""
    return (
        f"🎯 <b>{title}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📋 {lobby['total']} ta savol | ⏱ {lobby['poll_time']}s/savol\n"
        f"🎯 O'tish: {ps}%{skip}\n"
        f"👤 Boshlovchi: <a href=\"tg://user?id={lobby['host_id']}\">profil</a>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"✋ <b>Tayyor: {len(names)} kishi</b>\n"
        f"{rows}{more}\n\n"
        f"{_blocked_block(lobby)}"
        f"{_lobby_hint(lobby)}"
    )


def _lobby_kb(chat_id: int, lobby: Optional[dict] = None):
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="✋ Tayyorman", callback_data=f"gl_ready_{chat_id}"))
    if lobby and lobby.get("blocked"):
        b.row(InlineKeyboardButton(text="🔄 Qayta tekshirish", callback_data=f"gl_recheck_{chat_id}"))
    b.row(InlineKeyboardButton(text="❌ Bekor qilish", callback_data=f"gl_cancel_{chat_id}"))
    return b.as_markup()


def _chat_from_cb(data: str, prefix: str) -> Optional[int]:
    try:
        return int(data[len(prefix):])
    except (TypeError, ValueError):
        return None


def _cancel_lobby_task(lobby: dict):
    """Lobbining timeout va avto-start tasklarini bekor qiladi."""
    for key in ("task", "start_task"):
        task = lobby.get(key)
        if task and not task.done():
            task.cancel()


async def _close_lobby_message(bot, chat_id: int, lobby: dict, text: str):
    if not lobby.get("msg_id"):
        return
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=lobby["msg_id"],
                                    reply_markup=None)
    except Exception as e:
        log.debug("lobby xabarini yopib bo'lmadi: %s", e)


async def _delete_quiet(bot, chat_id: int, message_id):
    if not message_id:
        return
    try:
        await bot.delete_message(chat_id, message_id)
    except Exception:
        pass


async def _refresh_lobby(bot, chat_id: int, lobby: dict, force: bool = False):
    """Lobby xabarini yangilaydi. Tez-tez bosilganda Telegram limitiga tushmaslik uchun
    LOBBY_EDIT_MIN_SEC da bir marta tahrirlaydi; oxirgi o'zgarish ham kechiktirib yetkaziladi."""
    if not lobby.get("msg_id"):                 # xabar hali yuborilmagan (ochilish davomida)
        return
    now  = time.monotonic()
    wait = LOBBY_EDIT_MIN_SEC - (now - lobby.get("last_edit", 0.0))
    if not force and wait > 0:
        if not lobby.get("pending"):
            lobby["pending"] = True
            _spawn(_delayed_lobby_refresh(bot, chat_id, lobby, wait))
        return
    lobby["last_edit"] = now
    try:
        await bot.edit_message_text(
            _lobby_text(lobby), chat_id=chat_id, message_id=lobby["msg_id"],
            reply_markup=_lobby_kb(chat_id, lobby),
        )
    except Exception as e:
        log.debug("lobby yangilanmadi: %s", e)


async def _delayed_lobby_refresh(bot, chat_id: int, lobby: dict, delay: float):
    await asyncio.sleep(delay)
    lobby["pending"] = False
    if _lobby_sessions.get(chat_id) is lobby:
        await _refresh_lobby(bot, chat_id, lobby, force=True)


async def _lobby_timeout(bot, chat_id: int, lobby: dict):
    try:
        await asyncio.sleep(LOBBY_TIMEOUT_SEC)
    except asyncio.CancelledError:
        return
    if _lobby_sessions.get(chat_id) is not lobby:
        return
    _lobby_sessions.pop(chat_id, None)
    await _close_lobby_message(
        bot, chat_id, lobby,
        "⌛ <b>Tayyorgarlik vaqti tugadi.</b>\n"
        "Testni boshlash uchun uni guruhga yana yuboring.",
    )


async def _open_lobby(bot, chat_id: int, uid: int, tid: str) -> bool:
    """Lobby ochadi. True — ochildi; False — sabab guruhga yuborilgan."""
    if is_test_paused(tid):
        await bot.send_message(chat_id, "⚠️ Bu test vaqtincha to'xtatilgan!",
                               protect_content=is_protect_content())
        return False

    test = await _load_test(bot, chat_id, tid)
    if not test:
        await bot.send_message(chat_id, f"❌ <code>{tid}</code> kodli test topilmadi.",
                               protect_content=is_protect_content())
        return False

    if not await _group_test_access(tid, uid, test):
        from config import ADMIN_USERNAME
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="📩 Adminga murojat", url=f"https://t.me/{ADMIN_USERNAME}"))
        await bot.send_message(
            chat_id,
            f"🔐 <b>Kirish cheklangan</b>\n\n"
            f"Bu testni guruhda boshlash uchun ruxsatingiz yo'q.\n"
            f"Ruxsat olish uchun @{ADMIN_USERNAME} ga yozing.",
            reply_markup=b.as_markup(), protect_content=is_protect_content(),
        )
        return False

    qs = [q for q in test.get("questions", [])
          if q.get("type", "multiple_choice") in ("multiple_choice", "true_false")]
    if not qs:
        await bot.send_message(chat_id, "⚠️ Bu testda poll uchun savollar yo'q!",
                               protect_content=is_protect_content())
        return False

    lobby = {
        "tid":       tid,
        "test":      test,
        "host_id":   uid,
        "total":     len(qs),
        "skipped":   len(test.get("questions", [])) - len(qs),
        "poll_time": test.get("poll_time", 30) or 30,
        "ready":     {},          # {uid_str: ko'rsatiladigan ism}
        "blocked":   {},          # {uid_str: ism} — testga ruxsati yo'q ishtirokchilar
        "msg_id":    None,
        "last_edit": 0.0,
        "pending":   False,
        "task":      None,        # timeout
        "start_task": None,       # avto-start (LOBBY_MIN_READY yig'ilgach)
    }
    _lobby_sessions[chat_id] = lobby
    try:
        msg = await bot.send_message(
            chat_id, _lobby_text(lobby), reply_markup=_lobby_kb(chat_id),
            protect_content=is_protect_content(),
        )
    except Exception as e:
        _lobby_sessions.pop(chat_id, None)
        log.error("lobby ochilmadi chat=%s: %s", chat_id, e)
        return False
    lobby["msg_id"] = msg.message_id
    lobby["task"]   = _spawn(_lobby_timeout(bot, chat_id, lobby))
    return True


async def _lobby_autostart(bot, chat_id: int, lobby: dict):
    """Kamida LOBBY_MIN_READY kishi tayyor bo'lgach — kutib, testni avtomatik boshlaydi."""
    try:
        await asyncio.sleep(LOBBY_START_DELAY_SEC)
    except asyncio.CancelledError:
        return
    if _lobby_sessions.get(chat_id) is not lobby:          # bekor qilingan/yopilgan
        return
    if lobby.get("blocked"):                               # ruxsatsiz ishtirokchi bor — boshlanmaydi
        lobby["start_task"] = None
        await _refresh_lobby(bot, chat_id, lobby, force=True)
        return
    # Lobbyni shu zahoti yopamiz (await dan oldin) — test faqat bir marta boshlanadi
    _lobby_sessions.pop(chat_id, None)
    lobby["start_task"] = None                             # o'zini bekor qilib yubormaslik uchun
    _cancel_lobby_task(lobby)                              # timeout taskni to'xtatadi
    _starting.add(chat_id)
    try:
        await _delete_quiet(bot, chat_id, lobby.get("msg_id"))
        await _start_group_test_impl(bot, chat_id, lobby["host_id"], lobby["tid"], "poll")
    except Exception as e:
        log.error("lobby avto-start xato chat=%s: %s", chat_id, e, exc_info=True)
    finally:
        _starting.discard(chat_id)


@router.callback_query(F.data.startswith("gl_ready_"))
async def lobby_ready(callback: CallbackQuery):
    """'✋ Tayyorman' — tayyorlik belgisi. LOBBY_MIN_READY kishi yig'ilsa test avto-boshlanadi."""
    chat_id = _chat_from_cb(callback.data, "gl_ready_")
    lobby   = _lobby_sessions.get(chat_id) if chat_id is not None else None
    if not lobby:
        return await callback.answer("⌛ Bu lobby allaqachon yopilgan.", show_alert=True)
    if not await _ready_gate(callback):          # start bosmagan / obunasiz — ro'yxatga olinmaydi
        return
    user    = callback.from_user
    uid_str = str(user.id)
    name    = user_display_name(user, max_len=25)

    # ── Kirish nazorati: bu testga ruxsati yo'q ishtirokchi ro'yxatga olinmaydi ──
    if not await _group_test_access(lobby["tid"], user.id, lobby["test"]):
        lobby["ready"].pop(uid_str, None)
        lobby["blocked"][uid_str] = name
        _cancel_start_task(lobby)                       # avto-start to'xtaydi
        await callback.answer("🔐 Sizda bu testga ruxsat yo'q. Ruxsat oling yoki guruhni tark eting — "
                              "shunda qolganlar yecha oladi.", show_alert=True)
        return await _refresh_lobby(callback.bot, chat_id, lobby, force=True)
    lobby["blocked"].pop(uid_str, None)                 # ruxsat endi berilgan bo'lishi mumkin

    if uid_str in lobby["ready"]:
        return await callback.answer(f"✅ Siz allaqachon tayyorsiz! ({len(lobby['ready'])} kishi)")
    lobby["ready"][uid_str] = name
    await callback.answer(f"✅ Tayyor! Hozir {len(lobby['ready'])} kishi tayyor.")
    _maybe_schedule_autostart(callback.bot, chat_id, lobby)
    await _refresh_lobby(callback.bot, chat_id, lobby)


def _cancel_start_task(lobby: dict):
    task = lobby.get("start_task")
    if task and not task.done():
        task.cancel()
    lobby["start_task"] = None


def _maybe_schedule_autostart(bot, chat_id: int, lobby: dict):
    """Yetarli tayyor bor va ruxsatsiz ishtirokchi qolmagan bo'lsagina avto-start."""
    if (len(lobby["ready"]) >= LOBBY_MIN_READY and not lobby.get("blocked")
            and not lobby.get("start_task")):
        lobby["start_task"] = _spawn(_lobby_autostart(bot, chat_id, lobby))


@router.callback_query(F.data.startswith("gl_recheck_"))
async def lobby_recheck(callback: CallbackQuery):
    """'🔄 Qayta tekshirish' — ruxsat olganlar tayyorlarga o'tadi, guruhni tark etganlar olib tashlanadi."""
    chat_id = _chat_from_cb(callback.data, "gl_recheck_")
    lobby   = _lobby_sessions.get(chat_id) if chat_id is not None else None
    if not lobby:
        return await callback.answer("⌛ Bu lobby allaqachon yopilgan.", show_alert=True)
    cleared = 0
    for uid_str, name in list(lobby["blocked"].items()):
        uid = int(uid_str)
        if await _group_test_access(lobby["tid"], uid, lobby["test"]):
            lobby["blocked"].pop(uid_str, None)
            lobby["ready"][uid_str] = name
            cleared += 1
            continue
        try:
            member = await callback.bot.get_chat_member(chat_id, uid)
            if member.status in ("left", "kicked"):
                lobby["blocked"].pop(uid_str, None)
                cleared += 1
        except Exception as e:
            log.debug("a'zolikni tekshirib bo'lmadi uid=%s: %s", uid, e)
    left = len(lobby["blocked"])
    await callback.answer(
        f"✅ Tekshirildi. Ruxsatsiz qolgan: {left} kishi." if left else "✅ Hammasida ruxsat bor!",
        show_alert=bool(left) and not cleared)
    _maybe_schedule_autostart(callback.bot, chat_id, lobby)
    await _refresh_lobby(callback.bot, chat_id, lobby, force=True)


@router.callback_query(F.data.startswith("gl_cancel_"))
async def lobby_cancel(callback: CallbackQuery):
    """'❌ Bekor qilish' — faqat boshlovchi yoki admin."""
    chat_id = _chat_from_cb(callback.data, "gl_cancel_")
    lobby   = _lobby_sessions.get(chat_id) if chat_id is not None else None
    if not lobby:
        return await callback.answer("⌛ Bu lobby allaqachon yopilgan.", show_alert=True)
    uid = callback.from_user.id
    if uid != lobby["host_id"] and not await _is_admin(callback.bot, chat_id, uid):
        return await callback.answer("⚠️ Faqat boshlovchi yoki admin bekor qilishi mumkin!",
                                     show_alert=True)
    if _lobby_sessions.get(chat_id) is not lobby:
        return await callback.answer("⌛ Bu lobby allaqachon yopilgan.", show_alert=True)
    _lobby_sessions.pop(chat_id, None)
    _cancel_lobby_task(lobby)
    await callback.answer("❌ Bekor qilindi")
    await _close_lobby_message(callback.bot, chat_id, lobby, "❌ <b>Test bekor qilindi.</b>")


async def _group_test_access(tid: str, uid: int, test: dict | None = None) -> bool:
    """Guruh testi uchun yagona access tekshiruvi: allowed_users yoki active Premium."""
    try:
        from utils.ram_cache import get_test_meta
        from utils.premium import can_access
        meta = get_test_meta(tid) or {}
        if not meta and test:
            meta = {"allowed_users": test.get("allowed_users", [])}
        return await can_access(meta, uid)
    except Exception as e:
        log.error("group access check xato tid=%s uid=%s: %s", tid, uid, e)
        # Access nazorati ishlamasa restricted testni tasodifan ochib yubormaslik.
        try:
            from utils.ram_cache import get_test_meta
            meta = get_test_meta(tid) or {}
            allowed = {int(x) for x in (meta.get("allowed_users") or [])}
            return not allowed or int(uid) in allowed
        except Exception:
            return False


async def _start_group_test(bot, chat_id: int, uid: int, tid: str, mode: str, lobby: bool = True):
    """Guruhda test chaqirish. start.py va cmd_quiz_start ishlatadi (lobby=True):
    avval "✋ Tayyorman" lobbisi ochiladi, kamida 2 kishi tayyor bo'lgach test o'zi boshlanadi.
    Scheduler lobby=False bilan chaqiradi — rejalashtirilgan test darhol boshlanadi.
    Guruhda faqat BITTA faol test bo'lishi mumkin. Majburiy obuna va botga /start «Tayyorman»
    bosilganda tekshiriladi (_ready_gate).
    Guruhda faqat Poll rejimi bor: eski "inline" so'rovlari Poll ga aylantiriladi."""
    mode = "poll"
    if _is_busy(chat_id):
        return await _warn_busy(bot, chat_id)
    _starting.add(chat_id)           # tekshiruv va band qilish orasida await yo'q
    try:
        if lobby:
            await _open_lobby(bot, chat_id, uid, tid)
            return None
        return await _start_group_test_impl(bot, chat_id, uid, tid, mode)
    finally:
        _starting.discard(chat_id)


async def _start_group_test_impl(bot, chat_id: int, uid: int, tid: str, mode: str):
    if is_test_paused(tid):
        return await bot.send_message(chat_id, "⚠️ Bu test vaqtincha to\'xtatilgan!", protect_content=is_protect_content())

    if chat_id in _group_sessions:
        return await bot.send_message(chat_id, "⚠️ Guruhda allaqachon poll testi ketmoqda!\nAvval uni tugating: /quiz_stop", protect_content=is_protect_content())
    if chat_id in _inline_sessions:
        return await bot.send_message(chat_id, "⚠️ Guruhda allaqachon inline test ketmoqda!\nAvval uni tugating: /quiz_stop", protect_content=is_protect_content())

    test = await _load_test(bot, chat_id, tid)
    if not test:
        return await bot.send_message(chat_id, f"❌ <code>{tid}</code> kodli test topilmadi.", protect_content=is_protect_content())

    # ── Kirish nazorati: allowed_users + active Premium ───────
    if not await _group_test_access(tid, uid, test):
        from config import ADMIN_USERNAME
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="📩 Adminga murojat", url=f"https://t.me/{ADMIN_USERNAME}"))
        return await bot.send_message(
            chat_id,
            f"🔐 <b>Kirish cheklangan</b>\n\n"
            f"Bu testni guruhda boshlash uchun ruxsatingiz yo'q.\n"
            f"Ruxsat olish uchun @{ADMIN_USERNAME} ga yozing.",
            reply_markup=b.as_markup(), protect_content=is_protect_content()
        )

    if mode == "inline":
        qs            = test.get("questions", [])
        poll_time     = test.get("poll_time", 30) or 30
        passing_score = float(test.get("passing_score", 60))
        if not qs:
            return await bot.send_message(chat_id, "⚠️ Bu testda savollar yo\'q!", protect_content=is_protect_content())

        import random, copy
        qs = copy.deepcopy(qs)
        if test.get("shuffle_questions", True):
            random.shuffle(qs)
        _shuffle_options(qs)

        _inline_sessions[chat_id] = {
            "tid": tid, "test": test, "questions": qs,
            "answers": {}, "names": {}, "host_id": uid,
            "poll_time": poll_time, "passing_score": passing_score,
            "cur_q": 0, "q_msg_id": None, "task": None, "locked": False,
        }
        cdown = await bot.send_message(chat_id, f"📝 <b>{test.get('title')}</b>", parse_mode="HTML", protect_content=is_protect_content())
        for emoji in COUNT_EMOJIS:
            await asyncio.sleep(0.8)
            try: await bot.edit_message_text(emoji, chat_id, cdown.message_id)
            except: pass
        await asyncio.sleep(0.5)
        try: await bot.delete_message(chat_id, cdown.message_id)
        except: pass

        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="⏹ To\'xtatish", callback_data=f"gi_stop_{uid}"))
        diff_m  = {"easy":"🟢 Oson","medium":"🟡 O'rtacha","hard":"🔴 Qiyin","expert":"⚡ Ekspert"}
        diff_t  = diff_m.get(test.get("difficulty",""), "")
        ps      = test.get("passing_score", 60)
        cat     = test.get("category", "")
        sc      = test.get("solve_count", 0)
        await bot.send_message(
            chat_id,
            f"🚀 <b>INLINE TEST BOSHLANDI!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📝 <b>{test.get('title')}</b>\n"
            f"📁 {cat}  {diff_t}\n"
            f"📋 {len(qs)} ta savol | ⏱ {poll_time}s/savol\n"
            f"🎯 O'tish: {ps}% | 👥 {sc} marta yechilgan\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📢 <b>Hamma qatnashing! Tugmalar orqali javob bering!</b>\n{STOP_HINT}",
            parse_mode="HTML", reply_markup=b.as_markup(),
            protect_content=is_protect_content())
        task = asyncio.create_task(
            _run_inline_session(bot, chat_id, tid, qs, poll_time, passing_score)
        )
        _inline_sessions[chat_id]["task"] = task

    else:
        qs = [q for q in test.get("questions", [])
              if q.get("type", "multiple_choice") in ("multiple_choice", "true_false")]
        if not qs:
            return await bot.send_message(chat_id, "⚠️ Bu testda poll uchun savollar yo\'q!", protect_content=is_protect_content())

        poll_time = test.get("poll_time", 30) or 30

        import random, copy
        qs = copy.deepcopy(qs)
        if test.get("shuffle_questions", True):
            random.shuffle(qs)
        _shuffle_options(qs)

        _group_sessions[chat_id] = {
            "tid": tid, "test": test, "questions": qs,
            "answers": {}, "names": {}, "poll_map": {},
            "host_id": uid, "poll_time": poll_time, "task": None,
        }
        cdown = await bot.send_message(chat_id, f"📝 <b>{test.get('title')}</b>", parse_mode="HTML", protect_content=is_protect_content())
        for emoji in COUNT_EMOJIS:
            await asyncio.sleep(0.8)
            try: await bot.edit_message_text(emoji, chat_id, cdown.message_id)
            except: pass
        await asyncio.sleep(0.5)
        try: await bot.delete_message(chat_id, cdown.message_id)
        except: pass

        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="⏹ To\'xtatish", callback_data=f"gstop_{uid}"))
        skipped  = len(test.get("questions", [])) - len(qs)
        skip_txt = f"\n⚠️ {skipped} ta matn savol o\'tkazildi" if skipped else ""
        diff_m  = {"easy":"🟢 Oson","medium":"🟡 O'rtacha","hard":"🔴 Qiyin","expert":"⚡ Ekspert"}
        diff_t  = diff_m.get(test.get("difficulty",""), "")
        ps      = test.get("passing_score", 60)
        cat     = test.get("category", "")
        sc      = test.get("solve_count", 0)
        await bot.send_message(
            chat_id,
            f"🚀 <b>QUIZ POLL BOSHLANDI!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📝 <b>{test.get('title')}</b>\n"
            f"📁 {cat}  {diff_t}\n"
            f"📋 {len(qs)} ta savol | ⏱ {poll_time}s/savol\n"
            f"🎯 O'tish: {ps}% | 👥 {sc} marta yechilgan\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📢 <b>Hamma qatnashing!</b>{skip_txt}\n{STOP_HINT}",
            parse_mode="HTML", reply_markup=b.as_markup(),
            protect_content=is_protect_content())
        task = asyncio.create_task(
            _run_group_polls(bot, chat_id, tid, qs, poll_time)
        )
        _group_sessions[chat_id]["task"] = task


@router.message(Command("quiz_start"))
async def cmd_quiz_start(message: Message):
    """
    Guruhda: /quiz_start <test_kodi>
    Misol:   /quiz_start 3D46D269
    (Guruhda faqat Poll rejimi bor — "inline" yozilsa ham Poll ishga tushadi.)
    """
    chat    = message.chat
    chat_id = chat.id
    uid     = message.from_user.id

    if chat.type not in ("group", "supergroup"):
        return await message.answer(
            "⚠️ Bu buyruq faqat guruhlarda ishlaydi!\n"
            "Guruhda yozing: <code>/quiz_start &lt;test_kodi&gt;</code>"
        )

    args = message.text.split()
    if len(args) < 2:
        return await message.answer(
            "❌ <b>Foydalanish:</b>\n"
            "<code>/quiz_start &lt;test_kodi&gt;</code>\n"
            "\n"
            "Misol: <code>/quiz_start 3D46D269</code>"
        )

    tid  = args[1].strip().upper()
    mode = args[2].strip().lower() if len(args) > 2 else "poll"

    await _start_group_test(message.bot, chat_id, uid, tid, mode)

@router.message(Command("quiz_stop"))
async def cmd_quiz_stop(message: Message):
    """Guruhda: /quiz_stop — joriy testni to\'xtatish"""
    chat_id = message.chat.id
    uid     = message.from_user.id

    if message.chat.type not in ("group", "supergroup"):
        return await message.answer("⚠️ Bu buyruq faqat guruhlarda ishlaydi!")

    # Admin yoki host tekshiruvi
    stopped = False

    lobby = _lobby_sessions.get(chat_id)
    if lobby:
        if uid == lobby.get("host_id") or await _is_admin(message.bot, chat_id, uid):
            _lobby_sessions.pop(chat_id, None)
            _cancel_lobby_task(lobby)
            await _close_lobby_message(message.bot, chat_id, lobby,
                                       "⏹ <b>Lobby to'xtatildi.</b>")
            stopped = True
        else:
            return await message.answer("⚠️ Faqat test boshlovchi yoki admin to\'xtatishi mumkin!")

    if chat_id in _inline_sessions:
        session = _inline_sessions[chat_id]
        if uid == session.get("host_id") or await _is_admin(message.bot, chat_id, uid):
            task = session.get("task")
            if task and not task.done():
                task.cancel()
            await _show_group_leaderboard(
                message.bot, chat_id, session["tid"],
                session=session, mode="inline", stopped_early=True
            )
            _inline_sessions.pop(chat_id, None)
            stopped = True
        else:
            return await message.answer("⚠️ Faqat test boshlovchi yoki admin to\'xtatishi mumkin!")

    if chat_id in _group_sessions:
        session = _group_sessions[chat_id]
        if uid == session.get("host_id") or await _is_admin(message.bot, chat_id, uid):
            task = session.get("task")
            if task and not task.done():
                task.cancel()
            await _show_group_leaderboard(
                message.bot, chat_id, session["tid"],
                stopped_early=True
            )
            _group_sessions.pop(chat_id, None)
            stopped = True
        else:
            return await message.answer("⚠️ Faqat test boshlovchi yoki admin to\'xtatishi mumkin!")

    if not stopped:
        await message.answer("ℹ️ Hozir guruhda faol test yo\'q.")


async def _is_admin(bot, chat_id: int, uid: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, uid)
        return member.status in ("administrator", "creator")
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════
# BOT GURUHGA QO'SHILDI
# ══════════════════════════════════════════════════════════════

@router.my_chat_member()
async def on_bot_added(event: ChatMemberUpdated):
    from utils import ram_cache as ram
    new_status = event.new_chat_member.status
    old_status = event.old_chat_member.status
    chat       = event.chat

    if chat.type not in ("group", "supergroup"):
        return

    # Bot chiqarildi yoki kicked
    if new_status in ("left", "kicked", "restricted"):
        ram.remove_known_group(chat.id)
        log.info(f"Guruhdan chiqarildi: {chat.title} ({chat.id})")
        from utils import tg_db
        asyncio.create_task(tg_db.save_known_groups())
        return

    # Bot qo'shildi yoki admin bo'ldi
    if new_status in ("member", "administrator"):
        try:
            member_count = await event.bot.get_chat_member_count(chat.id)
        except:
            member_count = 0
        ram.add_known_group(
            chat_id=chat.id,
            title=chat.title or "Nomsiz guruh",
            username=getattr(chat, "username", "") or "",
            chat_type=chat.type,
            member_count=member_count,
        )
        log.info(f"Guruhga qo'shildi: {chat.title} ({chat.id}), a'zolar: {member_count}")
        from utils import tg_db
        asyncio.create_task(tg_db.save_known_groups())

        if old_status in ("left", "kicked"):
            # Faqat yangi qo'shilganda xabar yuborish
            bot_info = await event.bot.me()
            b = InlineKeyboardBuilder()
            b.row(InlineKeyboardButton(
                text="📚 Testlarni ko'rish",
                url=f"https://t.me/{bot_info.username}"
            ))
            try:
                await event.bot.send_message(
                    chat.id,
                    f"👋 <b>Quiz Bot</b> guruhga qo'shildi! 🎉\n\n"
                    f"📊 <b>Poll usuli:</b> Telegram native poll savollar\n\n"
                    f"Botga yuborilgan testda:\n"
                    f"  • <b>\"👥 Guruhda Poll Test\"</b> — guruhda poll bilan boshlash\n\n"
                    f"<i>💡 Poll uchun botga admin huquqi kerak.</i>",
                    reply_markup=b.as_markup(),
                    protect_content=is_protect_content()
                )
            except Exception as e:
                log.warning(f"Guruh xabar: {e}")
