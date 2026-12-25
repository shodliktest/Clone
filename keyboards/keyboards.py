"""⌨️ BARCHA KLAVIATURALAR"""
from aiogram.types import (InlineKeyboardMarkup, InlineKeyboardButton, SwitchInlineQueryChosenChat,
                            ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, WebAppInfo)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import SUBJECTS

COLORS = ["🔵","🟣","🟢","🔴","🟡","🟠","⚪","⚫","🔷","🔶"]
CAT_ICONS = {
    # O'zbekcha nomlar (botda yaratilgan testlar)
    "Matematika":   "🧮",
    "Fizika":       "⚡",
    "Kimyo":        "⚗️",
    "Biologiya":    "🧬",
    "Tarix":        "🏛️",
    "Geografiya":   "🌍",
    "Ingliz tili":  "🇬🇧",
    "Rus tili":     "🇷🇺",
    "Ona tili":     "🇺🇿",
    "Informatika":  "💻",
    "Adabiyot":     "✍️",
    "Huquq":        "⚖️",
    "Iqtisodiyot":  "📈",
    "Sport":        "⚽",
    "Din":          "📖",
    "Boshqa":       "📚",

    # Inglizcha kalitlar (saytdan yaratilgan testlar)
    "english":      "🇬🇧",
    "russian":      "🇷🇺",
    "uzbek":        "🇺🇿",
    "arabic":       "🕌",
    "turkish":      "🇹🇷",
    "korean":       "🇰🇷",
    "german":       "🇩🇪",
    "french":       "🇫🇷",
    "chinese":      "🇨🇳",
    "math":         "🧮",
    "mathematics":  "🧮",
    "physics":      "⚡",
    "chemistry":    "⚗️",
    "biology":      "🧬",
    "history":      "🏛️",
    "geography":    "🌍",
    "it":           "💻",
    "informatika":  "💻",
    "literature":   "✍️",
    "science":      "🔬",
    "religion":     "📖",
    "sport":        "⚽",
    "economics":    "📈",
    "law":          "⚖️",
    "other":        "📚",
}


def get_cat_icon(category: str) -> str:
    """
    Kategoriya nomiga mos emoji qaytaradi.
    O'zbekcha yoki inglizcha, katta-kichik harfdan qat'i nazar.
    Topilmasa — 📚
    """
    if not category:
        return "📚"
    # To'g'ridan qidirish
    icon = CAT_ICONS.get(category)
    if icon:
        return icon
    # Kichik harf bilan
    low = category.lower().strip()
    icon = CAT_ICONS.get(low)
    if icon:
        return icon
    # Qisman moslik (masalan "Ingliz tili (B2)" → "Ingliz tili")
    for key, val in CAT_ICONS.items():
        if key.lower() in low or low in key.lower():
            return val
    return "📚"
DIFFICULTY_LEVELS = {
    "easy":"🟢 Oson","medium":"🟡 O'rtacha","hard":"🔴 Qiyin","expert":"⚡ Ekspert",
}

def main_kb(uid=None, chat_type="private"):
    if chat_type != "private":
        return ReplyKeyboardRemove()
    kb = [
        [KeyboardButton(text="📚 Testlar"),          KeyboardButton(text="➕ Test Yaratish")],
        [KeyboardButton(text="📊 Natijalarim"),       KeyboardButton(text="🏆 Reyting")],
        [KeyboardButton(text="🗂 Mening testlarim"),  KeyboardButton(text="👥 Referallarim")],
        [KeyboardButton(text="👤 Profil"),            KeyboardButton(text="ℹ️ Yordam")],
        [KeyboardButton(text="🌐 Saytga kirish")],
    ]
    if uid:
        from config import ADMIN_IDS
        if uid in ADMIN_IDS:
            kb.append([
                KeyboardButton(text="👑 Admin Panel"),
                KeyboardButton(text="⚙️ Sozlamalar"),
            ])
    return ReplyKeyboardMarkup(
        keyboard=kb,
        resize_keyboard=True,
        persistent=True,
        is_persistent=True,
    )


