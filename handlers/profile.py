import asyncio
"""👤 PROFIL — Natijalar, Tahlil, Mening testlarim (fan bo'yicha)"""
import logging
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, BufferedInputFile
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import InlineKeyboardButton
from aiogram.exceptions import TelegramBadRequest

from utils.db import (get_user, get_my_tests, get_user_results,
                      get_analysis, get_test_full, get_test_stats_for_user,
                      pause_test, get_test_solvers, get_test_solvers_full)
from utils.states import AllowedUsersState, EditTestTitle, SplitTestSt
from utils.ram_cache import get_test_by_id, get_test_meta, get_test_meta_any
from keyboards.keyboards import main_kb, analysis_kb, mytest_settings_kb, CAT_ICONS, get_cat_icon

log = logging.getLogger(__name__)
router = Router()
PAGE_RES = 7


# ══ PROFIL ═════════════════════════════════════════════════════
@router.message(F.text == "👤 Profil")
async def profile_msg(message: Message):
    await _show_profile(message, message.from_user.id)

@router.callback_query(F.data == "profile")
async def profile_cb(callback: CallbackQuery):
    await callback.answer()
    await _show_profile(callback.message, callback.from_user.id, edit=True)

async def _show_profile(msg, uid, edit=False):
    user = get_user(uid)
    if not user:
        t = "❌ Profil topilmadi. /start ni bosing."
        try:
            if edit: await msg.edit_text(t)
            else:    await msg.answer(t)
        except: pass
        return
    avg   = round(user.get("avg_score",0),1)
    total = user.get("total_tests",0)
    badges= []
    if total >= 1:  badges.append("🥉 Boshliqchi")
    if total >= 10: badges.append("🥈 Tajribali")
    if total >= 50: badges.append("🥇 Ustoz")
    if avg >= 90:   badges.append("🌟 Mukammal")
    if avg >= 80:   badges.append("🔥 A'lochi")
    text = (
        f"👤 <b>SHAXSIY PROFIL</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"👤 Ism: <b>{user.get('name','?')}</b>\n\n"
        f"📋 Yechilgan: <b>{total} ta</b>\n"
        f"📊 O'rtacha: <b>{avg}%</b>\n"
        f"🏅 {('  '.join(badges)) if badges else 'Hali yo\'q'}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━"
    )
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="📋 Natijalarim", style="primary",      callback_data="results_p0"))
    b.row(InlineKeyboardButton(text="🗂 Mening testlarim", style="primary", callback_data="mytests_cats"))
    b.row(InlineKeyboardButton(text="🏠 Asosiy menyu", style="primary",     callback_data="main_menu"))
    try:
        if edit: await msg.edit_text(text, reply_markup=b.as_markup())
        else:    await msg.answer(text, reply_markup=b.as_markup())
    except TelegramBadRequest:
        await msg.answer(text, reply_markup=b.as_markup())


# ══ NATIJALAR ══════════════════════════════════════════════════
@router.message(F.text == "📊 Natijalarim")
async def results_msg(message: Message):
    await _show_results(message, message.from_user.id)

@router.callback_query(F.data.startswith("results_p"))
async def results_page_cb(callback: CallbackQuery):
    await callback.answer()
    await _show_results(callback.message, callback.from_user.id,
                        page=int(callback.data[9:]), edit=True)

async def _show_results(msg, uid, page=0, edit=False):
    all_r = get_user_results(uid)
    if not all_r:
        text = (
            "📭 <b>NATIJALARIM</b>\n━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "Hali test ishlamagansiz.\n📚 Testlar bo'limidan boshlang! 🚀"
        )
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="📚 Testlarga o'tish", style="primary", callback_data="go_tests"))
        b.row(InlineKeyboardButton(text="🏠 Bosh sahifa", style="primary",      callback_data="main_menu"))
        try:
            if edit: await msg.edit_text(text, reply_markup=b.as_markup())
            else:    await msg.answer(text, reply_markup=b.as_markup())
        except TelegramBadRequest:
            await msg.answer(text, reply_markup=b.as_markup())
        return

    total_pg = (len(all_r)+PAGE_RES-1)//PAGE_RES
    page     = max(0, min(page, total_pg-1))
    chunk    = all_r[page*PAGE_RES:(page+1)*PAGE_RES]

    text = (
        f"<b>📋 NATIJALARIM</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"<i>Sahifa {page+1}/{total_pg} | Jami: {len(all_r)} ta</i>\n\n"
    )
    b = InlineKeyboardBuilder()
    for res in chunk:
        tid      = res.get("test_id","")
        meta     = get_test_by_id(tid)
        title    = meta.get("title","?")[:18] if meta else "O'chirilgan test"
        icon     = "✅" if res.get("passed") else "❌"
        last_pct = res.get("last_pct",0)
        best_pct = res.get("best_pct",last_pct)
        att      = res.get("attempts",1)
        all_pcts = res.get("all_pcts",[last_pct])
        dt       = res.get("completed_at","")[:10]
        rid      = res.get("result_id","")
        all_str  = " → ".join(f"{p}%" for p in all_pcts[-5:])
        if len(all_pcts)>5: all_str = f"...{len(all_pcts)-5} oldin | "+all_str
        text += (
            f"{icon} <b>{title}</b>\n"
            f"   📊 {last_pct}% | ⭐ {best_pct}% | 🔄 {att}x | 📅 {dt}\n"
            f"   📈 {all_str}\n\n"
        )
        b.row(InlineKeyboardButton(
            text=f"{icon} {title[:15]} — {last_pct}%", style="primary",
            callback_data=f"res_back_{rid}"
        ))
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", style="primary", callback_data=f"results_p{page-1}"))
    if page < total_pg-1:
        nav.append(InlineKeyboardButton(text="▶️", style="success", callback_data=f"results_p{page+1}"))
    if nav: b.row(*nav)
    b.row(InlineKeyboardButton(text="🏠 Bosh sahifa", style="primary", callback_data="main_menu"))
    try:
        if edit: await msg.edit_text(text, reply_markup=b.as_markup())
        else:    await msg.answer(text, reply_markup=b.as_markup())
    except TelegramBadRequest:
        await msg.answer(text, reply_markup=b.as_markup())


# ══ NATIJA KARTOCHKASI ══════════════════════════════════════════
@router.callback_query(F.data.startswith("res_back_"))
async def result_back_cb(callback: CallbackQuery):
    await callback.answer()
    await _show_result_card(callback, callback.data[9:])

async def _show_result_card(callback, rid):
    uid     = callback.from_user.id
    results = get_user_results(uid)
    res     = next((r for r in results if r.get("result_id")==rid), None)
    if not res:
        return await callback.answer("❌ Natija topilmadi.", show_alert=True)
    tid      = res.get("test_id","")
    meta     = get_test_by_id(tid)
    title    = meta.get("title","?") if meta else "O'chirilgan test"
    all_pcts = res.get("all_pcts",[res.get("last_pct",0)])
    att      = res.get("attempts",1)
    best     = res.get("best_pct",max(all_pcts) if all_pcts else 0)
    avg_s    = round(sum(all_pcts)/len(all_pcts),1) if all_pcts else 0
    last_pct = res.get("last_pct",0)
    passed   = res.get("passed", last_pct>=60)
    ps       = meta.get("passing_score",60) if meta else 60
    all_txt  = "\n".join(
        f"  {'✅' if p>=ps else '❌'} {i+1}-urinish: {p}%"
        for i,p in enumerate(all_pcts)
    )
    text = (
        f"{'✅' if passed else '❌'} <b>TEST NATIJASI</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 <b>{title}</b>\n"
        f"📅 {res.get('completed_at','')[:16]}\n\n"
        f"📊 Oxirgi: <b>{last_pct}%</b> | ⭐ Eng yaxshi: <b>{best}%</b>\n"
        f"📈 O'rtacha: <b>{avg_s}%</b> | 🔄 {att} urinish\n\n"
        f"<b>Barcha urinishlar:</b>\n<code>{all_txt}</code>\n\n"
        f"{'🎉 MUVAFFAQIYATLI!' if passed else '❌ YIQILDINGIZ'}"
    )
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🔍 Oxirgi tahlil", style="primary", callback_data=f"analysis_{rid}_0"))
    if meta:
        b.row(
            InlineKeyboardButton(text="🔄 Qaytadan", style="primary",  callback_data=f"start_test_{tid}"),
            InlineKeyboardButton(text="📊 Quiz Poll", style="primary", callback_data=f"start_poll_{tid}"),
        )
    b.row(InlineKeyboardButton(text="📤 Ulashish", style="primary",    switch_inline_query=f"test_{tid}"))
    b.row(InlineKeyboardButton(text="⬅️ Natijalar", style="primary",   callback_data="results_p0"))
    b.row(InlineKeyboardButton(text="🏠 Bosh sahifa", style="primary", callback_data="main_menu"))
    try:
        await callback.message.edit_text(text, reply_markup=b.as_markup())
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=b.as_markup())


