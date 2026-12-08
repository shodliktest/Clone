"""Qalin shriftli to'g'ri javob (Radiologiya), jadvaldan kelgan 'A / matn' (Falsafa .doc) va
hamma variantda '+' bo'lgan holat. Ishga tushirish: python -I -m pytest -q tests/test_bold_and_table_formats.py"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _m in [m for m in list(sys.modules) if m == "utils" or m.startswith("utils.") or m == "aiogram" or m.startswith("aiogram.")]:
    if not getattr(sys.modules[_m], "__file__", None):
        del sys.modules[_m]

from utils import parser as P  # noqa: E402
from utils import quiz_text as Q  # noqa: E402

docx = pytest.importorskip("docx")


def _bold_docx(path, qs, bold_pos, label_fmt="{L}.\t{t}", all_bold=False):
    d = docx.Document()
    for i, (q, opts) in enumerate(qs):
        p = d.add_paragraph()
        p.add_run(f"{i + 1}. ").bold = True
        p.add_run(q)
        for j, o in enumerate(opts):
            r = d.add_paragraph().add_run(label_fmt.format(L="ABCDE"[j], t=o))
            r.bold = True if (all_bold or j == bold_pos[i]) else None
    d.save(path)


QS = [(f"Savol raqami {i}?", [f"birinchi {i}", f"ikkinchi {i}", f"uchinchi {i}", f"to'rtinchi {i}"]) for i in range(1, 9)]


def test_bold_option_is_correct_answer(tmp_path):
    pos = [i % 4 for i in range(8)]
    f = str(tmp_path / "b.docx")
    _bold_docx(f, QS, pos)
    qs = P.parse_file(f)
    assert len(qs) == 8 and all(q["_marked"] for q in qs)
    assert [q["correct"][0] for q in qs] == [ "ABCD"[p] for p in pos]
    assert not any("*" in o for q in qs for o in q["options"])


def test_bold_with_plus_inside_options(tmp_path):
    qs2 = [(q, ["+" + o for o in opts]) for q, opts in QS]
    pos = [(i + 1) % 4 for i in range(8)]
    f = str(tmp_path / "bp.docx")
    _bold_docx(f, qs2, pos)
    qs = P.parse_file(f)
    assert [q["correct"][0] for q in qs] == ["ABCD"[p] for p in pos]


def test_all_bold_document_gives_no_marks(tmp_path):
    f = str(tmp_path / "ab.docx")
    _bold_docx(f, QS, [0] * 8, all_bold=True)
    qs = P.parse_file(f)
    assert len(qs) == 8 and not any(q["_marked"] for q in qs)         # birinchisi to'g'ri DEB OLINMAYDI


def test_no_bold_document_unchanged(tmp_path):
    f = str(tmp_path / "nb.docx")
    _bold_docx(f, QS, [None] * 8)
    qs = P.parse_file(f)
    assert len(qs) == 8 and not any(q["_marked"] for q in qs)


def test_lone_label_table_text():
    rows = []
    for i in range(1, 8):
        rows += [str(i), f"Savol {i} matni?", "", "A", f"#To'g'ri {i}", "", "B", f"Xato {i}-b", "", "C", f"Xato {i}-c", "", "D", f"Xato {i}-d", ""]
    text = Q.normalize_lone_labels("\n".join(rows))
    qs, _ = Q.parse_quiz_text(text)
    assert len(qs) == 7 and all(q["correct_index"] == 0 and len(q["options"]) == 4 for q in qs)
    assert not any("#" in o for q in qs for o in q["options"])


def test_lone_label_normalizer_ignores_other_texts():
    t = "1. Savol?\nA) bir\nB) ikki\nA\nB"
    assert Q.normalize_lone_labels(t) == t


def test_all_options_plus_is_not_a_signal():
    t = "1. Zichlik:\nA.+40\nB.+60\nC.+30\nD.+80\n2. Yana:\nA.+1\nB.+2\nC.+3\nD.+4"
    qs, _ = Q.parse_quiz_text(t)
    assert len(qs) == 2 and not any(q["_marked"] for q in qs)