# ── Test kartochkasi (katalogda) ──────────────────────────────
def test_info_kb(tid, creator_id=None, viewer_uid=None, back_cb="back_to_cats",
                 poll_only=False):
    from utils.ram_cache import get_test_meta
    from config import ADMIN_IDS
    b      = InlineKeyboardBuilder()
    meta   = get_test_meta(tid)
    paused = meta.get("is_paused", False)
    is_own = viewer_uid and (viewer_uid == creator_id or viewer_uid in ADMIN_IDS)

    if paused:
        b.row(InlineKeyboardButton(text="⚠️ Vaqtincha to'xtatilgan", style="primary", callback_data="noop"))
        if is_own:
            b.row(InlineKeyboardButton(text="▶️ Qayta boshlash", style="success", callback_data=f"test_resume_{tid}"))
    elif poll_only:
        # Faqat Quiz Poll tugmasi
        b.row(InlineKeyboardButton(text="📊 Quiz Poll boshlash", style="primary", callback_data=f"start_poll_{tid}"))
    else:
        from handlers.webauth import WEBAPP_URL as _WU
        import urllib.parse as _ul
        _wp = {"id": tid}
        if viewer_uid:
            _wp["uid"] = viewer_uid
        _web = f"{_WU}/web_test.html?" + _ul.urlencode(_wp)
        b.row(
            InlineKeyboardButton(text="🌐 Web test", style="primary",  web_app=WebAppInfo(url=_web)),
            InlineKeyboardButton(text="📊 Quiz Poll", style="primary", callback_data=f"start_poll_{tid}"),
        )
    b.row(InlineKeyboardButton(text="📤 Ulashish", style="danger", switch_inline_query=f"test_{tid}"))
    if is_own and not paused:
        b.row(
            InlineKeyboardButton(text="⏸ To'xtatib qo'yish", style="danger", callback_data=f"test_pause_{tid}"),
            InlineKeyboardButton(text="📊 Kim yechgan", style="primary",       callback_data=f"test_solvers_{tid}_0"),
        )
    b.row(
        InlineKeyboardButton(text="🏆 Reyting", style="primary", callback_data=f"lb_test_{tid}"),
        InlineKeyboardButton(text="⬅️ Orqaga", style="primary",  callback_data=back_cb),
    )
    return b.as_markup()


def test_created_kb(tid, bot_username=""):
    from handlers.webauth import WEBAPP_URL as _WU
    _web = f"{_WU}/web_test.html?id={tid}"
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="🌐 Web test", style="primary",  web_app=WebAppInfo(url=_web)),
        InlineKeyboardButton(text="📊 Quiz Poll", style="primary", callback_data=f"start_poll_{tid}"),
    )
    b.row(
        InlineKeyboardButton(
            text="📨 Testni ulashish", style="primary",
            switch_inline_query_chosen_chat=SwitchInlineQueryChosenChat(
                query=f"test_{tid}",
                allow_user_chats=True,
                allow_bot_chats=False,
                allow_group_chats=True,
                allow_channel_chats=True,
            )
        ),
    )
    b.row(InlineKeyboardButton(text="🏠 Asosiy menyu", style="primary", callback_data="main_menu"))
    return b.as_markup()


def result_kb(tid, rid, include_home=True, wrong=False):
    from handlers.webauth import WEBAPP_URL as _WU
    _web = f"{_WU}/web_test.html?id={tid}"
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🔍 Batafsil tahlil", style="primary", callback_data=f"analysis_{rid}_0"))
    if wrong:
        b.row(InlineKeyboardButton(text="❌ Xatolarni qayta yechish", style="danger", callback_data=f"wr_go_{tid}"))
    b.row(
        InlineKeyboardButton(text="🌐 Web test", style="primary",  web_app=WebAppInfo(url=_web)),
        InlineKeyboardButton(text="📊 Quiz Poll", style="primary", callback_data=f"start_poll_{tid}"),
    )
    b.row(
        InlineKeyboardButton(
            text="📨 Testni ulashish", style="primary",
            switch_inline_query_chosen_chat=SwitchInlineQueryChosenChat(
                query=f"test_{tid}",
                allow_user_chats=True,
                allow_bot_chats=False,
                allow_group_chats=True,
                allow_channel_chats=True,
            )
        ),
    )
    if include_home:
        b.row(InlineKeyboardButton(text="🏠 Bosh sahifa", style="primary", callback_data="main_menu"))
    return b.as_markup()