# ══ TAHLIL ═════════════════════════════════════════════════════
@router.callback_query(F.data.startswith("analysis_"))
async def analysis_handler(callback: CallbackQuery):
    await callback.answer()
    parts = callback.data[9:].rsplit("_",1)
    rid   = parts[0]
    page  = int(parts[1]) if len(parts)>1 else 0
    uid   = callback.from_user.id
    det   = get_analysis(uid, rid)
    parts2 = str(rid).split("_",1)
    tid    = parts2[1] if len(parts2)==2 else ""
    snap_title = None
    if not det and tid:
        # RAM da yo'q (2 soatdan keyin / restart) — Statistika kanalidagi JSON dan
        from utils import stats_store
        saved = await stats_store.load_analysis(callback.bot, uid, tid)
        if saved:
            det = saved.get("detailed", [])
            snap_title = saved.get("title")
    if not det:
        return await callback.answer(
            "❌ Tahlil topilmadi.\nFaqat oxirgi yechilgan test tahlili mavjud.",
            show_alert=True
        )
    has_text = any(d.get("question") for d in det)
    test   = {} if has_text else (await get_test_full(tid) if tid else {})
    qs     = test.get("questions",[]) if test else []
    title  = snap_title or (test.get("title","Test") if test else "Test")
    if snap_title is None and tid and has_text:
        _m = get_test_by_id(tid)
        title = (_m or {}).get("title", "Test")
    PG     = 5
    tot    = (len(det)+PG-1)//PG
    page   = max(0, min(page, tot-1))
    chunk  = det[page*PG:(page+1)*PG]
    corr   = sum(1 for d in det if d.get("is_correct"))
    text   = (
        f"📊 <b>{title.upper()} — TAHLIL</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ {corr}/{len(det)} to'g'ri | {page+1}/{tot}\n"
        f"<i>Faqat OXIRGI yechilgan test tahlili</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
    )
    for d in chunk:
        i    = d.get("question_index",0)
        is_c = d.get("is_correct",False)
        u_a  = d.get("user_answer") or "Belgilanmagan"
        c_a  = d.get("correct_answer","?")
        q_o  = qs[i] if i<len(qs) else {}
        q_t  = d.get("question") or q_o.get("question",q_o.get("text",f"{i+1}-savol"))
        expl = d.get("explanation") or q_o.get("explanation","")
        pts  = d.get("earned_points",0)
        mp   = d.get("max_points",1)
        text += f"{'✅' if is_c else '❌'} <b>Savol {i+1}</b> [{pts}/{mp}]\n"
        text += f"<i>{q_t[:90]}{'...' if len(q_t)>90 else ''}</i>\n"
        if not is_c:
            text += f"  👤 <code>{str(u_a)[:45]}</code>\n  🎯 <code>{str(c_a)[:45]}</code>\n"
        else:
            text += f"  ✔️ <code>{str(c_a)[:45]}</code>\n"
        if expl and expl not in ("Izoh kiritilmagan.","Izoh yo'q",""):
            text += f"  💡 <i>{expl[:80]}</i>\n"
        text += "\n"
    try:
        await callback.message.edit_text(text, reply_markup=analysis_kb(rid,page,tot))
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=analysis_kb(rid,page,tot))


# ══ MENING TESTLARIM — FANLAR BO'YICHA ═════════════════════════
@router.message(F.text == "🗂 Mening testlarim")
async def my_tests_msg(message: Message):
    await _show_mytest_cats(message, message.from_user.id)

@router.callback_query(F.data == "mytests_cats")
async def mytests_cats_cb(callback: CallbackQuery):
    await callback.answer()
    await _show_mytest_cats(callback.message, callback.from_user.id, edit=True)

@router.callback_query(F.data == "back_to_mytests")
@router.callback_query(F.data == "back_to_mytests_cat")
async def back_to_mytests(callback: CallbackQuery):
    await callback.answer()
    # Qaysi fanga qaytish kerakligini data dan olamiz agar bo'lsa
    if callback.data == "back_to_mytests_cat":
        # Oldingi cat sahifasiga qaytish
        # FSM state dan cat_name olish imkoni yo'q — fanlar listiga qaytamiz
        pass
    await _show_mytest_cats(callback.message, callback.from_user.id, edit=True)

async def _show_mytest_cats(msg, uid, edit=False):
    tests = get_my_tests(uid)
    if not tests:
        text = (
            "📭 <b>MENING TESTLARIM</b>\n━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "Hali test yaratmagansiz.\n➕ Test Yaratish bo'limidan boshlang!"
        )
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="🏠 Bosh sahifa", style="primary", callback_data="main_menu"))
        try:
            if edit: await msg.edit_text(text, reply_markup=b.as_markup())
            else:    await msg.answer(text, reply_markup=b.as_markup())
        except TelegramBadRequest:
            await msg.answer(text, reply_markup=b.as_markup())
        return

    cats = {}
    for t in tests:
        c = t.get("category") or "Boshqa"
        cats.setdefault(c, 0)
        cats[c] += 1

    sorted_cats = sorted(cats.items(), key=lambda x: x[1], reverse=True)
    text = (
        f"🗂 <b>MENING TESTLARIM — FANLAR</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"<i>Jami: {len(tests)} ta test | {len(cats)} ta fan</i>\n\n"
    )
    b = InlineKeyboardBuilder()
    for cat, cnt in sorted_cats:
        icon  = get_cat_icon(cat)
        text += f"{icon} <b>{cat}</b> — {cnt} ta\n"
        b.row(InlineKeyboardButton(
            text=f"{icon} {cat} — {cnt} ta", style="primary",
            callback_data=f"mycat_{cat[:30]}_0"
        ))
    b.row(InlineKeyboardButton(text="🌟 Hammasi", style="primary",     callback_data="mycat_ALL_0"))
    b.row(InlineKeyboardButton(text="🏠 Bosh sahifa", style="primary", callback_data="main_menu"))
    try:
        if edit: await msg.edit_text(text, reply_markup=b.as_markup())
        else:    await msg.answer(text, reply_markup=b.as_markup())
    except TelegramBadRequest:
        await msg.answer(text, reply_markup=b.as_markup())


# ── Fan ichidagi testlar (5 tadan, to'liq ma'lumot) ━━━━━━━━━━━━━━━━━━━━━━━━
@router.callback_query(F.data.startswith("mycat_"))
async def mycat_cb(callback: CallbackQuery):
    await callback.answer()
    raw      = callback.data[6:]  # "Matematika_0" yoki "ALL_2"
    parts    = raw.rsplit("_",1)
    cat_name = parts[0]
    page     = int(parts[1]) if len(parts)>1 and parts[1].isdigit() else 0
    await _show_mycat_tests(callback.message, callback.from_user.id, cat_name, page, edit=True)

async def _show_mycat_tests(msg, uid, cat_name, page=0, edit=False):
    tests = get_my_tests(uid)
    if cat_name != "ALL":
        tests = [t for t in tests if t.get("category")==cat_name]
    if not tests:
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data="back_to_mytests"))
        try: await msg.edit_text("📭 Bu fanda test yo'q.", reply_markup=b.as_markup())
        except: pass
        return

    PG    = 5
    total = (len(tests)+PG-1)//PG
    page  = max(0, min(page, total-1))
    chunk = tests[page*PG:(page+1)*PG]
    title = "🌟 BARCHA TESTLAR" if cat_name=="ALL" else f"📚 {cat_name.upper()}"
    vis_m = {"public":"🌍 Ommaviy","link":"🔗 Ssilka","private":"🔒 Shaxsiy"}
    diff_m= {"easy":"🟢 Oson","medium":"🟡 O'rtacha","hard":"🔴 Qiyin","expert":"⚡ Ekspert"}

    text = (
        f"<b>{title}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"<i>{len(tests)} ta test | Sahifa {page+1}/{total}</i>\n\n"
    )
    b = InlineKeyboardBuilder()

    for t in chunk:
        tid    = t.get("test_id","")
        t_t    = t.get("title","Nomsiz")
        vis    = vis_m.get(t.get("visibility",""),"")
        diff   = diff_m.get(t.get("difficulty",""),"")
        qc     = t.get("question_count",len(t.get("questions",[])))
        sc     = t.get("solve_count",0)
        avg    = round(t.get("avg_score",0),1)
        ps     = t.get("passing_score",60)
        att_t  = f"{t.get('max_attempts',0)}x" if t.get("max_attempts",0) else "♾"
        tl_t   = f"{t.get('time_limit',0)}daq" if t.get("time_limit",0) else "♾"
        pt_t   = f"{t.get('poll_time',30)}s"
        paused = "⏸ " if t.get("is_paused") else ""
        created= t.get("created_at","")[:10]

        text += (
            f"{'━━━━━━━━━━━━━━━━━━━━━━━━'}\n"
            f"{paused}<b>{t_t}</b> <code>[{tid}]</code>\n"
            f"📁 {t.get('category','')} | {diff}\n"
            f"🔒 {vis}\n"
            f"📋 {qc} savol | ⏱ {tl_t} / Poll: {pt_t}\n"
            f"🎯 O'tish: {ps}% | 🔄 {att_t}\n"
            f"👥 {sc} yechgan | ⭐ {avg}% | 📅 {created}\n\n"
        )
        b.row(InlineKeyboardButton(
            text=f"⚙️ Sozlamalar — {t_t[:20]}", style="primary",
            callback_data=f"mytest_settings_{tid}"
        ))

    # Navigatsiya
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Oldingi", style="primary", callback_data=f"mycat_{cat_name}_{page-1}"))
    if page < total-1:
        nav.append(InlineKeyboardButton(text="Keyingi ▶️", style="success", callback_data=f"mycat_{cat_name}_{page+1}"))
    if nav: b.row(*nav)
    b.row(
        InlineKeyboardButton(text="⬅️ Fanlar", style="primary", callback_data="back_to_mytests"),
        InlineKeyboardButton(text="🏠 Menyu", style="primary",  callback_data="main_menu"),
    )
    try:
        if edit: await msg.edit_text(text, reply_markup=b.as_markup())
        else:    await msg.answer(text, reply_markup=b.as_markup())
    except TelegramBadRequest:
        await msg.answer(text, reply_markup=b.as_markup())


