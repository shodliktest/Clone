"""
AI bilan yechish oqimi (handlers/create_test.py) regressiyasi — haqiqiy AI chaqirilmaydi.
Ishga tushirish:  python -I -m pytest -q tests/test_ai_solve_flow.py
"""
import asyncio
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _m in [m for m in list(sys.modules) if m == "utils" or m.startswith("utils.") or m == "aiogram" or m.startswith("aiogram.")]:
    if not getattr(sys.modules[_m], "__file__", None):
        del sys.modules[_m]

CT = pytest.importorskip("handlers.create_test")
import utils.ai_engine as AE  # noqa: E402
from utils.quiz_model import resolve_correct, option_texts  # noqa: E402


def _q(text, opts, **kw):
    q = {"type": "multiple_choice", "question": text,
         "options": [f"{chr(65 + i)}) {o}" for i, o in enumerate(opts)],
         "correct": "", "explanation": "", "accepted_answers": [], "points": 1, "_marked": False}
    q.update(kw)
    return q


@pytest.fixture
def fake_ai(monkeypatch):
    sent = []

    async def text_batch(system, user):
        data = json.loads(user[user.index("["):])
        sent.extend(data)
        # har doim 3-variantni (indeks 2) tanlaydi
        return [{"idx": d["idx"], "correct_idx": 2, "explanation": "izoh"} for d in data], "fake"

    async def image(image_bytes, mime, prompt):
        assert image_bytes and mime.startswith("image/")
        return {"correct_idx": 0, "explanation": "rasmdan"}

    monkeypatch.setattr(AE, "solve_text_batch", text_batch)
    monkeypatch.setattr(AE, "solve_image", image)
    return sent


def run(coro):
    return asyncio.run(coro)


def test_option_text_keeps_latin_names():
    # "E. coli" kabi matn boshidagi harf+nuqta label emas
    assert CT._ai_option_text(0, "A) E. coli") == "E. coli"
    assert CT._ai_option_text(0, "E. coli") == "E. coli"
    assert CT._ai_option_text(1, "B) H. pylori") == "H. pylori"
    assert CT._ai_option_text(2, "C) Rinit (burun oqishi)") == "Rinit (burun oqishi)"
    assert CT._ai_option_text(3, "d) kichik harf") == "kichik harf"
    assert CT._ai_option_text(0, "") == ""


def test_text_solve_sets_index_text_and_mark(fake_ai):
    qs = [_q("S1?", ["E. coli", "H. pylori", "Rinit (burun oqishi)", "D vitamini"]),
          _q("S2?", ["bir", "ikki", "uch", "to'rt"]),
          _q("S3 belgilangan", ["a", "b", "c", "d"], _marked=True, correct="B) b", correct_index=1)]
    out = run(CT._ai_solve(qs, None, "none"))
    assert [q["_marked"] for q in out] == [True, True, True]
    assert out[0]["correct_index"] == 2 and out[0]["correct"] == "C) Rinit (burun oqishi)"
    assert resolve_correct(out[1]) == 2 and option_texts(out[1])[2] == "uch"
    assert out[2]["correct_index"] == 1 and not out[2].get("_ai_solved")      # tegilmagan
    # AI ga ketgan variantlarda "E. coli" butun
    assert fake_ai[0]["opts"][0] == "E. coli" and fake_ai[0]["opts"][1] == "H. pylori"
    assert all(len(x["opts"]) == 4 for x in fake_ai)


def test_image_question_uses_img_bytes_and_is_not_overwritten(fake_ai):
    img = _q("Rasmdagi shakl?", ["doira", "kvadrat", "uchburchak", "romb"],
             _has_image=True, _img_bytes=b"\x89PNG....", _img_ext=".png")
    txt = _q("Oddiy?", ["a", "b", "c", "d"])
    qs = [img, txt]
    # do_ai_solve tartibi: avval Vision, so'ng matnli yo'l
    qs = run(CT._solve_image_questions(qs, "", None, "none"))
    assert qs[0]["_marked"] and qs[0]["correct_index"] == 0 and qs[0]["correct"].startswith("A)")
    qs = run(CT._ai_solve(qs, None, "none"))
    assert qs[0]["correct_index"] == 0, "Vision javobi matnli yo'l bilan bosilib ketmasin"
    assert resolve_correct(qs[0]) == 0
    assert qs[1]["correct_index"] == 2
    # matnli yo'l rasmli savolni qayta yubormagan
    assert [x["idx"] for x in fake_ai] == [1]


def test_image_without_bytes_falls_back_to_text(fake_ai):
    img = _q("Rasmli?", ["a", "b", "c", "d"], _has_image=True)       # bayt yo'q
    qs = run(CT._solve_image_questions([img], "", None, "none"))
    assert not qs[0]["_marked"]
    qs = run(CT._ai_solve(qs, None, "none"))
    assert qs[0]["correct_index"] == 2 and qs[0]["_marked"]


def test_large_batch_all_indices_mapped(fake_ai):
    qs = [_q(f"Savol {i}?", [f"a{i}", f"b{i}", f"c{i}", f"d{i}"]) for i in range(23)]
    out = run(CT._ai_solve(qs, None, "none"))
    assert all(q["_ai_solved"] and resolve_correct(q) == 2 for q in out)
    assert [x["idx"] for x in fake_ai] == list(range(23))


def test_short_option_lists_skipped(fake_ai):
    qs = [_q("Bitta variant", ["faqat"]), _q("Normal", ["a", "b", "c"])]
    out = run(CT._ai_solve(qs, None, "none"))
    assert not out[0].get("_ai_solved") and out[1]["_ai_solved"]