def analysis_kb(rid, page, total, tid="", is_creator=False):
    b   = InlineKeyboardBuilder()
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", style="primary", callback_data=f"analysis_{rid}_{page-1}"))
    nav.append(InlineKeyboardButton(text=f"{page+1}/{total}", style="primary", callback_data="noop"))
    if page < total-1:
        nav.append(InlineKeyboardButton(text="▶️", style="success", callback_data=f"analysis_{rid}_{page+1}"))
    b.row(*nav)
    if is_creator and tid:
        from handlers.webauth import WEBAPP_URL
        b.row(InlineKeyboardButton(
            text="✏️ Savollarni tahrirlash (web)", style="primary",
            web_app=WebAppInfo(url=f"{WEBAPP_URL}/edit.html?id={tid}")
        ))
    b.row(InlineKeyboardButton(text="⬅️ Natijaga", style="primary", callback_data=f"res_back_{rid}"))
    b.row(InlineKeyboardButton(text="🏠 Bosh sahifa", style="primary", callback_data="main_menu"))
    return b.as_markup()


def answer_kb(letters):
    """Inline test javob tugmalari"""
    b = InlineKeyboardBuilder()
    for i, l in enumerate(letters):
        icon = COLORS[i] if i < len(COLORS) else "▫️"
        b.add(InlineKeyboardButton(text=f"{icon} {l}", style="primary", callback_data=f"ans_{l}"))
    b.adjust(len(letters))
    return b.as_markup()

def poll_pause_kb():
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="▶️ Davom etish", style="success",     callback_data="resume_poll"))
    b.row(InlineKeyboardButton(text="❌ Testni yakunlash", style="danger", callback_data="cancel_poll"))
    return b.as_markup()


def poll_control_reply_kb() -> ReplyKeyboardMarkup:
    """
    Test yechayotganda pastda ko'rinadigan ReplyKeyboard.
    Faqat private chatda ishlatiladi.
    """
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="⏸ Pauza"),
                KeyboardButton(text="⏹ Tugatish"),
            ]
        ],
        resize_keyboard=True,
        one_time_keyboard=False,
        input_field_placeholder="⏸ yoki ⏹ bosing...",
    )