# ══ TEST SOZLAMALARI ═══════════════════════════════════════════
@router.callback_query(F.data.startswith("mytest_settings_"))
async def mytest_settings_cb(callback: CallbackQuery):
    await callback.answer()
    from utils.db import is_test_owner
    tid  = callback.data[16:]
    uid  = callback.from_user.id
    meta = get_test_meta_any(tid)
    if not meta:
        return await callback.answer("❌ Test topilmadi.", show_alert=True)
    from config import ADMIN_IDS
    if not is_test_owner(uid, meta) and uid not in ADMIN_IDS:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)
    await _show_test_settings(callback.message, meta, tid, edit=True, viewer_uid=uid)


async def _show_test_settings(msg, meta, tid, edit=False, viewer_uid=None):
    from config import ADMIN_IDS as _AIDS
    _is_admin = viewer_uid in _AIDS if viewer_uid else False
    vis_m  = {"public":"🌍 Ommaviy","link":"🔗 Ssilka orqali","private":"🔒 Shaxsiy"}
    diff_m = {"easy":"🟢 Oson","medium":"🟡 O'rtacha","hard":"🔴 Qiyin","expert":"⚡ Ekspert"}
    paused = meta.get("is_paused",False)
    att_t  = f"{meta.get('max_attempts',0)} marta" if meta.get("max_attempts",0) else "Cheksiz"
    tl_t   = f"{meta.get('time_limit',0)} daqiqa" if meta.get("time_limit",0) else "Cheksiz"
    text = (
        f"⚙️ <b>TEST SOZLAMALARI</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{'⏸ <b>VAQTINCHA TO\'XTATILGAN</b>\n\n' if paused else ''}"
        f"📝 <b>{meta.get('title','?')}</b>\n"
        f"🆔 Kod: <code>{tid}</code>\n"
        f"📁 Fan: {meta.get('category','')}\n"
        f"📊 Qiyinlik: {diff_m.get(meta.get('difficulty',''),'')}\n"
        f"🔒 Ko'rinish: {vis_m.get(meta.get('visibility',''),'')}\n"
        f"📋 Savollar: <b>{meta.get('question_count',0)} ta</b>\n"
        f"⏱ Vaqt limiti: {tl_t}\n"
        f"⏱ Poll vaqti: {meta.get('poll_time',30)}s/savol\n"
        f"🎯 O'tish foizi: <b>{meta.get('passing_score',60)}%</b>\n"
        f"🔄 Urinishlar: {att_t}\n"
        f"👥 Yechilgan: <b>{meta.get('solve_count',0)} marta</b>\n"
        f"⭐ O'rtacha: <b>{round(meta.get('avg_score',0),1)}%</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━"
    )
    # Kirish nazorati
    allowed = meta.get("allowed_users", [])
    if allowed:
        text += f"\n🔐 <b>Kirish nazorati:</b> {len(allowed)} ta foydalanuvchi"
    else:
        text += "\n🔓 Kirish nazorati: <i>hammaga ochiq</i>"
    kb = mytest_settings_kb(tid, is_paused=paused, is_admin=_is_admin)
    try:
        if edit: await msg.edit_text(text, reply_markup=kb)
        else:    await msg.answer(text, reply_markup=kb)
    except TelegramBadRequest:
        await msg.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("edit_title_"))
async def edit_title_cb(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    tid = callback.data[11:]
    uid = callback.from_user.id
    from config import ADMIN_IDS
    meta = get_test_meta_any(tid)
    if not meta:
        return await callback.answer("❌ Test topilmadi.", show_alert=True)
    if uid != meta.get("creator_id") and uid not in ADMIN_IDS:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)
    await state.set_state(EditTestTitle.waiting_title)
    await state.update_data(edit_title_tid=tid)
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="❌ Bekor", style="danger", callback_data=f"mytest_settings_{tid}"))
    await callback.message.edit_text(
        f"✏️ <b>Yangi nom kiriting</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Hozirgi nom: <b>{meta.get('title','?')}</b>\n\n"
        f"Yangi nomni yozing:",
        reply_markup=b.as_markup()
    )


@router.message(EditTestTitle.waiting_title)
async def edit_title_input(message: Message, state: FSMContext):
    new_title = message.text.strip() if message.text else ""
    if not new_title or len(new_title) > 100:
        return await message.answer("❌ Nom 1-100 belgi bo'lishi kerak.")
    d   = await state.get_data()
    tid = d.get("edit_title_tid", "")
    await state.clear()
    if not tid:
        return await message.answer("❌ Test topilmadi.")
    from utils.ram_cache import update_test_meta, get_test_meta
    from utils import tg_db
    update_test_meta(tid, {"title": new_title})
    try:
        await tg_db.update_test_meta_tg(tid, {"title": new_title})
    except Exception as e:
        log.error(f"edit_title TG save xato: {e}")
    meta = get_test_meta_any(tid) or {}
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⚙️ Sozlamalar", style="primary", callback_data=f"mytest_settings_{tid}"))
    b.row(InlineKeyboardButton(text="⬅️ Mening testlarim", style="primary", callback_data="back_to_mytests"))
    await message.answer(
        f"✅ <b>Test nomi o'zgartirildi!</b>\n\n"
        f"📝 Yangi nom: <b>{new_title}</b>\n"
        f"🆔 <code>{tid}</code>",
        reply_markup=b.as_markup()
    )


@router.callback_query(F.data.startswith("edit_visibility_"))
async def edit_visibility_cb(callback: CallbackQuery):
    """Test yaratuvchisi yoki admin uchun test ko'rinishini o'zgartirish."""
    await callback.answer()
    tid = callback.data[len("edit_visibility_"):]
    uid = callback.from_user.id
    meta = get_test_meta_any(tid)
    if not meta:
        return await callback.answer("❌ Test topilmadi.", show_alert=True)

    from config import ADMIN_IDS
    if uid != meta.get("creator_id") and uid not in ADMIN_IDS:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    current = meta.get("visibility", "private")
    labels = {
        "public": "🌍 Ommaviy",
        "link": "🔗 Ssilka orqali",
        "private": "🔒 Shaxsiy",
    }
    b = InlineKeyboardBuilder()
    for key in ("public", "link", "private"):
        mark = "✅ " if key == current else ""
        b.row(InlineKeyboardButton(
            text=f"{mark}{labels[key]}", style="primary",
            callback_data=f"set_visibility_{tid}_{key}"
        ))
    b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data=f"mytest_settings_{tid}"))

    await callback.message.edit_text(
        "🔄 <b>TEST TURINI O'ZGARTIRISH</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📝 Test: <b>{meta.get('title', tid)}</b>\n"
        f"Hozirgi tur: <b>{labels.get(current, current)}</b>\n\n"
        "Qaysi turda bo'lishini tanlang:",
        reply_markup=b.as_markup()
    )


@router.callback_query(F.data.startswith("set_visibility_"))
async def set_visibility_cb(callback: CallbackQuery):
    """Tanlangan test turini RAM va Supabase meta'siga saqlaydi."""
    raw = callback.data[len("set_visibility_"):]
    try:
        tid, new_visibility = raw.rsplit("_", 1)
    except ValueError:
        return await callback.answer("❌ Noto'g'ri test turi.", show_alert=True)

    uid = callback.from_user.id
    meta = get_test_meta_any(tid)
    if not meta:
        return await callback.answer("❌ Test topilmadi.", show_alert=True)

    from config import ADMIN_IDS
    if uid != meta.get("creator_id") and uid not in ADMIN_IDS:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    if new_visibility not in ("public", "link", "private"):
        return await callback.answer("❌ Noto'g'ri test turi.", show_alert=True)

    # Yaratishdagi mavjud siyosat saqlanadi: ommaviy test faqat Teacher/Admin.
    if new_visibility == "public":
        from utils.roles import can_create_public_test
        if not can_create_public_test(uid, ADMIN_IDS):
            return await callback.answer(
                "🔒 Ommaviy test faqat Teacher va Admin uchun.",
                show_alert=True
            )

    labels = {
        "public": "🌍 Ommaviy",
        "link": "🔗 Ssilka orqali",
        "private": "🔒 Shaxsiy",
    }

    # Avval RAMdagi aktiv meta yangilanadi — joriy bot jarayonida darhol kuchga kiradi.
    from utils.ram_cache import update_test_meta
    update_test_meta(tid, {"visibility": new_visibility})

    # Mavjud Supabase saqlash qatlamidan foydalanamiz; boshqa test maydonlariga tegilmaydi.
    try:
        from utils import tg_db
        await tg_db.update_test_meta_tg(tid, {"visibility": new_visibility})
    except Exception as e:
        log.error(f"set_visibility TG save xato: {e}")

    await callback.answer("✅ Test turi o'zgartirildi!")
    meta = get_test_meta_any(tid) or {**meta, "visibility": new_visibility}
    await _show_test_settings(
        callback.message, meta, tid, edit=True, viewer_uid=uid
    )


