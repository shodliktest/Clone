"""Chatdan (matn orqali) test yaratish: belgilanmagan savollar Seryalik/AI/Admin bosqichidan o'tadi.
Ishga tushirish: python -I -m pytest -q tests/test_chat_text_flow.py"""
import asyncio
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _m in [m for m in list(sys.modules) if m == "utils" or m.startswith("utils.") or m == "aiogram" or m.startswith("aiogram.")]:
    if not getattr(sys.modules[_m], "__file__", None):
        del sys.modules[_m]

CT = pytest.importorskip("handlers.create_test")

UNMARKED = """2-mavzu. Organizm va muhit
26. Ekologiya fani nimani o‘rganadi?
A) Faqat inson organizmini
B) Organizmlar va muhit o‘rtasidagi munosabatlarni
C) Faqat o‘simliklarni
27. Muhit omillari nechta asosiy guruhga bo‘linadi?
A) 2 ta
B) 4 ta
C) 3 ta
28. Abiotik omillarga qaysilar kiradi?
A) Yorug‘lik, harorat va namlik
B) Hayvonlar va o‘simliklar
C) Inson faoliyati
"""

MARKED = """1. O'zbekiston poytaxti?
===A) Toshkent
B) Samarqand
C) Buxoro
2. Pi soni?
A) 2.14
===B) 3.14
C) 4.14
"""


class Msg:
    def __init__(self, bot, mid=1):
        self.bot, self.message_id, self.chat = bot, mid, types.SimpleNamespace(id=1)
        self.edits = []

    async def edit_text(self, text, **kw):
        self.edits.append((text, kw))
        return self


class CB:
    def __init__(self, bot, msg):
        self.bot, self.message, self.from_user = bot, msg, types.SimpleNamespace(id=7)

    async def answer(self, *a, **k):
        return True


class State:
    def __init__(self, buf):
        self.d = {"text_buffer": [buf]}
        self.st = None

    async def get_data(self):
        return dict(self.d)

    async def update_data(self, **k):
        self.d.update(k)

    async def set_state(self, s):
        self.st = s

    async def get_state(self):
        return self.st


class Bot:
    async def send_message(self, *a, **k):
        return types.SimpleNamespace(message_id=2)


def _buttons(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def _run(buf):
    bot, msg, state = Bot(), Msg(Bot()), State(buf)
    asyncio.run(CT.finish_text(CB(bot, msg), state))
    return msg, state


def test_unmarked_chat_questions_offer_serial_ai_admin_buttons():
    msg, state = _run(UNMARKED)
    text, kw = msg.edits[-1]
    btns = _buttons(kw["reply_markup"])
    assert "uj_ai" in btns and "uj_serial" in btns and "uj_admin" in btns and "uj_skip" in btns
    assert "Belgilanmagan" in text and "3" in text
    qs = state.d["questions"]
    assert len(qs) == 3 and not any(q.get("_marked") for q in qs)
    assert all(q.get("correct") in (None, "") for q in qs)              # A ni to'g'ri deb olinmagan
    assert state.st is None or "poll" not in str(state.st).lower()        # hali poll vaqti emas


def test_marked_chat_questions_go_straight_to_poll_time():
    msg, state = _run(MARKED)
    text, kw = msg.edits[-1]
    assert "TA SAVOL TOPILDI" in text and "ptime_" in str(_buttons(kw["reply_markup"]))
    assert "uj_ai" not in _buttons(kw["reply_markup"])
    assert state.d["questions"][0]["correct"] == "A) Toshkent"
    assert state.d["questions"][1]["correct"] == "B) 3.14"
    assert state.st == CT.CreateTest.set_poll_time


def test_uj_ai_on_chat_questions_reaches_ai(monkeypatch):
    import utils.ai_engine as AE
    calls = []

    async def text_batch(system, user):
        import json
        data = json.loads(user[user.index("["):])
        calls.extend(d["idx"] for d in data)
        return [{"idx": d["idx"], "correct_idx": 2, "explanation": "x"} for d in data], "fake"

    monkeypatch.setattr(AE, "solve_text_batch", text_batch)
    msg, state = _run(UNMARKED)
    asyncio.run(CT._ai_solve(state.d["questions"], None, "none"))
    qs = state.d["questions"]
    from utils.quiz_model import resolve_correct
    assert calls == [0, 1, 2] and all(resolve_correct(q) == 2 for q in qs)