def poll_pause_reply_kb() -> ReplyKeyboardMarkup:
    """Pauza holatida ko'rinadigan ReplyKeyboard."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="▶️ Davom etish"),
                KeyboardButton(text="⏹ Tugatish"),
            ]
        ],
        resize_keyboard=True,
        one_time_keyboard=False,
        input_field_placeholder="▶️ davom yoki ⏹ tugating...",
    )

def inline_pause_kb():
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="▶️ Davom etish", style="success",     callback_data="resume_inline"))
    b.row(InlineKeyboardButton(text="❌ Testni yakunlash", style="danger", callback_data="cancel_test"))
    return b.as_markup()


def admin_kb():
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="👥 Userlar", style="primary",    callback_data="admin_users"),
        InlineKeyboardButton(text="📋 Testlar", style="primary",    callback_data="admin_tests"),
    )
    b.row(InlineKeyboardButton(text="⭐ Premium ID", style="primary", callback_data="admin_premium"))
    b.row(
        InlineKeyboardButton(text="📈 Statistika", style="primary", callback_data="admin_stats"),
        InlineKeyboardButton(text="📢 Broadcast", style="primary",  callback_data="admin_broadcast"),
    )
    b.row(
        InlineKeyboardButton(text="📣 Guruh E'lon", style="primary",    callback_data="admin_group_broadcast"),
        InlineKeyboardButton(text="🗑 O'chirilganlar", style="danger", callback_data="admin_deleted_tests"),
    )
    b.row(
        InlineKeyboardButton(text="⚡ RAM → Supabase", style="primary", callback_data="adm_flush"),
        InlineKeyboardButton(text="🔄 Supabase → RAM", style="primary", callback_data="adm_refresh"),
    )
    b.row(
        InlineKeyboardButton(text="💾 JSON export", style="success", callback_data="adm_export_json"),
        InlineKeyboardButton(text="🗂 Backuplar", style="primary",   callback_data="adm_backups"),
    )
    b.row(
        InlineKeyboardButton(text="📨 Forward rejimi", style="primary",    callback_data="admin_forward_mode"),
        InlineKeyboardButton(text="⚙️ Test yaratish", style="primary",     callback_data="admin_creation_settings"),
    )
    b.row(
        InlineKeyboardButton(text="🔒 Majburiy obuna", style="primary",    callback_data="admin_force_join"),
        InlineKeyboardButton(text="🛡 Xavfsizlik", style="primary",        callback_data="admin_security"),
    )
    b.row(
        InlineKeyboardButton(text="📡 Live Monitor", style="primary",  callback_data="adm_live"),
        InlineKeyboardButton(text="🔁 Loop monitor", style="primary",  callback_data="adm_loops"),
    )
    b.row(
        InlineKeyboardButton(text="🔍 Test qidirish", style="primary", callback_data="adm_find_test"),
        InlineKeyboardButton(text="🧹 Tahlil/Tarix tozalash", style="primary", callback_data="purge_user_stats"),
    )
    b.row(
        InlineKeyboardButton(text="📋 Buyruqlar", style="primary", callback_data="adm_commands"),
        InlineKeyboardButton(text="🗄 Arxiv / Kim yechgan", style="primary", callback_data="adm_archive"),
    )
    b.row(
        InlineKeyboardButton(text="🏠 Menyu", style="primary", callback_data="main_menu"),
    )
    return b.as_markup()


def security_kb(protect: bool) -> object:
    """Xavfsizlik sozlamalari klaviaturasi"""
    b = InlineKeyboardBuilder()
    if protect:
        b.row(InlineKeyboardButton(
            text="🔓 Ruxsat berish (screenshot/forward)", style="primary",
            callback_data="sec_protect_off"
        ))
    else:
        b.row(InlineKeyboardButton(
            text="🔒 Bloklash (screenshot/forward)", style="primary",
            callback_data="sec_protect_on"
        ))
    b.row(InlineKeyboardButton(text="⬅️ Admin panel", style="primary", callback_data="admin_panel"))
    return b.as_markup()


def subject_kb(extra_subjects=None):
    """Fan tanlash — user maxsus fanlari birinchi ko'rsatiladi"""
    b    = InlineKeyboardBuilder()
    seen = set()
    if extra_subjects:
        for s in extra_subjects:
            if s not in seen and s not in SUBJECTS:
                b.add(InlineKeyboardButton(text=f"⭐ {s}", style="primary", callback_data=f"subj_{s}"))
                seen.add(s)
    for s in SUBJECTS:
        if s not in seen:
            b.add(InlineKeyboardButton(text=s, style="primary", callback_data=f"subj_{s}"))
            seen.add(s)
    b.adjust(2)
    b.row(InlineKeyboardButton(text="✏️ Boshqa fan nomi yozing", style="primary", callback_data="subj_other"))
    b.row(InlineKeyboardButton(text="❌ Bekor", style="danger", callback_data="cancel_create"))
    return b.as_markup()

def difficulty_kb():
    b = InlineKeyboardBuilder()
    icons = {"easy":"🟢","medium":"🟡","hard":"🔴","expert":"⚡"}
    for k, v in DIFFICULTY_LEVELS.items():
        b.add(InlineKeyboardButton(text=f"{icons.get(k,'')} {v}", style="primary", callback_data=f"diff_{k}"))
    b.adjust(2)
    b.row(InlineKeyboardButton(text="❌ Bekor", style="danger", callback_data="cancel_create"))
    return b.as_markup()