@router.callback_query(F.data.startswith("edit_att_"))
async def edit_att_cb(callback: CallbackQuery):
    await callback.answer()
    tid = callback.data[9:]
    b = InlineKeyboardBuilder()
    for a in [1, 2, 3, 5, 10]:
        b.add(InlineKeyboardButton(text=f"🔄 {a}x", style="primary", callback_data=f"set_att_{tid}_{a}"))
    b.adjust(3)
    b.row(InlineKeyboardButton(text="♾ Cheksiz", style="primary", callback_data=f"set_att_{tid}_0"))
    b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data=f"mytest_settings_{tid}"))
    await callback.message.edit_text(
        "<b>🔄 Urinishlar sonini ozgartirish</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "Har foydalanuvchi necha marta ishlashi mumkin?",
        reply_markup=b.as_markup()
    )


@router.callback_query(F.data.startswith("set_att_"))
async def set_att_cb(callback: CallbackQuery):
    await callback.answer()
    parts   = callback.data.split("_")
    new_att = int(parts[-1])
    tid     = "_".join(parts[2:-1])
    from utils.ram_cache import update_test_meta, get_test_meta
    from utils import tg_db
    update_test_meta(tid, {"max_attempts": new_att})
    asyncio.create_task(tg_db.update_test_meta_tg(tid, {"max_attempts": new_att}))
    att_t = f"{new_att} marta" if new_att else "Cheksiz"
    meta  = get_test_meta_any(tid) or {}
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data=f"mytest_settings_{tid}"))
    await callback.message.edit_text(
        f"✅ <b>Urinishlar soni yangilandi!</b>\n\n"
        f"🔄 Urinish: <b>{att_t}</b>\n"
        f"📝 Test: {meta.get('title', tid)}",
        reply_markup=b.as_markup()
    )


@router.callback_query(F.data.startswith("edit_poll_time_"))
async def edit_poll_time_cb(callback: CallbackQuery):
    await callback.answer()
    tid  = callback.data[15:]
    meta = get_test_meta_any(tid) or {}
    cur  = meta.get("poll_time", 30)
    b    = InlineKeyboardBuilder()
    for sec in [10, 15, 20, 30, 45, 60, 90, 120]:
        mark = "✅ " if sec == cur else ""
        b.add(InlineKeyboardButton(
            text=f"{mark}{sec}s", style="primary",
            callback_data=f"set_poll_time_{tid}_{sec}"
        ))
    b.adjust(4)
    b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data=f"mytest_settings_{tid}"))
    try:
        await callback.message.edit_text(
            f"⏱ <b>POLL VAQTINI O'ZGARTIRISH</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Test: <b>{meta.get('title', tid)}</b>\n"
            f"Hozir: <b>{cur}s</b>/savol\n\n"
            f"Har savol uchun necha sekund berilsin?",
            reply_markup=b.as_markup()
        )
    except Exception as e:
        await callback.message.answer(str(e))


@router.callback_query(F.data.startswith("set_poll_time_"))
async def set_poll_time_cb(callback: CallbackQuery):
    await callback.answer()
    parts    = callback.data.split("_")
    # format: set_poll_time_TID_SEC
    new_sec  = int(parts[-1])
    tid      = "_".join(parts[3:-1])
    from utils.ram_cache import update_test_meta
    from utils import tg_db
    update_test_meta(tid, {"poll_time": new_sec})
    # TG indexda va test_XXX.json da ham yangilash
    async def _save_poll_time():
        try:
            await tg_db.update_test_meta_tg(tid, {"poll_time": new_sec})
            # test_XXX.json ni ham qayta yozish (to'liq fayl)
            test = await tg_db.get_test_full(tid)
            if test and test.get("questions"):
                test["poll_time"] = new_sec
                await tg_db.save_test_full(test)
        except Exception as e:
            log.error(f"set_poll_time TG save xato: {e}")
    asyncio.create_task(_save_poll_time())
    meta = get_test_meta_any(tid) or {}
    b    = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⚙️ Sozlamalar", style="primary", callback_data=f"mytest_settings_{tid}"))
    b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data=f"edit_poll_time_{tid}"))
    try:
        await callback.message.edit_text(
            f"✅ <b>Poll vaqti o'zgartirildi!</b>\n\n"
            f"⏱ Yangi vaqt: <b>{new_sec}s</b>/savol\n"
            f"📝 Test: {meta.get('title', tid)}",
            reply_markup=b.as_markup()
        )
    except Exception: pass


# ══ KIRISH NAZORATI ═══════════════════════════════════════════

@router.callback_query(F.data.startswith("edit_allowed_"))
async def edit_allowed_cb(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    tid  = callback.data[13:]
    uid  = callback.from_user.id
    meta = get_test_meta_any(tid) or {}
    from config import ADMIN_IDS

    # Ruxsat: o'z testi yoki admin
    if uid not in ADMIN_IDS and meta.get("creator_id") != uid:
        return await callback.answer("⚠️ Faqat o'z testingizni sozlay olasiz!", show_alert=True)

    allowed = meta.get("allowed_users", [])
    allowed_txt = ", ".join(str(i) for i in allowed) if allowed else "Yo'q"

    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="➕ ID qo'shish", style="success",   callback_data=f"allowed_add_{tid}"))
    if allowed:
        b.row(InlineKeyboardButton(text="➖ ID o'chirish", style="primary", callback_data=f"allowed_del_{tid}"))
        b.row(InlineKeyboardButton(text="🔄 Ro'yxatni almashtirish", style="primary", callback_data=f"allowed_replace_{tid}"))
        b.row(InlineKeyboardButton(text="🔓 Hammaga ochish", style="primary", callback_data=f"allowed_clear_{tid}"))
    b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data=f"mytest_settings_{tid}"))

    status = f"🔐 <b>Qulflangan</b> — {len(allowed)} ta foydalanuvchi" if allowed else "🔓 <b>Hammaga ochiq</b>"
    ids_txt = "\n".join(f"• <code>{i}</code>" for i in allowed) if allowed else "<i>Ro'yxat bo'sh</i>"
    try:
        await callback.message.edit_text(
            f"🔐 <b>KIRISH NAZORATI</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📝 <b>{meta.get('title', tid)}</b>\n"
            f"Holat: {status}\n\n"
            f"<b>Ruxsat etilgan IDlar:</b>\n"
            f"{ids_txt}",
            reply_markup=b.as_markup()
        )
    except TelegramBadRequest:
        await callback.message.answer(
            f"🔐 Kirish nazorati: {status}",
            reply_markup=b.as_markup()
        )


@router.callback_query(F.data.startswith("allowed_clear_"))
async def allowed_clear_cb(callback: CallbackQuery):
    await callback.answer()
    tid  = callback.data[14:]
    uid  = callback.from_user.id
    meta = get_test_meta_any(tid) or {}
    from config import ADMIN_IDS
    from utils.roles import get_role, ROLE_LEVELS
    if uid not in ADMIN_IDS and meta.get("creator_id") != uid:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    from utils.ram_cache import update_test_meta
    from utils import tg_db
    update_test_meta(tid, {"allowed_users": []})
    tg_db.mark_stats_dirty()
    async def _clear_allowed():
        try:
            await tg_db.update_test_meta_tg(tid, {"allowed_users": []})
        except Exception as e:
            log.error(f"allowed_clear TG save xato: {e}")
    asyncio.create_task(_clear_allowed())
    await callback.answer("🔓 Hammaga ochildi!", show_alert=True)
    await edit_allowed_cb(callback)


@router.callback_query(F.data.startswith("allowed_del_"))
async def allowed_del_cb(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    tid  = callback.data[12:]
    uid  = callback.from_user.id
    meta = get_test_meta_any(tid) or {}
    from config import ADMIN_IDS
    from utils.roles import get_role, ROLE_LEVELS
    if uid not in ADMIN_IDS and meta.get("creator_id") != uid:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    await state.set_state(AllowedUsersState.waiting_ids)
    await state.update_data(allowed_tid=tid, allowed_mode="delete")
    allowed = meta.get("allowed_users", [])
    cur_txt = ", ".join(str(i) for i in allowed) if allowed else "yo'q"
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="❌ Bekor", style="danger", callback_data=f"edit_allowed_{tid}"))
    try:
        await callback.message.edit_text(
            f"➖ <b>ID O'CHIRISH</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Hozirgi ro'yxat:\n<code>{cur_txt}</code>\n\n"
            f"O'chirmoqchi bo'lgan IDlarni yuboring:\n"
            f"<code>1919293828, 1728393992</code>",
            reply_markup=b.as_markup()
        )
    except TelegramBadRequest:
        await callback.message.answer("O'chirmoqchi IDlarni yuboring:", reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("allowed_replace_"))
async def allowed_replace_cb(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    tid  = callback.data[16:]
    uid  = callback.from_user.id
    meta = get_test_meta_any(tid) or {}
    from config import ADMIN_IDS
    from utils.roles import get_role, ROLE_LEVELS
    if uid not in ADMIN_IDS and meta.get("creator_id") != uid:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    await state.set_state(AllowedUsersState.waiting_ids)
    await state.update_data(allowed_tid=tid, allowed_mode="replace")
    allowed = meta.get("allowed_users", [])
    cur_txt = ", ".join(str(i) for i in allowed) if allowed else "yo'q"
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="❌ Bekor", style="danger", callback_data=f"edit_allowed_{tid}"))
    try:
        await callback.message.edit_text(
            f"🔄 <b>RO'YXATNI ALMASHTIRISH</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Hozirgi: <code>{cur_txt}</code>\n\n"
            f"Yangi IDlarni yuboring (eskisi o'chadi):\n"
            f"<code>1919293828, 1728393992, 18283837</code>",
            reply_markup=b.as_markup()
        )
    except TelegramBadRequest:
        await callback.message.answer("Yangi IDlarni yuboring:", reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("allowed_add_"))
