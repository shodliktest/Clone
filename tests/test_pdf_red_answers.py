"""PDF: to'g'ri javob qizil rangda yozilgan testlar."""
import os
import sys

import fitz
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import utils.parser as P  # noqa: E402

RED = (0.85, 0.05, 0.05)
BLACK = (0, 0, 0)


def _make_pdf(path, blocks):
    """blocks: [(text, is_red)] — har biri alohida qator."""
    doc = fitz.open()
    page = doc.new_page()
    y = 60
    for text, red in blocks:
        page.insert_text((50, y), text, fontsize=11, color=RED if red else BLACK, fontname="helv")
        y += 18
        if y > 780:
            page = doc.new_page()
            y = 60
    doc.save(path)
    doc.close()


def _q(text, opts):
    return {"type": "multiple_choice", "question": text, "options": opts, "correct": "", "points": 1}


def _block(n, red_index):
    q = _q(f"{n}. Savol raqami {n} nima?", [f"A) birinchi variant {n}", f"B) ikkinchi variant {n}",
                                            f"C) uchinchi variant {n}", f"D) to'rtinchi variant {n}"])
    lines = [(f"{n}. Savol raqami {n} nima?", False)]
    for k, lab in enumerate("ABCD"):
        lines.append((f"{lab}) {['birinchi','ikkinchi','uchinchi','to‘rtinchi'][k]} variant {n}", k == red_index))
    return q, lines


def _build(tmp_path, reds):
    qs, blocks = [], []
    for n, r in enumerate(reds, start=1):
        q, lines = _block(n, r)
        qs.append(q)
        blocks += lines
    path = str(tmp_path / "t.pdf")
    _make_pdf(path, blocks)
    return path, qs


def test_red_option_becomes_correct(tmp_path):
    path, qs = _build(tmp_path, [1, 0, 2, 3, 1, 0])
    out = P._apply_pdf_red_answers(path, qs)
    assert [q.get("correct_index") for q in out] == [1, 0, 2, 3, 1, 0]
    assert all(q["_marked"] and q["_red_answer"] for q in out)
    assert out[0]["correct"] == "B) ikkinchi variant 1"


def test_red_header_without_red_options_changes_nothing(tmp_path):
    blocks = [("Izoh: to'g'ri javoblar qizil rangda", False)]
    qs = []
    for n in range(1, 4):
        q, lines = _block(n, None)
        qs.append(q)
        blocks += lines
    blocks.insert(0, ("Qizil sarlavha", True))
    path = str(tmp_path / "h.pdf")
    _make_pdf(path, blocks)
    out = P._apply_pdf_red_answers(path, qs)
    assert all(q.get("correct_index") is None and not q.get("_marked") for q in out)


def test_few_red_answers_do_not_mark_the_file(tmp_path):
    # 5 savoldan faqat 1 tasida qizil variant: qoida bu fayl uchun emas
    path, qs = _build(tmp_path, [None, None, None, None, 2])
    out = P._apply_pdf_red_answers(path, qs)
    assert all(not q.get("_marked") for q in out)


def test_no_pdf_returns_input(tmp_path):
    qs = [_q("Savol?", ["A) a", "B) b"])]
    assert P._apply_pdf_red_answers(str(tmp_path / "yoq.pdf"), qs) is qs