def visibility_kb():
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🌍 Ommaviy", style="primary",       callback_data="vis_public"))
    b.row(InlineKeyboardButton(text="🔗 Ssilka orqali", style="primary", callback_data="vis_link"))
    b.row(InlineKeyboardButton(text="🔒 Shaxsiy", style="primary",       callback_data="vis_private"))
    b.row(InlineKeyboardButton(text="❌ Bekor", style="danger",          callback_data="cancel_create"))
    return b.as_markup()

def mytest_settings_kb(tid, is_paused=False, is_admin=False):
    """Mening testlarim — test sozlamalari"""
    from handlers.webauth import WEBAPP_URL
    edit_url = f"{WEBAPP_URL}/edit.html?id={tid}"

    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="👁 Ko'rish", style="primary",          callback_data=f"mytest_view_{tid}"))
    b.row(InlineKeyboardButton(
        text="🌐 Tahrirlash (web)", style="primary",
        web_app=WebAppInfo(url=edit_url)          # alohida oyna emas — Mini App ichida ochiladi
    ))
    b.row(
        InlineKeyboardButton(
            text="📨 Testni ulashish", style="primary",
            switch_inline_query_chosen_chat=SwitchInlineQueryChosenChat(
                query=f"test_{tid}",
                allow_user_chats=True,
                allow_bot_chats=False,
                allow_group_chats=True,
                allow_channel_chats=True,
            )
        ),
    )
    b.row(
        InlineKeyboardButton(text="🔍 Demo ulashish", style="primary",      switch_inline_query=f"demo_{tid}"),
    )
    b.row(
        InlineKeyboardButton(text="📊 Kim yechgan", style="primary",        callback_data=f"test_solvers_{tid}_0"),
        InlineKeyboardButton(text="✂️ Bo'lish", style="primary",           callback_data=f"mytest_txt_{tid}"),
    )
    if is_admin:
        b.row(
            InlineKeyboardButton(text="📨 Quiz Poll export", style="primary",
                                 callback_data=f"quiz_poll_export_{tid}"),
        )
    b.row(
        InlineKeyboardButton(
            text="▶️ Davom ettirish" if is_paused else "⏸ To'xtatib qo'yish", style="success" if is_paused else "danger",
            callback_data=f"test_resume_{tid}" if is_paused else f"test_pause_{tid}"
        ),
    )
    b.row(
        InlineKeyboardButton(text="✏️ Nomini o'zgartirish", style="primary", callback_data=f"edit_title_{tid}"),
    )
    b.row(
        InlineKeyboardButton(text="🤖 AI bilan qayta yechish", style="primary", callback_data=f"reai_{tid}"),
    )
    b.row(
        InlineKeyboardButton(text="📄 Yangi fayl yuklash", style="primary",     callback_data=f"reupload_{tid}"),
    )
    b.row(
        InlineKeyboardButton(text="🔄 Urinishlar soni", style="primary", callback_data=f"edit_att_{tid}"),
        InlineKeyboardButton(text="⏱ Poll vaqti", style="primary",         callback_data=f"edit_poll_time_{tid}"),
    )
    b.row(InlineKeyboardButton(text="🔐 Kirish nazorati", style="primary",  callback_data=f"edit_allowed_{tid}"))
    b.row(InlineKeyboardButton(text="🔄 Test turini o'zgartirish", style="primary", callback_data=f"edit_visibility_{tid}"))
    b.row(InlineKeyboardButton(text="🔗 Referal sozlash", style="primary",   callback_data=f"edit_ref_{tid}"))
    b.row(InlineKeyboardButton(text="🗑 Testni o'chirish", style="danger",  callback_data=f"del_mytest_{tid}"))
    b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary",            callback_data="back_to_mytests_cat"))
    return b.as_markup()