async def allowed_add_cb(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    tid = callback.data[12:]
    uid = callback.from_user.id
    meta = get_test_meta_any(tid) or {}
    from config import ADMIN_IDS
    from utils.roles import get_role, ROLE_LEVELS
    role = get_role(uid)
    is_admin = uid in ADMIN_IDS
    is_teacher = ROLE_LEVELS.get(role, 0) >= ROLE_LEVELS["teacher"]
    if not is_admin and not is_teacher:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)
    if is_teacher and not is_admin and meta.get("creator_id") != uid:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    await state.set_state(AllowedUsersState.waiting_ids)
    await state.update_data(allowed_tid=tid, allowed_mode="add")
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="❌ Bekor", style="danger", callback_data=f"edit_allowed_{tid}"))
    allowed = meta.get("allowed_users", [])
    cur_txt = ", ".join(str(i) for i in allowed) if allowed else "hali yo'q"
    try:
        await callback.message.edit_text(
            f"➕ <b>ID QO'SHISH</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Hozirgi ro'yxat: <code>{cur_txt}</code>\n\n"
            f"Qo'shmoqchi bo'lgan IDlarni yuboring:\n"
            f"<code>1919293828, 1728393992</code>\n\n"
            f"<i>Yangi IDlar mavjud ro'yxatga qo'shiladi</i>",
            reply_markup=b.as_markup()
        )
    except TelegramBadRequest:
        await callback.message.answer("IDlarni yuboring:", reply_markup=b.as_markup())


@router.message(AllowedUsersState.waiting_ids)
async def allowed_ids_received(message: Message, state: FSMContext):
    import re
    d    = await state.get_data()
    tid  = d.get("allowed_tid", "")
    mode = d.get("allowed_mode", "add")   # add | replace | delete
    await state.clear()

    raw_ids = re.findall(r"\d{5,12}", message.text or "")
    new_ids = [int(i) for i in raw_ids]

    if not new_ids:
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="🔄 Qayta", style="primary", callback_data=f"edit_allowed_{tid}"))
        return await message.answer(
            "❌ Hech qanday to'g'ri ID topilmadi.\n"
            "ID 5-12 xonali raqam bo'lishi kerak.",
            reply_markup=b.as_markup()
        )

    from utils.ram_cache import update_test_meta, get_test_meta as _gtm
    from utils import tg_db
    import asyncio

    meta    = _gtm(tid) or {}
    current = meta.get("allowed_users", [])

    if mode == "add":
        result = list(dict.fromkeys(current + new_ids))   # Dublikat yo'q
        action = f"➕ {len(new_ids)} ta ID qo'shildi"
    elif mode == "replace":
        result = new_ids
        action = f"🔄 Ro'yxat almashtirildi"
    elif mode == "delete":
        result = [i for i in current if i not in new_ids]
        removed = len(current) - len(result)
        action = f"➖ {removed} ta ID o'chirildi"
    else:
        result = new_ids
        action = "✅ Saqlandi"

    update_test_meta(tid, {"allowed_users": result})
    tg_db.mark_stats_dirty()
    async def _save_allowed():
        try:
            await tg_db.update_test_meta_tg(tid, {"allowed_users": result})
        except Exception as e:
            log.error(f"allowed_ids TG save xato: {e}")
    asyncio.create_task(_save_allowed())

    status  = f"🔐 {len(result)} ta foydalanuvchi" if result else "🔓 Hammaga ochiq"
    ids_txt = ", ".join(str(i) for i in result) if result else "yo'q"
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🔐 Kirish nazorati", style="primary", callback_data=f"edit_allowed_{tid}"))
    b.row(InlineKeyboardButton(text="⚙️ Sozlamalar", style="primary",      callback_data=f"mytest_settings_{tid}"))
    await message.answer(
        f"✅ <b>{action}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 {meta.get('title', tid)}\n"
        f"Holat: {status}\n"
        f"<code>{ids_txt[:200]}</code>",
        reply_markup=b.as_markup()
    )


@router.callback_query(F.data.startswith("mytest_view_"))
async def my_test_view(callback: CallbackQuery):
    await callback.answer()
    tid  = callback.data[12:]
    uid  = callback.from_user.id
    test = get_test_by_id(tid) or await get_test_full(tid)
    if not test:
        return await callback.message.answer("❌ Test topilmadi.")
    from handlers.start import _send_test_card
    await _send_test_card(callback, test, tid, viewer_uid=uid, edit=True)


# ── Raqamli emoji yordamchisi ─────────────────────────────────
def _num_to_emoji(n: int) -> str:
    """1 → 1️⃣  10 → 🔟  11 → 1️⃣1️⃣"""
    _D = {"0":"0️⃣","1":"1️⃣","2":"2️⃣","3":"3️⃣","4":"4️⃣",
          "5":"5️⃣","6":"6️⃣","7":"7️⃣","8":"8️⃣","9":"9️⃣"}
    if n == 10: return "🔟"
    if n == 100: return "💯"
    return "".join(_D.get(c, c) for c in str(n))


# ── FSM: testni bo'lish ────────────────────────────────────────


@router.callback_query(F.data.startswith("mytest_txt_"))
async def mytest_split_ask(callback: CallbackQuery, state: FSMContext):
    """Bo'lish tugmasi bosildi — nechtaga bo'lishni so'raymiz."""
    await callback.answer()
    tid  = callback.data[11:]
    meta = get_test_meta_any(tid)
    if not meta:
        return await callback.answer("❌ Test topilmadi.", show_alert=True)
    uid  = callback.from_user.id
    from config import ADMIN_IDS
    if uid != meta.get("creator_id") and uid not in ADMIN_IDS:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    qc = meta.get("question_count", 0) or 0
    await state.set_state(SplitTestSt.waiting_count)
    await state.update_data(split_tid=tid)

    b = InlineKeyboardBuilder()
    # Qulay tezkor tugmalar
    for n in [2, 3, 4, 5, 10]:
        if qc >= n * 2:
            b.button(text=f"{n} qismga", callback_data=f"split_do_{tid}_{n}")
    b.adjust(3)
    b.row(InlineKeyboardButton(text="❌ Bekor", style="danger", callback_data=f"mytest_settings_{tid}"))

    await callback.message.answer(
        f"✂️ <b>Testni bo'lish</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 <b>{meta.get('title')}</b>\n"
        f"📋 Jami: <b>{qc} ta savol</b>\n\n"
        f"Nechta qismga bo'lishni tanlang yoki raqam yozing\n"
        f"<i>(masalan: 3 — har qismda ~{qc//3 if qc else '?'} ta savol)</i>",
        reply_markup=b.as_markup()
    )


@router.callback_query(F.data.startswith("split_do_"))
async def split_do_cb(callback: CallbackQuery, state: FSMContext):
    """Tezkor tugma orqali bo'lish."""
    await callback.answer("⏳ Bo'linmoqda...")
    await state.clear()
    parts = callback.data.split("_")   # split_do_TID_N
    tid   = parts[2]
    n     = int(parts[3])
    await _do_split(callback.message, callback.from_user, tid, n)


@router.message(SplitTestSt.waiting_count)
async def split_count_input(message: Message, state: FSMContext):
    """Raqam kiritildi."""
    data = await state.get_data()
    tid  = data.get("split_tid", "")
    text = message.text.strip() if message.text else ""
    if not text.isdigit() or int(text) < 2:
        return await message.answer("❌ Kamida 2 kiriting yoki /bekor")
    n = int(text)
    meta = get_test_meta_any(tid)
    qc   = meta.get("question_count", 0) if meta else 0
    if n > qc // 2:
        return await message.answer(f"❌ Maksimal {qc // 2} qismga bo'lish mumkin ({qc} savol bor)")
    await state.clear()
    await _do_split(message, message.from_user, tid, n)


async def _do_split(msg, user, tid: str, n: int):
    """Asosiy split logikasi — n ta yangi test yaratadi."""
    from utils.db import create_test
    from keyboards.keyboards import test_created_kb

    # To'liq testni yuklash
    test = await get_test_full(tid) or get_test_by_id(tid)
    if not test or not test.get("questions"):
        return await msg.answer("❌ Test topilmadi yoki savollar yo'q.")

    qs      = test["questions"]
    total   = len(qs)
    title   = test.get("title", "Test")
    cat     = test.get("category", "Boshqa")

    # Asl test sozlamalari — barchasi meros
    base = {
        "category":      cat,
        "difficulty":    test.get("difficulty", "medium"),
        "visibility":    test.get("visibility", "public"),
        "time_limit":    test.get("time_limit", 0),
        "poll_time":     test.get("poll_time", 30),
        "passing_score": test.get("passing_score", 60),
        "max_attempts":  test.get("max_attempts", 0),
    }

    # Savollarni n ta teng qismga bo'lish
    size   = (total + n - 1) // n   # ceiling division
    chunks = [qs[i*size:(i+1)*size] for i in range(n)]
    chunks = [c for c in chunks if c]  # bo'sh qismlarni olib tashlash
    real_n = len(chunks)

    info = await msg.answer(
        f"⏳ <b>{real_n} ta yangi test yaratilmoqda...</b>\n"
        f"📝 <i>{title}</i> — {total} savol → {real_n} qism"
    )

    created_tids = []
    for i, chunk in enumerate(chunks):
        from_q = i * size + 1
        to_q   = min((i + 1) * size, total)

        # Nom: "Test nomi 1️⃣➖🔟" kabi
        from_e = _num_to_emoji(from_q)
        to_e   = _num_to_emoji(to_q)
        part_title = f"{title} {from_e}➖{to_e}"

        td = {**base, "title": part_title, "questions": chunk}
        new_tid = await create_test(
            user.id, td,
            creator_name=user.full_name or "",
            creator_username=user.username or "",
        )
        created_tids.append((new_tid, part_title, len(chunk)))

    # Natija xabari
    bu   = (await msg.bot.get_me()).username
    text = (
        f"✅ <b>Test muvaffaqiyatli bo'lindi!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 Asl test: <b>{title}</b> ({total} savol)\n"
        f"✂️ Bo'laklari: <b>{real_n} ta</b>\n"
        f"📁 Fan: {cat}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
    )
    for new_tid, part_title, qcount in created_tids:
        link = f"https://t.me/{bu}?start={new_tid}"
        text += f"\n📌 <b>{part_title}</b>\n"
        text += f"   🆔 <code>{new_tid}</code> | 📋 {qcount} savol\n"
        text += f"   🔗 <code>{link}</code>\n"

    # Har bir yangi test uchun alohida xabar (test_created_kb bilan)
    try:
        await info.delete()
    except Exception:
        pass

    await msg.answer(text)

    for new_tid, part_title, _ in created_tids:
        await msg.answer(
            f"🎉 <b>{part_title}</b>\n🆔 <code>{new_tid}</code>\n\n👇 Boshlash usulini tanlang:",
            reply_markup=test_created_kb(new_tid, bu)
        )




# ── Admin: Quiz Poll export (raqamsiz) ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@router.callback_query(F.data.startswith("quiz_poll_export_"))
async def quiz_poll_export(callback: CallbackQuery, state: FSMContext):
    """
    Admin uchun: testni @quiz bot uchun raqamsiz poll formatida yuboradi.
    Har bir savol alohida poll — raqam va [X/Y] belgisi yo'q.
    Faqat savol matni + variantlar.
    """
    from config import ADMIN_IDS
    uid = callback.from_user.id
    if uid not in ADMIN_IDS:
        return await callback.answer("⚠️ Faqat admin!", show_alert=True)

    await callback.answer("⏳ Poll export tayyorlanmoqda...")
    tid  = callback.data[17:]
    test = await get_test_full(tid) or get_test_by_id(tid)
    if not test or not test.get("questions"):
        return await callback.message.answer("❌ Test topilmadi yoki savollar yo'q.")

    qs    = test.get("questions", [])
    title = test.get("title", tid)
    total = len(qs)

    # Kirish xabari
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⏹ Bekor qilish", style="danger", callback_data="quiz_poll_cancel"))
    info = await callback.message.answer(
        f"📨 <b>Quiz Poll export</b>\n\n"
        f"📝 {title}\n"
        f"📋 {total} ta savol yuborilmoqda...\n\n"
        f"<i>Har bir savol alohida poll sifatida yuboriladi.</i>",
        reply_markup=b.as_markup()
    )

    import re as _re, random as _rnd, copy as _cp, asyncio as _aio

    def _strip(o): return _re.sub(r"^[A-Ha-h]\s*[).]\s*", "", str(o)).strip()
    def _clean_q(t): return _re.sub(r"^\[\d+/\d+\]\s*", "", str(t)).strip()

    sent = 0
    for i, q in enumerate(qs):
        from utils.poll_safe import sanitize_poll, sanitize_explanation, split_long_question
        # Savol matni — raqamsiz
        qtxt = _clean_q(q.get("question", q.get("q", q.get("text", "Savol?"))))

        # Variantlar — prefiks olib tashlanadi
        raw_opts = q.get("options", [])
        opts = [_strip(o) for o in raw_opts]

        if len([o for o in opts if o]) < 2:
            continue

        # To'g'ri javob indeksini aniqlash
        corr = q.get("correct", q.get("correct_index", 0))
        if isinstance(corr, int):
            ci = corr
        else:
            m  = _re.match(r"^([A-Za-z])", str(corr).strip())
            ci = (ord(m.group(1).upper()) - ord("A")) if m else 0

        # Rasm bo'lsa — poll oldidan yuborish
        photo_id = q.get("photo") or q.get("image") or None
        if photo_id:
            try:
                await callback.bot.send_photo(uid, photo_id)
                await _aio.sleep(0.3)
            except Exception as e:
                log.error(f"Quiz eksport rasm xato {i}: {e}")

        # Savol matni uzun bo'lsa — to'liq matnni alohida xabar qilib
        # yuboramiz, poll'ga esa qisqa sarlavha ketadi.
        full_text, poll_qtxt = split_long_question(qtxt)
        if full_text:
            try:
                await callback.bot.send_message(uid, full_text)
                await _aio.sleep(0.3)
            except Exception as e:
                log.error(f"Uzun savol matnini yuborishda xato {i}: {e}")

        # ── Telegram cheklovlariga moslab xavfsizlantirish ──
        qtxt, opts, ci = sanitize_poll(qtxt, opts, ci)
        if full_text:
            qtxt = poll_qtxt
        expl = sanitize_explanation(q.get("explanation"))

        try:
            await callback.bot.send_poll(
                chat_id=uid,
                question=qtxt,
                options=opts,
                type="quiz",
                correct_option_id=ci,
                explanation=expl,
                is_anonymous=False,
                open_period=None,       # Vaqt limiti yo'q
                protect_content=False,  # Forward qilish uchun
            )
            sent += 1
            await _aio.sleep(0.3)
        except Exception as e:
            log.error(f"Quiz poll export xato {i}: {e}")
            await _aio.sleep(1)

    try:
        await info.edit_text(
            f"✅ <b>Quiz Poll export tugadi!</b>\n\n"
            f"📝 {title}\n"
            f"✅ Yuborildi: <b>{sent}/{total}</b> ta poll\n\n"
            f"<i>Yuqoridagi polllarni @quiz botiga forward qiling.</i>"
        )
    except Exception: pass


@router.callback_query(F.data == "quiz_poll_cancel")
async def quiz_poll_cancel(callback: CallbackQuery):
    await callback.answer("Bekor qilindi.")
    try:
        await callback.message.edit_text("❌ Quiz Poll export bekor qilindi.")
    except Exception: pass


# ── Admin: Forward/Screenshot rejimi ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

@router.callback_query(F.data == "admin_forward_mode")
async def admin_forward_mode(callback: CallbackQuery, state: FSMContext):
    """Admin boshqa kanalga/guruhga xabarlarni yuborish rejimi"""
    from config import ADMIN_IDS
    if callback.from_user.id not in ADMIN_IDS:
        return await callback.answer("⚠️ Faqat admin!", show_alert=True)
    await callback.answer()

    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="❌ Chiqish", style="danger", callback_data="exit_forward_mode"))
    try:
        await callback.message.edit_text(
            "📨 <b>Forward rejimi</b>\n\n"
            "Xabar, rasm, video, hujjat yuboring.\n"
            "Bot ularni <b>protect_content=False</b> bilan qayta yuboradi —\n"
            "ya'ni screenshot va forward qilish imkoni ochiladi.\n\n"
            "Qaysi chat ID ga yuborishni ko'rsating yoki\n"
            "/cancel deb yozing.",
            reply_markup=b.as_markup()
        )
    except Exception: pass

# ── Test o'chirish (faqat mening testlarim dan) ━━━━━━━━━━━━━━━━━━━━━━━━
@router.callback_query(F.data.startswith("del_mytest_") & ~F.data.startswith("del_mytest_ok_"))
async def del_mytest_confirm(callback: CallbackQuery):
    tid  = callback.data[11:]
    uid  = callback.from_user.id
    from utils import ram_cache as ram
    from utils.db import is_test_owner
    meta = ram.get_test_meta_any(tid)
    if not meta:
        try:
            from utils import tg_db
            full = await tg_db.get_test_full(tid)
            if full:
                meta = {k: v for k, v in full.items() if k != "questions"}
                ram.add_test_meta(meta)
        except Exception:
            pass
    if not meta:
        return await callback.answer("❌ Test topilmadi. Sahifani yangilang.", show_alert=True)
    from config import ADMIN_IDS
    is_admin = uid in ADMIN_IDS
    is_owner = is_test_owner(uid, meta)
    if not is_admin and not is_owner:
        return await callback.answer("⚠️ Faqat test egasi o'chira oladi!", show_alert=True)
    await callback.answer()
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="✅ Ha, o'chirish", style="success", callback_data=f"del_mytest_ok_{tid}"),
        InlineKeyboardButton(text="❌ Yo'q", style="danger",          callback_data=f"mytest_settings_{tid}"),
    )
    note = "Test <b>butunlay o'chiriladi</b> (Admin)." if is_admin else \
           "Test sizning ro'yxatingizdan <b>yashiriladi</b>.\nAdmin ko'rishda qoladi."
    try:
        await callback.message.edit_text(
            f"⚠️ <b>O'CHIRISH TASDIQLASH</b>\n\n"
            f"📝 {meta.get('title','?')} [{tid}]\n\n"
            f"{note}\n"
            f"Bu amalni qaytarib bo'lmaydi!",
            reply_markup=b.as_markup()
        )
    except TelegramBadRequest:
        await callback.message.answer(
            f"⚠️ {meta.get('title','?')} [{tid}] ni o'chirilsinmi?",
            reply_markup=b.as_markup()
        )

@router.callback_query(F.data.startswith("del_mytest_ok_"))
async def del_mytest_exec(callback: CallbackQuery):
    await callback.answer("⏳ O'chirilmoqda...")
    tid  = callback.data[14:]
    uid  = callback.from_user.id
    from utils import ram_cache as ram
    from utils.db import is_test_owner
    meta = ram.get_test_meta_any(tid)
    if not meta:
        try:
            from utils import tg_db
            full = await tg_db.get_test_full(tid)
            if full:
                meta = {k: v for k, v in full.items() if k != "questions"}
                ram.add_test_meta(meta)
        except Exception:
            pass
    from config import ADMIN_IDS
    is_admin = uid in ADMIN_IDS
    is_owner = is_test_owner(uid, meta)
    if not is_admin and not is_owner:
        return await callback.answer("⚠️ Faqat test egasi o'chira oladi!", show_alert=True)
    title = (meta or {}).get("title", "?")
    try:
        if is_admin:
            from utils.db import delete_test
            await delete_test(tid)
            done = not ram.get_test_meta_any(tid)            # haqiqatan RAM dan yo'qoldimi
            result_text = (
                f"✅ <b>{title}</b> butunlay o'chirildi.\n🗑 Bazadan, RAMdan, TG dan tozalandi."
                if done else
                f"❌ <b>{title}</b> to'liq o'chirilmadi. Qayta urinib ko'ring yoki /delete {tid}")
        else:
            from utils.db import creator_delete_test
            await creator_delete_test(tid)
            hidden = bool((ram.get_test_meta_any(tid) or {}).get("is_deleted"))
            result_text = (
                f"✅ <b>{title}</b> sizning ro'yxatingizdan yashirildi.\nℹ️ Admin ko'rishda qoladi."
                if hidden else
                f"❌ <b>{title}</b> o'chirilmadi (saqlashda xato). Qayta urinib ko'ring.")
    except Exception as e:
        log.error("del_mytest_exec(%s): %s", tid, e)
        result_text = f"❌ O'chirishda xato: <code>{str(e)[:150]}</code>\nQayta urinib ko'ring."
    try:
        await callback.message.edit_text(result_text)
    except Exception:
        try:
            await callback.message.answer(result_text)
        except Exception:
            pass
    await _show_mytest_cats(callback.message, uid)

# ── Kim yechgan ━━━━━━━━━━━━━━━━━━━━━━━━
@router.callback_query(F.data.startswith("test_solvers_"))
async def test_solvers_cb(callback: CallbackQuery):
    await callback.answer()
    parts = callback.data[13:].rsplit("_",1)
    tid   = parts[0]
    page  = int(parts[1]) if len(parts)>1 else 0
    uid   = callback.from_user.id
    meta  = get_test_meta_any(tid)
    if not meta:
        return await callback.answer("❌ Test topilmadi.", show_alert=True)
    from config import ADMIN_IDS
    if uid != meta.get("creator_id") and uid not in ADMIN_IDS:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    solvers = await get_test_solvers_full(tid)
    finished  = [s for s in solvers if s.get("attempts", 0) > 0]
    started   = [s for s in solvers if s.get("attempts", 0) == 0]

    if not solvers:
        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data=f"mytest_settings_{tid}"))
        try:
            await callback.message.edit_text(
                f"📊 <b>{meta.get('title','?')} — KIM YECHGAN</b>\n\n😔 Hali hech kim boshlamagan.",
                reply_markup=b.as_markup()
            )
        except TelegramBadRequest: pass
        return

    PG    = 5
    total = (len(finished)+PG-1)//PG if finished else 1
    page  = max(0, min(page, total-1))
    chunk = finished[page*PG:(page+1)*PG]
    text  = (
        f"📊 <b>{meta.get('title','?')} — KIM YECHGAN</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ Tugatgan: {len(finished)} | ⏳ Boshlagan: {len(started)}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
    )
    b = InlineKeyboardBuilder()
    for sv in chunk:
        all_p = " → ".join(f"{p}%" for p in sv["all_pcts"])
        uname = f"@{sv['username']}" if sv.get("username") else ""
        text += (
            f"👤 <b>{sv['name']}</b> {uname}\n"
            f"   🔄 {sv['attempts']}x | ⭐ {sv['best_score']}%\n"
            f"   📈 {all_p}\n\n"
        )
        b.row(InlineKeyboardButton(
            text=f"🔍 {sv['name'][:20]} — {sv['best_score']}%", style="primary",
            callback_data=f"solver_detail_{tid}_{sv['uid']}"
        ))

    # Faqat boshlagan (0-natijali) userlar ro'yxati — oxirida
    if started and not chunk:
        text += "⏳ <b>Faqat boshlagan (tugatmagan):</b>\n"
        for sv in started[:10]:
            uname = f"@{sv['username']}" if sv.get("username") else ""
            text += f"   👤 {sv['name']} {uname}\n"
        if len(started) > 10:
            text += f"   ... va yana {len(started)-10} kishi\n"
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", style="primary", callback_data=f"test_solvers_{tid}_{page-1}"))
    if page < total-1:
        nav.append(InlineKeyboardButton(text="▶️", style="success", callback_data=f"test_solvers_{tid}_{page+1}"))
    if nav: b.row(*nav)
    b.row(
        InlineKeyboardButton(text="📊 PDF Hisobot", style="primary", callback_data=f"solvers_pdf_{tid}"),
        InlineKeyboardButton(text="⬅️ Orqaga", style="primary",      callback_data=f"mytest_settings_{tid}"),
    )
    try:
        await callback.message.edit_text(text, reply_markup=b.as_markup())
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("solver_detail_"))
async def solver_detail_cb(callback: CallbackQuery):
    await callback.answer()
    parts   = callback.data[14:].split("_",1)
    tid     = parts[0]
    uid_str = parts[1] if len(parts)>1 else ""
    viewer  = callback.from_user.id
    meta    = get_test_meta_any(tid)
    from config import ADMIN_IDS
    if viewer != meta.get("creator_id") and viewer not in ADMIN_IDS:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)
    solvers = await get_test_solvers_full(tid)
    sv      = next((s for s in solvers if s["uid"]==uid_str), None)
    if not sv:
        return await callback.answer("Topilmadi.", show_alert=True)
    first    = sv.get("first_result") or {}
    all_pcts = sv.get("all_pcts",[])
    ps       = meta.get("passing_score",60)
    att_txt  = "\n".join(
        f"  {'✅' if p>=ps else '❌'} {i+1}-urinish: {p}%"
        for i,p in enumerate(all_pcts)
    )
    text = (
        f"👤 <b>{sv['name']}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔄 {sv['attempts']} urinish | ⭐ {sv['best_score']}% | 📈 {sv['avg_score']}%\n\n"
        f"<b>Barcha urinishlar:</b>\n<code>{att_txt}</code>\n\n"
        f"<b>1-urinish:</b> {first.get('percentage',0)}% | "
        f"✅{first.get('correct_count',0)} ❌{first.get('wrong_count',0)}"
    )
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⬅️ Orqaga", style="primary", callback_data=f"test_solvers_{tid}_0"))
    try:
        await callback.message.edit_text(text, reply_markup=b.as_markup())
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("solvers_pdf_"))
async def solvers_pdf_cb(callback: CallbackQuery):
    await callback.answer("⏳ PDF tayyorlanmoqda...")
    tid  = callback.data[12:]
    uid  = callback.from_user.id
    meta = get_test_meta_any(tid)
    if not meta:
        return await callback.answer("❌ Test topilmadi.", show_alert=True)
    from config import ADMIN_IDS
    if uid != meta.get("creator_id") and uid not in ADMIN_IDS:
        return await callback.answer("⚠️ Ruxsat yo'q!", show_alert=True)

    solvers = await get_test_solvers_full(tid)
    try:
        from utils.pdf_report import generate_solvers_pdf
        bot_info  = await callback.bot.me()
        bot_name  = bot_info.first_name or bot_info.username or "QuizMarkerBot"
        pdf_bytes = generate_solvers_pdf(meta, solvers, bot_name=bot_name)
    except Exception as e:
        log.error(f"PDF yaratish xatosi: {e}")
        return await callback.message.answer(f"❌ PDF yaratishda xato: {e}")

    finished = [s for s in solvers if s.get("attempts", 0) > 0]
    started  = [s for s in solvers if s.get("attempts", 0) == 0]
    title    = meta.get("title", tid)
    safe_name = "".join(c if c.isalnum() or c in "-_ " else "_" for c in title)[:40]

    doc = BufferedInputFile(pdf_bytes, filename=f"Natijalar_{safe_name}.pdf")
    await callback.message.answer_document(
        doc,
        caption=(
            f"📊 <b>{title}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ Tugatdi: <b>{len(finished)}</b> kishi\n"
            f"⏳ Boshladi: <b>{len(started)}</b> kishi\n"
            f"👥 Jami: <b>{len(solvers)}</b> kishi"
        )
    )


@router.callback_query(F.data == "go_tests")
async def go_tests_cb(callback: CallbackQuery):
    await callback.answer()
    from handlers.tests import _show_categories
    await _show_categories(callback.message, callback.from_user.id, edit=True)


def _test_to_txt(test):
    import re
    labels = ["A", "B", "C", "D", "E", "F"]
    lines  = []
    for i, q in enumerate(test.get("questions", []), 1):
        qtype = q.get("type", "multiple_choice")
        qtext = q.get("question", q.get("text", "")).strip()
        corr  = q.get("correct", "")
        opts  = q.get("options", [])

        lines.append(f"{i}. {qtext}")

        if qtype == "true_false":
            ans = "Ha" if str(corr).lower() in ("ha", "true", "1", "yes") else "Yo'q"
            lines.append(f"*Javob: {ans}")

        elif qtype in ("multiple_choice", "multi_select"):
            # To'g'ri javob indeksini aniqlash
            correct_idx = None
            if isinstance(corr, int):
                correct_idx = corr
            elif isinstance(corr, str):
                # "A", "B" harfi bo'lsa
                m = re.match(r'^([A-Za-z])', corr.strip())
                if m:
                    correct_idx = ord(m.group(1).upper()) - ord('A')
                else:
                    # Matn bo'lsa — mos variantni qidirish
                    for j, opt in enumerate(opts):
                        opt_clean = re.sub(r'^[A-Za-z]\)', '', str(opt)).strip()
                        if opt_clean == corr.strip() or str(opt).strip() == corr.strip():
                            correct_idx = j
                            break

            for j, opt in enumerate(opts[:6]):
                # Variant matni — "A) " prefiksini olib tashlash
                opt_s = re.sub(r'^[A-Za-z]\)\s*', '', str(opt)).strip()
                label = labels[j] if j < len(labels) else str(j+1)
                is_correct = (j == correct_idx)
                prefix = "*" if is_correct else ""
                lines.append(f"{prefix}{label}) {opt_s}")

        else:
            # To'ldirish / matnli javob
            lines.append(f"*Javob: {corr}")

        expl = q.get("explanation", "")
        if expl and expl not in ("Izoh kiritilmagan.", "Izoh yo'q", ""):
            lines.append(f"Izoh: {expl}")

        lines.append("")  # Bo'sh qator savollar orasida

    return "\n".join(lines).strip()


# ══════════════════════════════════════════════════════
# 🔗 REFERAL SOZLAMASI
# ══════════════════════════════════════════════════════

def _ref_status_text(meta: dict, tid: str) -> str:
    ref_required = meta.get("ref_required", False)
    ref_count    = int(meta.get("ref_count", 0))
    title        = meta.get("title", tid)
    st = "✅ YOQILGAN" if ref_required else "❌ O\'CHIRILGAN"
    return (
        f"🔗 <b>Referal sozlamasi</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 Test: <b>{title}</b>\n"
        f"Holat: <b>{st}</b>\n"
        f"Talab: <b>{ref_count if ref_required else '—'} ta referal</b>\n\n"
        f"ℹ️ Referal talab faqat bot private chat va\n"
        f"web testda ishlaydi. Guruhda tekshirilmaydi."
    )


def _ref_kb(tid: str, ref_required: bool, ref_count: int):
    b = InlineKeyboardBuilder()
    if ref_required:
        b.row(InlineKeyboardButton(
            text="❌ O\'chirish (barchaga ochiq)", style="danger",
            callback_data=f"ref_off_{tid}"
        ))
        b.row(InlineKeyboardButton(
            text=f"🔢 Sonini o\'zgartirish (hozir: {ref_count})", style="primary",
            callback_data=f"ref_cnt_{tid}"
        ))
    else:
        b.row(InlineKeyboardButton(
            text="✅ Yoqish", style="success",
            callback_data=f"ref_on_{tid}"
        ))
    b.row(InlineKeyboardButton(
        text="⬅️ Orqaga", style="primary",
        callback_data=f"mytest_settings_{tid}"
    ))
    return b.as_markup()


@router.callback_query(F.data.startswith("edit_ref_"))
async def edit_ref_cb(callback: CallbackQuery):
    await callback.answer()
    tid  = callback.data.replace("edit_ref_", "")
    uid  = callback.from_user.id
    meta = get_test_meta_any(tid) or {}

    from config import ADMIN_IDS
    creator_id = int(meta.get("creator_id", 0))
    if uid != creator_id and uid not in ADMIN_IDS:
        return await callback.answer("❌ Ruxsat yo\'q", show_alert=True)

    ref_required = meta.get("ref_required", False)
    ref_count    = int(meta.get("ref_count", 0))

    try:
        await callback.message.edit_text(
            _ref_status_text(meta, tid),
            reply_markup=_ref_kb(tid, ref_required, ref_count)
        )
    except Exception:
        await callback.message.answer(
            _ref_status_text(meta, tid),
            reply_markup=_ref_kb(tid, ref_required, ref_count)
        )


@router.callback_query(F.data.startswith("ref_off_"))
async def ref_turn_off(callback: CallbackQuery):
    await callback.answer()
    tid = callback.data.replace("ref_off_", "")
    await _save_ref_settings(callback, tid, False, 0)


@router.callback_query(F.data.startswith("ref_on_"))
async def ref_turn_on(callback: CallbackQuery):
    await callback.answer()
    tid = callback.data.replace("ref_on_", "")
    b = InlineKeyboardBuilder()
    for n in [1, 2, 3, 5, 7, 10]:
        b.button(text=str(n), callback_data=f"ref_set_{tid}_{n}")
    b.adjust(3)
    b.row(InlineKeyboardButton(
        text="❌ Bekor", style="danger",
        callback_data=f"edit_ref_{tid}"
    ))
    try:
        await callback.message.edit_text(
            f"🔢 <b>Nechta referal talab qilinsin?</b>\n\n"
            f"Foydalanuvchi bu testni yechish uchun\n"
            f"qancha odam taklif qilishi kerak?",
            reply_markup=b.as_markup()
        )
    except Exception:
        await callback.message.answer(
            f"🔢 <b>Nechta referal talab qilinsin?</b>\n\n"
            f"Qancha odam taklif qilishi kerak?",
            reply_markup=b.as_markup()
        )


@router.callback_query(F.data.startswith("ref_cnt_"))
async def ref_change_count(callback: CallbackQuery):
    await callback.answer()
    tid  = callback.data.replace("ref_cnt_", "")
    meta = get_test_meta_any(tid) or {}
    cur  = int(meta.get("ref_count", 1))
    b = InlineKeyboardBuilder()
    for n in [1, 2, 3, 5, 7, 10]:
        text = f"✓ {n}" if n == cur else str(n)
        b.button(text=text, callback_data=f"ref_set_{tid}_{n}")
    b.adjust(3)
    b.row(InlineKeyboardButton(
        text="❌ Bekor", style="danger",
        callback_data=f"edit_ref_{tid}"
    ))
    try:
        await callback.message.edit_text(
            f"🔢 <b>Yangi referal sonini tanlang</b>\n"
            f"Hozir: <b>{cur} ta</b>",
            reply_markup=b.as_markup()
        )
    except Exception:
        await callback.message.answer(
            f"🔢 <b>Yangi referal sonini tanlang</b>\nHozir: <b>{cur} ta</b>",
            reply_markup=b.as_markup()
        )


@router.callback_query(F.data.startswith("ref_set_"))
async def ref_set_count(callback: CallbackQuery):
    await callback.answer()
    # ref_set_TID_N — TID ichida _ bo'lishi mumkin
    # Oxirgi _ dan keyin N, qolgan qismi TID
    raw  = callback.data[len("ref_set_"):]
    # N = oxirgi segment
    parts = raw.rsplit("_", 1)
    if len(parts) != 2:
        return await callback.answer("❌ Format xato", show_alert=True)
    tid, n_str = parts[0], parts[1]
    if not n_str.isdigit():
        return await callback.answer("❌ Son noto\'g\'ri", show_alert=True)
    n = int(n_str)
    await _save_ref_settings(callback, tid, True, n)


async def _save_ref_settings(callback, tid: str, enabled: bool, count: int):
    """Referal sozlamasini RAM + TG ga saqlash"""
    from utils import ram_cache as ram
    from utils.tg_db import update_test_meta_tg as tg_save

    meta = get_test_meta_any(tid) or {}
    meta["ref_required"] = enabled
    meta["ref_count"]    = count

    # RAM da yangilash
    try:
        ram.update_test_entry(callback.from_user.id, tid, {
            "ref_required": enabled,
            "ref_count":    count
        })
    except Exception as e:
        log.warning(f"ref RAM: {e}")

    # TG kanalga saqlash
    try:
        await tg_save(tid, {"ref_required": enabled, "ref_count": count})
    except Exception as e:
        log.warning(f"ref TG save: {e}")

    # Javob
    st = "✅ Yoqildi" if enabled else "❌ O\'chirildi"
    await callback.answer(
        f"Referal: {st}" + (f" ({count} ta)" if enabled else ""),
        show_alert=True
    )

    # Menyuni yangilash
    try:
        await callback.message.edit_text(
            _ref_status_text(meta, tid),
            reply_markup=_ref_kb(tid, enabled, count)
        )
    except Exception:
        await callback.message.answer(
            _ref_status_text(meta, tid),
            reply_markup=_ref_kb(tid, enabled, count)
        )
