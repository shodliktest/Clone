"""
📄 PARSER — TXT/PDF/DOCX fayllardan savollar ajratish

QO'LLAB-QUVVATLANADIGAN FORMATLAR:

FORMAT A — Standart (raqamli):
  1. Savol matni?
  *A) To'g'ri javob
  B) Xato
  C) Xato

FORMAT B — ==== separator (ZIP fayllar):
  Savol matni
  ====
  #To'g'ri javob     ← # bilan to'g'ri
  ====
  Xato javob
  ++++               ← keyingi savol

FORMAT C — ? = formati (PDF):
  ? Savol matni
  =To'g'ri           ← bo'sh joy yo'q = to'g'ri
  = Xato

FORMAT D — Jadval (Ko'p ustunli DOCX):
  Savol | To'g'ri javob | Muqobil | Muqobil

FORMAT E — Ha/Yo'q, Bo'sh joy to'ldirish, Erkin javob

FORMAT J — Markersiz, ketma-ket (to'g'ri javob aniqlanmaydi, PDF/TXT):
  Savol matni?
  Variant 1          ← qaysi to'g'ri ekani BELGISIZ
  Variant 2
  Variant 3
  Variant 4
  (natija: _marked=False, correct="" — bot AI/Seryalik/Admin so'raydi)
"""
import re, logging, os, tempfile
from pathlib import Path

log = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════
#  ASOSIY KIRISH NUQTASI
# ═══════════════════════════════════════════════════════════

def check_images_in_file(path: str) -> dict:
    """
    Fayl ichida rasm bor-yo'qligini tekshiradi.
    Qaytaradi: {"has_images": bool, "count": int, "type": "docx/pdf/none"}

    Botda foydalanuvchiga "Bu faylda N ta rasm bor" deyish uchun.
    """
    import os
    ext = os.path.splitext(path)[1].lower()
    result = {"has_images": False, "count": 0, "type": "none"}

    try:
        if ext == ".docx":
            from docx import Document
            try:
                doc = Document(path)
                cnt = len(doc.inline_shapes)
                # ZIP orqali ham tekshiramiz (NULL bo'lsa)
                if cnt == 0:
                    import zipfile
                    with zipfile.ZipFile(path) as z:
                        cnt = len([n for n in z.namelist()
                                   if 'media/image' in n and not n.endswith('/')])
                result = {"has_images": cnt > 0, "count": cnt, "type": "docx"}
            except Exception:
                # NULL xatosi — ZIP orqali
                import zipfile
                with zipfile.ZipFile(path) as z:
                    cnt = len([n for n in z.namelist()
                               if 'media/image' in n and not n.endswith('/')])
                result = {"has_images": cnt > 0, "count": cnt, "type": "docx"}

        elif ext == ".pdf":
            try:
                import fitz
                doc = fitz.open(path)
                cnt = sum(len(page.get_images()) for page in doc)
                doc.close()
                result = {"has_images": cnt > 0, "count": cnt, "type": "pdf"}
            except ImportError:
                # pdfplumber fallback
                import pdfplumber
                with pdfplumber.open(path) as pdf:
                    cnt = sum(len(p.images) for p in pdf.pages)
                result = {"has_images": cnt > 0, "count": cnt, "type": "pdf"}

        elif ext == ".doc":
            # DOC → DOCX convert qilib tekshiramiz
            converted = _convert_doc(path)
            if converted != path:
                return check_images_in_file(converted)

    except Exception as e:
        log.warning(f"check_images_in_file: {e}")

    return result


PDF_REPORTS: dict = {}   # fayl yo'li → PDF rasm hisoboti (parse_file dan keyin, aralashmaydi)


def parse_file(path: str) -> list:
    """Fayldan savollarni oladi va shu faylning rasm hisobotini PDF_REPORTS ga yozadi."""
    global LAST_PDF_IMAGE_REPORT
    LAST_PDF_IMAGE_REPORT = {}
    result = _parse_file_impl(path)
    PDF_REPORTS[path] = dict(LAST_PDF_IMAGE_REPORT) if LAST_PDF_IMAGE_REPORT else {}
    if len(PDF_REPORTS) > 500:                       # xotira cheklovi
        for k in list(PDF_REPORTS)[:250]:
            PDF_REPORTS.pop(k, None)
    return result


def _has_label(lbl: str, v: str) -> bool:
    """Variant matni allaqachon KUTILGAN harf bilan ("B) ...", "B. ...") boshlanganmi.
    Faqat shu pozitsiyaning harfi hisoblanadi: "E. coli", "A.S. Pushkin", "(a) ..." kabi
    matnlar label deb adashilmaydi."""
    return bool(re.match(rf"^{re.escape(str(lbl))}\s*[).]\s*\S", str(v), re.I))


_OPT_LABEL = re.compile(r"^\s*([A-Ja-j])\s*[\).]\s*")


def _norm_cmp(t: str) -> str:
    return re.sub(r"[\s?:.!]+$", "", re.sub(r"\s+", " ", str(t or "")).strip().lower())


_CHECK_CH = "✓✔☑✅"
_CHECK_LEAD = re.compile(rf"^\s*(?:\(\s*[{_CHECK_CH}]\ufe0f?\s*\)|[{_CHECK_CH}]\ufe0f?(?:\s*[{_CHECK_CH}]\ufe0f?)*|√(?=\s))\s*")
_CHECK_TRAIL = re.compile(rf"\s*(?:\(\s*[{_CHECK_CH}]\ufe0f?\s*\)|[{_CHECK_CH}]\ufe0f?(?:\s*[{_CHECK_CH}]\ufe0f?)*)\s*$")


def _strip_check_marks(q: dict) -> dict:
    """Variant matnida qolib ketgan to'g'ri-javob belgisini (✓ ✔ ☑ ✅, "(✓)") olib tashlaydi.
    Belgilangan variant aniq bitta bo'lib, savol hali belgilanmagan bo'lsa — uni to'g'ri deb oladi."""
    if not isinstance(q, dict) or q.get("type", "multiple_choice") != "multiple_choice":
        return q
    opts = [str(o) for o in (q.get("options") or [])]
    if not opts or not any(re.search(rf"[{_CHECK_CH}]|√\s", o) for o in opts + [str(q.get("correct") or "")]):
        return q
    new_opts, hit = [], []
    for i, o in enumerate(opts):
        m = _OPT_LABEL.match(o)
        label, body = (o[:m.end()], o[m.end():]) if m else ("", o)
        nb = _CHECK_TRAIL.sub("", _CHECK_LEAD.sub("", body)).strip()
        if nb != body.strip() and nb:
            hit.append(i)
            body = nb
        new_opts.append((label + body.strip()) if m else body.strip())
    if not hit:
        return q
    q = dict(q)
    corr = str(q.get("correct") or "")
    old_ci = opts.index(corr) if corr in opts else None
    q["options"] = new_opts
    if old_ci is not None:
        q["correct"] = new_opts[old_ci]
    elif not corr and len(hit) == 1 and not q.get("_marked"):
        q["correct"] = new_opts[hit[0]]               # yagona ✓ — to'g'ri javob
        q["_marked"] = True
        if "correct_index" in q:
            q["correct_index"] = hit[0]
    elif corr:
        q["correct"] = _CHECK_TRAIL.sub("", _CHECK_LEAD.sub("", corr)).strip()
    return q


def _sanitize_question(q: dict) -> dict:
    q = _strip_check_marks(q)
    """Parser ishlatganda paydo bo'lishi mumkin bo'lgan SOXTA variantlarni tozalaydi:
      • bitta harfli variant ("A", "B") — jadvaldagi "to'g'ri javob" kalit harfi variant bo'lib qolgan;
        u to'g'ri deb belgilangan bo'lsa, haqiqiy variantlardan harfga mos kelganini to'g'ri deb oladi;
      • savol matnining aynan o'zi bo'lgan variant.
    Soxta variant yo'q bo'lsa — savol o'zgarmaydi."""
    if not isinstance(q, dict) or q.get("type", "multiple_choice") != "multiple_choice":
        return q
    opts = [str(o) for o in (q.get("options") or [])]
    if len(opts) < 3:
        return q
    texts = [_OPT_LABEL.sub("", o, count=1).strip() for o in opts]
    qn = _norm_cmp(q.get("question"))
    long_cnt = sum(1 for t in texts if len(t) >= 6)

    corr = q.get("correct") or ""
    ci = None
    if corr:
        for i, o in enumerate(opts):
            if o == corr:
                ci = i
                break
        if ci is None:
            ci = next((i for i, t in enumerate(texts) if t and t == _OPT_LABEL.sub("", corr, count=1).strip()), None)

    junk, key_letter = set(), {}
    for i, t in enumerate(texts):
        if qn and _norm_cmp(t) == qn:
            junk.add(i)
        # Bitta harf FAQAT to'g'ri deb belgilangan bo'lsa soxta (jadvaldagi kalit harfi):
        # oddiy "Vitamin: A, B1, C" kabi haqiqiy bir harfli variantga tegilmaydi.
        elif (i == ci and re.fullmatch(r"[A-Ja-j]", t)
              and long_cnt >= 2 and long_cnt >= len(opts) - 2):
            junk.add(i)
            key_letter[i] = ord(t.upper()) - 65
    if not junk:
        return q

    keep = [i for i in range(len(opts)) if i not in junk]
    if len(keep) < 2:
        return q
    new_ci = None
    if ci is not None:
        if ci not in junk:
            new_ci = keep.index(ci)
        elif ci in key_letter and 0 <= key_letter[ci] < len(keep):
            new_ci = key_letter[ci]                    # "A" kalit → 1-haqiqiy variant

    labeled = any(_OPT_LABEL.match(o) for o in opts)
    new_texts = [texts[i] for i in keep]
    new_opts = [f"{chr(65 + j)}) {t}" for j, t in enumerate(new_texts)] if labeled else new_texts
    q = dict(q)
    q["options"] = new_opts
    marked_before = bool(q.get("_marked", bool(corr)))
    if new_ci is not None:
        q["correct"] = new_opts[new_ci]
        if "correct_index" in q:
            q["correct_index"] = new_ci
        q["_marked"] = True
    else:
        if ci is not None or marked_before:           # javob soxta variant bo'lgan edi — ishonchsiz
            q["correct"] = "" if q.get("correct") is not None else None
            if "correct_index" in q:
                q["correct_index"] = None
            q["_marked"] = False
    return q


def _sanitize_questions(qs: list) -> list:
    return [_sanitize_question(q) for q in (qs or [])]


def _q_valid(q: dict) -> bool:
    """Savol haqiqatan ishlatsa bo'ladimi (matn + kamida 2 ta haqiqiy variant)."""
    if not str((q or {}).get("question", "")).strip():
        return False
    if q.get("type", "multiple_choice") != "multiple_choice":
        return bool(q.get("correct") or q.get("accepted_answers"))
    real = [o for o in (q.get("options") or [])
            if re.search(r"\w", re.sub(r"^\s*[A-Ha-h]\s*[\).]\s*", "", str(o)))]
    return len(real) >= 2


def _score_questions(qs: list) -> int:
    """Parser natijasi sifati: belgilangan javobli savol > belgilanmagan > yaroqsiz.
    (_guessed — "hammasi bir xil belgi" holatida birinchisi olingan: belgilangandan sal past.)"""
    score = 0
    for q in qs or []:
        if not _q_valid(q):
            continue
        marked = bool(q.get("_marked", bool(q.get("correct"))))
        sc = (5 if q.get("_guessed") else 6) if marked else 4
        # Variant matni boshida o'qilmagan belgi ("= Javob", "+ Javob") qolgan — parser belgini tanimagan
        if any(re.match(r"^[=+*#✓✔√☑]+\s*\S", _OPT_LABEL.sub("", str(o), count=1).strip())
               for o in (q.get("options") or [])):
            sc -= 3
        # Variant/savol matni ichida yangi qator — bloklar chegarasi noto'g'ri aniqlangan (savol variantga qo'shilgan)
        if any("\n" in str(o).strip() for o in (q.get("options") or [])):
            sc -= 3
        score += sc
    return score


def _pick_best(cands: list) -> tuple:
    """cands: [(nom, savollar)] → (nom, savollar). Teng bo'lsa — birinchisi (unified)."""
    # Savollarni YO'QOTMASLIK: eng ko'p yaroqli savol topgan parserning 90% idan kam
    # topgani tanlovga kirmaydi (ko'proq belgi topgani bilan ham ko'p savolni tashlab yubormasin).
    counts = [sum(1 for q in qs if _q_valid(q)) for _, qs in cands]
    top = max(counts) if counts else 0
    best = None
    for (name, qs), cnt in zip(cands, counts):
        if cnt < top * 0.9:
            continue
        sc = _score_questions(qs)
        if best is None or sc > best[0]:
            best = (sc, name, qs)
    return best[1], best[2]


def _parse_file_impl(path: str) -> list:
    """Yangi (unified) parser VA eski ixtisoslashgan parserlar — ikkalasi ham ishlaydi,
    natijasi yaxshisi (ko'proq savol + ko'proq belgilangan to'g'ri javob) tanlanadi.
    Avval unified natijasi (qisman/javobsiz bo'lsa ham) qabul qilinib, eski formatlar
    (? = , ====, jadval ...) jim yo'qolardi."""
    global LAST_PDF_IMAGE_REPORT
    ext = Path(path).suffix.lower()
    LAST_PDF_IMAGE_REPORT = {}
    cands = []
    if ext in (".txt", ".pdf", ".docx", ".doc", ".xlsx", ".xlsm"):
        try:
            has_img = False
            if ext in (".docx", ".doc", ".pdf"):
                has_img = bool((check_images_in_file(path) or {}).get("has_images"))
            if not has_img:
                from utils.quiz_text import parse_file_unified
                uq, _rep = parse_file_unified(path)
                if uq:
                    cands.append(("unified", uq))
        except Exception as e:
            log.warning(f"unified parser ishlamadi: {e}")
    legacy = _parse_file_legacy(path)
    if legacy:
        cands.append(("legacy", legacy))
    cands = [(n, _sanitize_questions(q)) for n, q in cands]
    if not cands:
        return []
    name, qs = _pick_best(cands)
    if name == "unified":
        LAST_PDF_IMAGE_REPORT = {}          # rasm hisoboti faqat eski (rasmli) yo'ldan
    log.info("parse_file: %s tanlandi (%d savol; %s)", name, len(qs),
             ", ".join(f"{n}={_score_questions(q)}" for n, q in cands))
    return qs


def _parse_file_legacy(path: str) -> list:
    """Eski ixtisoslashgan parserlar (rasmli DOCX, jadval, ? = , ==== va boshqa maxsus formatlar)."""
    ext = Path(path).suffix.lower()
    try:
        # .doc → matn/docx konvertatsiya (sof Python, LibreOffice yo'q)
        if ext == ".doc":
            converted = _convert_doc(path)
            if not converted:
                return []
            path = converted
            ext = Path(path).suffix.lower()  # .docx yoki .txt bo'lishi mumkin

        if ext == ".docx":
            return _parse_docx(path)
        elif ext == ".pdf":
            return _parse_pdf(path)
        elif ext == ".txt":
            return _parse_txt(path)
        elif ext in (".xlsx", ".xls", ".xlsm"):
            return _parse_xlsx(path)
        else:
            return []
    except Exception as e:
        log.error(f"parse_file xato ({ext}): {e}", exc_info=True)
        return []


def _convert_doc(path: str) -> str:
    """
    .doc (eski Word format) dan matn ajratish — LibreOffice YO'Q,
    faqat sof Python kutubxonalari orqali:
      1. docx2txt — .doc faylni to'g'ridan-to'g'ri o'qishga urinadi
      2. python-docx — ba'zi ".doc" fayllar aslida .docx bo'ladi
      3. mammoth — .doc/.docx dan HTML/matn ajratish (agar o'rnatilgan bo'lsa)

    Natija — vaqtinchalik .txt fayl yo'li, uni keyin _parse_txt() o'qiydi.
    """
    outdir = tempfile.mkdtemp()

    # 1. Ba'zi ".doc" fayllar aslida .docx (kengaytma noto'g'ri qo'yilgan)
    try:
        import docx as _docx
        _docx.Document(path)
        log.info(f"DOC to'g'ridan DOCX sifatida o'qildi: {Path(path).name}")
        return path
    except Exception:
        pass

    # 1b. Haqiqiy ikkilik .doc (Word 97-2003, OLE2) — o'z sof-Python o'quvchimiz
    #     (docx2txt/mammoth faqat .docx ni o'qiydi, shuning uchun bu fayllar "o'qilmadi" berardi)
    try:
        from utils.doc_reader import extract_doc_text
        txt = extract_doc_text(path)
        if txt and len(txt.strip()) > 50:
            from utils.quiz_text import normalize_lone_labels
            txt = normalize_lone_labels(txt)          # jadvaldan kelgan "A / matn" → "A) matn"
            txt_path = os.path.join(outdir, Path(path).stem + ".txt")
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(txt)
            log.info(f"DOC → TXT (doc_reader): {Path(path).name}")
            return txt_path
    except Exception as e:
        log.warning(f"doc_reader xato: {e}")

    # 2. docx2txt — eng ishonchli sof-Python yechim eski .doc uchun
    try:
        import docx2txt
        txt = docx2txt.process(path)
        if txt and len(txt.strip()) > 50:
            txt_path = os.path.join(outdir, Path(path).stem + ".txt")
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(txt)
            log.info(f"DOC → TXT (docx2txt): {Path(path).name}")
            return txt_path
    except Exception as e:
        log.warning(f"docx2txt xato: {e}")

    # 3. mammoth — muqobil sof-Python .doc/.docx o'quvchi
    try:
        import mammoth
        with open(path, "rb") as f:
            result = mammoth.extract_raw_text(f)
        if result.value and len(result.value.strip()) > 50:
            txt_path = os.path.join(outdir, Path(path).stem + ".txt")
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(result.value)
            log.info(f"DOC → TXT (mammoth): {Path(path).name}")
            return txt_path
    except Exception as e:
        log.warning(f"mammoth xato: {e}")

    # 4. Zaxira: serverda LibreOffice bo'lsa (majburiy emas)
    try:
        import shutil, subprocess
        office = shutil.which("soffice") or shutil.which("libreoffice")
        if office:
            subprocess.run([office, "--headless", "--convert-to", "txt:Text", path, "--outdir", outdir],
                           capture_output=True, timeout=120)
            txt_path = os.path.join(outdir, Path(path).stem + ".txt")
            if os.path.exists(txt_path) and os.path.getsize(txt_path) > 50:
                log.info(f"DOC → TXT (LibreOffice): {Path(path).name}")
                return txt_path
    except Exception as e:
        log.warning(f"LibreOffice zaxirasi xato: {e}")

    log.error(f"DOC o'qilmadi (eski .doc formati juda eski/buzilgan bo'lishi mumkin): {path}")
    return ""


# ═══════════════════════════════════════════════════════════
#  DOCX PARSER — barcha jadval va paragraf formatlar
# ═══════════════════════════════════════════════════════════

def _repair_docx_crc(path: str) -> str:
    """
    Ba'zi DOCX fayllarda (odatda tashqi tahrirlash/eksport dasturlaridan
    keyin) ZIP ichidagi rasm qismlarining CRC-32 yozuvi noto'g'ri
    hisoblangan bo'ladi, garchi baytlarning o'zi butun bo'lsa ham.
    Python'ning zipfile moduli CRC mos kelmasa BadZipFile chiqaradi va
    o'qishni butunlay to'xtatadi.

    Bu funksiya ZIP'ni CRC tekshirmasdan, xom offsetlar orqali qayta
    quradi (kerak bo'lsa DEFLATE'ni qo'lda ochib). Muvaffaqiyatli bo'lsa
    yangi vaqtinchalik fayl yo'lini qaytaradi, aks holda asl yo'lni.
    """
    import zipfile, struct, zlib, tempfile as _tf
    try:
        with zipfile.ZipFile(path) as zin:
            bad = []
            for info in zin.infolist():
                try:
                    zin.read(info.filename)
                except Exception:
                    bad.append(info.filename)
            if not bad:
                return path  # buzilgan narsa yo'q

        out_fd, out_path = _tf.mkstemp(suffix=".docx")
        os.close(out_fd)
        with zipfile.ZipFile(path) as zin, \
             zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout, \
             open(path, "rb") as f:
            for info in zin.infolist():
                f.seek(info.header_offset)
                header = f.read(30)
                fields = struct.unpack('<IHHHHHIIIHH', header)
                nlen, elen = fields[9], fields[10]
                f.seek(info.header_offset + 30 + nlen + elen)
                raw = f.read(info.compress_size)
                if info.compress_type == zipfile.ZIP_DEFLATED:
                    try:
                        raw = zlib.decompressobj(-15).decompress(raw)
                    except Exception:
                        pass  # o'z holicha qoldiramiz — o'qib bo'lmasa ham
                        continue
                zout.writestr(info.filename, raw)
        log.warning(f"DOCX CRC-32 buzilgan edi, {len(bad)} ta qism tuzatildi: {Path(path).name}")
        return out_path
    except Exception as e:
        log.warning(f"_repair_docx_crc muvaffaqiyatsiz: {e}")
        return path


def _parse_docx(path: str) -> list:
    try:
        from docx import Document
        doc = Document(path)
    except Exception as e:
        if 'NULL' in str(e):
            log.warning(f"DOCX NULL rel, ZIP fallback: {e}")
            return _parse_docx_via_zip(path)
        if 'Bad CRC' in str(e) or 'BadZipFile' in type(e).__name__:
            log.warning(f"DOCX CRC xatosi, tuzatishga urinamiz: {e}")
            repaired = _repair_docx_crc(path)
            if repaired != path:
                try:
                    doc = Document(repaired)
                except Exception as e2:
                    log.warning(f"Tuzatilgan DOCX ham ochilmadi, ZIP fallback: {e2}")
                    return _parse_docx_via_zip(repaired)
            else:
                return _parse_docx_via_zip(path)
        else:
            log.error(f"DOCX ochilmadi: {e}")
            return []

    # FORMAT B ni BIRINCHI tekshiramiz — ==== + # + ++++ eng aniq marker
    single = [t for t in doc.tables if 1 <= len(t.columns) <= 2]
    if single:
        tlines = []
        for t in single:
            for row in t.rows:
                tlines.append(row.cells[0].text.strip())
            tlines.append("+++++")
        if _is_eq_format(tlines):
            q = _parse_eq_hash(tlines)
            if q:
                return q

    # FORMAT D1/D2/D3: Ko'p ustunli jadvallar
    def _is_real_table(t):
        if len(t.rows) < 5:
            return False
        hdr = " ".join(c.text.strip().lower() for c in t.rows[0].cells)
        return any(k in hdr for k in ["savol","вопрос","topshiriq","question","test"]) or len(t.rows) >= 15

    multicol = [t for t in doc.tables if len(t.columns) >= 4 and _is_real_table(t)]
    if multicol:
        # FORMAT D3: A|B|C|D ustunli jadval
        hdr_upper = [c.text.strip().upper() for c in multicol[0].rows[0].cells]
        if any(h in ("A","B","C","D") for h in hdr_upper):
            q = _parse_abcd_table(multicol)
            if q:
                return q

        # FORMAT D1: Sarlavhali jadval (Savol|To'g'ri|Muqobil)
        q = _parse_table_multicol(multicol)
        if q:
            return q

    # FORMAT D2: Juft ustunli jadval
    double_col = [t for t in doc.tables if len(t.columns) >= 8 and _is_real_table(t)]
    if double_col:
        q = _parse_table_double_col(double_col)
        if q:
            return q

    # FORMAT E: 5x1 jadval (savol + 4 variant, har jadval = 1 savol)
    # ==== belgisi yo'q bo'lsa ishlaydi
    single_1col = [t for t in doc.tables
                   if len(t.columns) == 1 and 3 <= len(t.rows) <= 8]
    if single_1col:
        q = _parse_5x1_tables(single_1col)
        if q:
            return q

    # Paragraflardan
    from utils.quiz_text import bold_marked_texts
    lines = [t.strip() for t in bold_marked_texts(list(doc.paragraphs)) if t.strip()]   # qalin javob → "*A)"

    # FORMAT B: paragraflar ==== + # + ++++
    if _is_eq_format(lines):
        q = _parse_eq_hash(lines)
        if q:
            return q

    # FORMAT H2: Raqamli savollar ("1. Matn?") + rasm savoldan OLDIN
    # (rasm o'zidan keyingi savolga tegishli), to'g'ri javob "*" bilan
    if doc.inline_shapes:
        try:
            q = _parse_docx_numbered_with_images(doc)
            if q:
                return q
        except Exception as _e:
            log.warning(f"_parse_docx_numbered_with_images: {_e}")

    # FORMAT H: Rasmli savollar ("#" prefiksli, rasm savoldan keyin)
    if doc.inline_shapes:
        try:
            q = _parse_docx_with_images(doc)
            if q:
                return q
        except Exception as _e:
            log.warning(f"_parse_docx_with_images: {_e}")

    # FORMAT G / I / F: bular erkin (belgi-tuzilmasiz) formatlar, birinchisi mos kelsa qolganlari
    # ko'rilmay qolardi (masalan, standart "1.Savol / *A)..." faylini FORMAT I noto'g'ri,
    # belgisiz o'qib yuborardi). Endi uchalasi ham sinaladi va eng yaxshisi tanlanadi
    # (teng bo'lsa — eski tartib: G, I, F).
    cands = []
    if any('\n' in l for l in lines):
        q = _parse_paragraph_per_question(lines)
        if q:
            cands.append(("G", q))

    # FORMAT I: Har QATOR = alohida paragraf (raqamsiz, prefikssiz),
    # savol so'roq/ikki nuqta/bo'sh joy bilan, variantlar ketma-ket,
    # to'g'ri javob "+" bilan belgilangan (label A)/B)/C)/D) bo'lishi shart emas).
    flat_lines = []
    for l in lines:
        flat_lines.extend(s.strip() for s in l.split('\n') if s.strip())
    q = _parse_loose_paragraphs(flat_lines)
    if q:
        cands.append(("I", q))

    # FORMAT F: Standart raqamli
    full_text = "\n".join(lines)
    q = parse_text(full_text)
    if q:
        cands.append(("F", q))

    if cands:
        return _pick_best([(n, _sanitize_questions(c)) for n, c in cands])[1]

    # FORMAT F2: Variantsiz
    return _parse_question_list_only(lines)


def _parse_table_double_col(tables) -> list:
    """
    FORMAT D2: Juft ustunli jadval
    Har ustun 2 marta takrorlangan:
    | № | № | Savol | Savol | To'g'ri | To'g'ri | Muqobil | Muqobil |
    Faqat juft indeksli ustunlarni olamiz: 0,2,4,6,8...
    """
    LBL = ["A", "B", "C", "D", "E", "F", "G", "H"]
    questions = []
    for table in tables:
        if not table.rows or len(table.columns) < 6:
            continue
        # Header dan unique ustunlarni topamiz (har 2-ustun)
        header = [c.text.strip().lower() for c in table.rows[0].cells]
        # Juft indeksli ustunlar (0,2,4,6...)
        unique_cols = list(range(0, len(header), 2))

        q_col = -1; corr_col = -1; alt_cols = []
        for idx in unique_cols:
            h = header[idx] if idx < len(header) else ""
            if any(k in h for k in ["savol","topshiriq","вопрос"]):
                q_col = idx
            elif any(k in h for k in ["to'g'ri","tog'ri","правильн","correct","to`g`ri"]):
                corr_col = idx
            elif any(k in h for k in ["muqobil","variant","альт","incorrect"]):
                alt_cols.append(idx)

        if q_col == -1 or corr_col == -1:
            # Avtomatik: 2-ustun savol, 4-ustun to'g'ri, 6+ muqobil
            if len(unique_cols) >= 3:
                q_col = unique_cols[1] if len(unique_cols) > 1 else 2
                corr_col = unique_cols[2] if len(unique_cols) > 2 else 4
                alt_cols = [unique_cols[i] for i in range(3, min(len(unique_cols), 8))]
            else:
                continue

        for row in table.rows[1:]:
            cells = [c.text.strip() for c in row.cells]
            if len(cells) <= max(q_col, corr_col):
                continue
            q_text  = cells[q_col] if q_col < len(cells) else ""
            correct = cells[corr_col] if corr_col < len(cells) else ""
            alts    = [cells[i] for i in alt_cols if i < len(cells) and cells[i]]
            if not q_text or not correct:
                continue
            # Takrorlanganlarni olib tashlaymiz
            if q_text == (cells[q_col+1] if q_col+1 < len(cells) else ""):
                pass  # Takrorlangan — normaldir
            all_opts = list(dict.fromkeys([correct] + alts))  # unique
            opts = []
            for i, o in enumerate(all_opts):
                lbl = LBL[i] if i < len(LBL) else str(i+1)
                opts.append(o if _has_label(lbl, o) else f"{lbl}) {o}")
            questions.append({
                "type":"multiple_choice","question":q_text,
                "options":opts,"correct":opts[0],
                "explanation":"","accepted_answers":[],"points":1,
                "_marked": True,
            })
    return questions


def _parse_abcd_table(tables) -> list:
    """
    FORMAT D3: A|B|C|D ustunli jadval
    Header: [FanBobi, Savol, A, B, C, D]
    To'g'ri javob belgilanmagan → _marked=False
    """
    LBL = ["A","B","C","D","E","F","G","H"]
    questions = []

    for table in tables:
        if len(table.columns) < 4 or not table.rows:
            continue
        header = [c.text.strip().upper() for c in table.rows[0].cells]

        # A, B, C, D ustunlarini topamiz
        opt_cols = [i for i, h in enumerate(header)
                    if h in ("A","B","C","D","E","F","G","H")]
        q_col    = next((i for i, h in enumerate(header)
                         if any(k in h.lower() for k in
                                ["SAVOL","TEST","TOPSHIRIG","ВОПРОС","TOPSHIRIQ"])), None)

        if not opt_cols:
            continue
        if q_col is None:
            # Avtomatik: birinchi A dan oldingi ustun = savol
            q_col = opt_cols[0] - 1 if opt_cols[0] > 0 else None
        if q_col is None or q_col >= len(header):
            continue
        if len(opt_cols) < 2:
            continue

        for row in table.rows[1:]:
            cells = [re.sub(r"\s+", " ", c.text).strip() for c in row.cells]
            if len(cells) <= max(q_col, max(opt_cols)):
                continue
            q_text = cells[q_col] if q_col < len(cells) else ""
            if not q_text or len(q_text) < 5:
                continue
            variants = [cells[ci] for ci in opt_cols if ci < len(cells) and cells[ci]]
            if len(variants) < 2:
                continue
            opts = []
            for i, v in enumerate(variants):
                lbl = LBL[i] if i < len(LBL) else str(i+1)
                opts.append(v if _has_label(lbl, v) else f"{lbl}) {v}")
            questions.append({
                "type": "multiple_choice", "question": q_text,
                "options": opts, "correct": "",  # Belgi yo'q — A variant TO'G'RI DEB OLINMAYDI
                "explanation": "", "accepted_answers": [], "points": 1,
                "_marked": False,
            })
    return questions


def _parse_5x1_tables(tables) -> list:
    """
    FORMAT E: 5x1 jadval — har jadval = 1 savol
    Qator 0: Savol matni
    Qator 1-4: Variantlar (to'g'ri javob belgilanmagan → differential)
    """
    LBL = ["A","B","C","D","E","F","G","H"]
    questions = []
    for table in tables:
        if len(table.columns) != 1:
            continue
        rows = [r.cells[0].text.strip() for r in table.rows if r.cells[0].text.strip()]
        if len(rows) < 3:
            continue
        q_text   = rows[0]
        variants = rows[1:]

        # Differential analysis bilan to'g'ri javobni topamiz
        raw = [f"= {v}" for v in variants]  # = prefix qo'shamiz
        clean_v, correct_idx = _find_correct_by_diff(raw)

        opts = []
        for i, v in enumerate(variants[:8]):
            lbl = LBL[i] if i < len(LBL) else str(i+1)
            opts.append(v if _has_label(lbl, v) else f"{lbl}) {v}")

        questions.append({
            "type":"multiple_choice","question":q_text,
            "options":opts,
            "correct":opts[correct_idx] if correct_idx >= 0 else "",
            "explanation":"","accepted_answers":[],"points":1,
            # Differensial tahlil orqali aniq topilgan bo'lsa belgilangan,
            # aks holda belgilanmagan — A variant TO'G'RI DEB OLINMAYDI
            "_marked": correct_idx >= 0,
        })
    return questions


def _parse_paragraph_per_question(lines: list) -> list:
    """
    FORMAT G: Har paragraf = 1 to'liq savol (raqam yo'q)

    Har element ichida \n bilan ajratilgan:
      Savol matni
      A) Variant 1
      B) ✅ To'g'ri variant
      C) Variant 3

    Har paragraf MUSTAQIL parse qilinadi.
    """
    LBL = ["A","B","C","D","E","F","G","H"]
    questions = []

    for raw_para in lines:
        # \n bo'lmasa — bu format emas
        if '\n' not in raw_para:
            continue

        sub = [l.strip() for l in raw_para.split('\n') if l.strip()]
        if len(sub) < 3:
            continue

        # Birinchi variant qatorini topamiz
        first_opt = None
        for idx, l in enumerate(sub):
            if re.match(r'^[A-Ha-h1-9]\s*[).]', l):
                first_opt = idx
                break

        if first_opt is None or first_opt == 0:
            continue

        # Savol matni
        q_text = ' '.join(sub[:first_opt]).strip()
        if not q_text:
            continue

        # Variantlar — FAQAT bu paragraf ichidagi
        opts = []
        correct_idx = -1

        for opt_line in sub[first_opt:]:
            vm = re.match(r'^([A-Ha-h1-9])\s*[).](.*)', opt_line)
            if not vm:
                continue

            label = vm.group(1).upper()
            rest  = vm.group(2).strip()
            is_correct = False

            # Boshida marker: ✅ * + # ...
            m_start = re.match(
                r'^([✅✓✔★☑•►→√■●▶◆*#+@]|={1,}[*+#]?|-{1,2})\s*(.+)',
                rest
            )
            if m_start:
                is_correct = True
                rest = m_start.group(2).strip()
            else:
                # Oxirida marker
                m_end = re.match(r'^(.+?)\s*([✅✓✔★☑•►→√■●▶◆*#+@])\s*$', rest)
                if m_end:
                    is_correct = True
                    rest = m_end.group(1).strip()

            if not rest:
                continue

            clean = f"{label}) {rest}"
            if is_correct and correct_idx == -1:
                correct_idx = len(opts)
            opts.append(clean)

        if len(opts) < 2:
            continue

        has_mark = correct_idx >= 0

        questions.append({
            "type":             "multiple_choice",
            "question":         q_text,
            "options":          opts,
            "correct":          opts[correct_idx] if has_mark else "",
            "explanation":      "",
            "accepted_answers": [],
            "points":           1,
            "_marked":          has_mark,
        })

    return questions


# ═══════════════════════════════════════════════════════════
#  FORMAT I: Har QATOR alohida paragraf, label/raqamsiz savol,
#  prefikssiz variantlar, to'g'ri javob "+" bilan belgilangan
#  (Word'da extract-text orqali olingan ko'rinish):
#
#    Savol matni?
#    Variant 1
#    +To'g'ri variant
#    Variant 3
#    Variant 4
#
#  Variantlar A)/B)/C)/D) prefiksli bo'lsa ham ishlaydi (aralash holatlar).
# ═══════════════════════════════════════════════════════════

def _looks_like_loose_question(line: str) -> bool:
    """
    Qator savol matniga o'xshaydimi — label/raqamsiz, variant emasligini tekshiradi.
    Belgilar: "?" yoki ":" bilan tugashi, bo'sh joy ifodalari (___, ------),
    yoki "N. " bilan boshlanishi (raqamli savol).
    """
    clean = line.replace('*', '').strip()
    if not clean:
        return False
    if clean.startswith('+'):
        return False
    if re.match(r'^[+]?[A-Ha-h]\s*[).]', clean):
        return False
    if clean.startswith('- '):
        inner = clean[2:].strip()
        if inner.startswith('+') or re.match(r'^[A-Ha-h]\s*[).]', inner):
            return False
    if clean.endswith('?') or clean.endswith(':'):
        return True
    if '___' in clean or '------' in clean or '______' in clean:
        return True
    if re.match(r'^\d+[.)]\s', clean):
        return True
    return False


def _clean_loose_option(line: str) -> tuple:
    """
    Bitta variant qatorini tozalaydi.
    Qaytaradi: (toza_matn, is_correct)
    """
    o = line.strip()
    o = o.replace('**', '').strip()
    if o.startswith('- '):
        o = o[2:].strip()
    is_correct = False
    if o.startswith('+'):
        is_correct = True
        o = o[1:].strip()
    # Allaqachon mavjud bo'lgan A)/B)/C)/D) prefiksini olib tashlaymiz
    # (keyinroq label qayta qo'yiladi — bir xil formatga keltirish uchun)
    m = re.match(r'^[+]?([A-Ha-h])\s*[).]\s*(.*)$', o)
    if m:
        o = m.group(2).strip()
    return o, is_correct


def _parse_loose_paragraphs(lines: list) -> list:
    """
    FORMAT I: Har savol va har variant — ALOHIDA, mustaqil paragraf
    (orasida \n yo'q — DOCX'da har bo'lim alohida paragraf bo'lganda).

    Mantiq:
      1. Savolga o'xshagan qatorni topamiz (_looks_like_loose_question)
      2. Undan keyingi ketma-ket Q-bo'lmagan qatorlarni variant deb olamiz
      3. Agar bir nechta Q-qator ketma-ket kelsa — bittasiga birlashtiramiz
         (masalan "Complete the sentence:" + "She ___ her arm...")
      4. "+" bilan boshlangan variant — to'g'ri javob
    """
    LBL = ["A", "B", "C", "D", "E", "F", "G", "H"]

    if not lines:
        return []

    tags = ['Q' if _looks_like_loose_question(l) else 'O' for l in lines]

    # Savol bo'lmagan birinchi qatorlar bo'lsa — tashlab yuboramiz
    items = list(lines)

    # Ketma-ket Q qatorlarni bitta savolga birlashtiramiz
    merged_items = []
    merged_tags = []
    i = 0
    n = len(items)
    while i < n:
        if tags[i] == 'Q':
            text = items[i]
            j = i + 1
            while j < n and tags[j] == 'Q':
                text = text + ' ' + items[j]
                j += 1
            merged_items.append(text)
            merged_tags.append('Q')
            i = j
        else:
            merged_items.append(items[i])
            merged_tags.append('O')
            i += 1

    questions = []
    n2 = len(merged_items)
    i = 0
    while i < n2:
        if merged_tags[i] != 'Q':
            i += 1
            continue

        q_text = merged_items[i].replace('**', '').strip()
        q_text = q_text[2:].strip() if q_text.startswith('- ') else q_text
        q_text = re.sub(r'^\d+[.)]\s*', '', q_text)

        j = i + 1
        variants = []
        correct_idx = -1
        while j < n2 and merged_tags[j] == 'O':
            opt_text, is_correct = _clean_loose_option(merged_items[j])
            if opt_text:
                if is_correct and correct_idx == -1:
                    correct_idx = len(variants)
                variants.append(opt_text)
            j += 1

        if q_text and len(variants) >= 2:
            opts = []
            for k, v in enumerate(variants):
                lbl = LBL[k] if k < len(LBL) else str(k + 1)
                opts.append(f"{lbl}) {v}")
            has_mark = correct_idx >= 0
            questions.append({
                "type":             "multiple_choice",
                "question":         q_text,
                "options":          opts,
                "correct":          opts[correct_idx] if has_mark else "",
                "explanation":      "",
                "accepted_answers": [],
                "points":           1,
                "_marked":          has_mark,
            })

        i = j if j > i else i + 1

    return questions


# ═══════════════════════════════════════════════════════════
#  FORMAT J: Savol/variant markersiz, to'g'ri javob BELGISIZ
#  (Test banki andozasi — PDF/TXT, ko'pincha sahifa raqamlari
#  va qator-wrap muammolari bilan birga keladi):
#
#    Savol matni?
#    Variant 1
#    Variant 2
#    Variant 3
#    Variant 4
#
#  Belgi (*, +, # va h.k.) UMUMAN YO'Q — qaysi variant to'g'ri
#  ekanini matndan aniqlash imkonsiz. Shuning uchun "correct"
#  BO'SH qoldiriladi va _marked=False qaytariladi — bot bu
#  savollarni "belgilanmagan" deb ko'rsatib, foydalanuvchiga
#  Seryalik javob / AI bilan yechish / Adminga murojaat
#  menyusini taqdim etadi (birinchi variantni "to'g'ri" deb
#  taxmin qilish XATO — bu chalg'ituvchi bo'lardi).
# ═══════════════════════════════════════════════════════════

def _strip_page_numbers(lines: list) -> list:
    """Mustaqil sahifa raqami qatorlarini (faqat 1-3 xonali raqam) olib tashlaydi."""
    return [l for l in lines if not re.match(r'^\d{1,3}$', l.strip())]


def _looks_like_marker_free_question(line: str) -> bool:
    """
    FORMAT J uchun savol qatorini aniqlaydi.
    Belgilar: "?" yoki ":" yoki "..." yoki "-" bilan tugashi,
    yoki bo'sh joy ifodasi (___, ...) borligi.
    (_looks_like_loose_question dan farqi — raqamli boshlanishni
    talab qilmaydi, chunki bu formatda savollar deyarli hech qachon
    "1." kabi raqamlanmaydi.)
    """
    clean = line.strip()
    if not clean:
        return False
    s = clean.rstrip()
    if s.endswith('?') or s.endswith(':') or s.endswith('...'):
        return True
    if s.endswith('-') and len(s) > 3:
        return True
    if '___' in s or '......' in s:
        return True
    return False


def _parse_marker_free_sequential(lines: list) -> list:
    """
    FORMAT J: Har savol va variant alohida qatorda, hech qanday
    to'g'ri-javob belgisi yo'q. Variantlar soni odatda 3-5 ta.

    Qaysi variant to'g'ri ekanini aniqlab bo'lmaydi — shuning uchun
    "correct" BO'SH ("") qoldiriladi, "_marked": False qaytariladi.
    Bot bunday savollarni "belgilanmagan" deb belgilab, Seryalik
    javob / AI bilan yechish / Adminga murojaat orqali to'ldirishni
    so'raydi.

    PDF dan kelgan matnda savol matni ba'zan 2 qatorga bo'linib
    qolishi mumkin (sahifa kengligi sababli) — bunday hollarda
    ketma-ket "savolga o'xshash" qatorlar bittasiga birlashtiriladi.
    """
    if not lines:
        return []

    items = _strip_page_numbers(lines)
    if not items:
        return []

    tags = ['Q' if _looks_like_marker_free_question(l) else 'O' for l in items]

    # Ketma-ket Q qatorlarni bitta savolga birlashtiramiz (PDF wrap holati)
    merged_items, merged_tags = [], []
    i, n = 0, len(items)
    while i < n:
        if tags[i] == 'Q':
            text = items[i]
            j = i + 1
            while j < n and tags[j] == 'Q':
                text = text + ' ' + items[j]
                j += 1
            merged_items.append(text)
            merged_tags.append('Q')
            i = j
        else:
            merged_items.append(items[i])
            merged_tags.append('O')
            i += 1

    questions = []
    n2 = len(merged_items)
    i = 0
    while i < n2:
        if merged_tags[i] != 'Q':
            i += 1
            continue

        q_text = merged_items[i].strip()

        j = i + 1
        variants = []
        while j < n2 and merged_tags[j] == 'O':
            v = merged_items[j].strip()
            if v:
                variants.append(v)
            j += 1

        # Kamida 2 ta variant bo'lishi shart (aks holda bu savol emas)
        if q_text and len(variants) >= 2:
            LBL = ["A", "B", "C", "D", "E", "F", "G", "H"]
            opts = []
            for k, v in enumerate(variants):
                lbl = LBL[k] if k < len(LBL) else str(k + 1)
                opts.append(f"{lbl}) {v}")
            questions.append({
                "type":             "multiple_choice",
                "question":         q_text,
                "options":          opts,
                "correct":          "",   # Belgi yo'q — A variant TO'G'RI DEB OLINMAYDI
                "explanation":      "",
                "accepted_answers": [],
                "points":           1,
                "_marked":          False,
            })

        i = j if j > i else i + 1

    return questions


def _parse_question_list_only(lines: list) -> list:
    """
    FORMAT F: Faqat savollar ro'yxati (variantsiz)
    Har qator = alohida savol. Variantlar yo'q → AI kerak.
    """
    questions = []
    for line in lines:
        line = line.strip()
        if len(line) < 10:
            continue
        q_text = re.sub(r"^\d+\s*[.)]\s*", "", line).strip()
        if not q_text:
            continue
        questions.append({
            "type":"multiple_choice","question":q_text,
            "options":["A) —","B) —","C) —","D) —"],
            "correct":"",  # Variantlarning o'zi yo'q — A) — TO'G'RI DEB OLINMAYDI
            "explanation":"","accepted_answers":[],"points":1,
            "_marked": False,
        })
    return questions


def _parse_table_multicol(tables) -> list:
    """Ko'p ustunli jadval: Savol | To'g'ri | Muqobil | Muqobil"""
    questions = []
    LBL = ["A", "B", "C", "D", "E", "F", "G", "H"]
    for table in tables:
        if not table.rows or len(table.columns) < 4:
            continue
        header = [c.text.strip().lower() for c in table.rows[0].cells]
        q_col = -1; corr_col = -1; alt_cols = []
        for i, h in enumerate(header):
            if any(k in h for k in ["savol", "topshiriq", "вопрос", "test"]):
                q_col = i
            elif any(k in h for k in ["to'g'ri", "tog'ri", "правильн", "correct"]):
                corr_col = i
            elif any(k in h for k in ["muqobil", "variant", "альт"]):
                alt_cols.append(i)
        if q_col == -1 or corr_col == -1:
            if len(header) >= 4:
                q_col = 1; corr_col = 2
                alt_cols = list(range(3, min(len(header), 7)))
            else:
                continue
        for row in table.rows[1:]:
            cells = [c.text.strip() for c in row.cells]
            if len(cells) <= max(q_col, corr_col):
                continue
            q_text = cells[q_col]
            correct = cells[corr_col]
            alts = [cells[i] for i in alt_cols if i < len(cells) and cells[i]]
            if not q_text or not correct:
                continue
            all_opts = [correct] + alts
            opts = []
            for i, o in enumerate(all_opts):
                lbl = LBL[i] if i < len(LBL) else str(i+1)
                opts.append(o if _has_label(lbl, o) else f"{lbl}) {o}")
            questions.append({
                "type": "multiple_choice", "question": q_text,
                "options": opts, "correct": opts[0],
                "explanation": "", "accepted_answers": [], "points": 1,
                "_marked": True,
            })
    return questions


# ═══════════════════════════════════════════════════════════
#  FORMAT B: ==== + # + ++++ parser  (asosiy logika)
# ═══════════════════════════════════════════════════════════

def _is_eq_format(lines: list) -> bool:
    has_eq   = any(re.match(r"^={3,}$", l) for l in lines)
    has_plus = any(re.match(r"^\+{3,}$", l) for l in lines)
    return has_eq and has_plus


def _clean_text(text: str) -> str:
    """Matnni tozalaydi: bold, pipe, ko'p bo'shliq, bosh raqam"""
    import re as _re
    text = _re.sub(r'\*\*', '', text)
    text = _re.sub(r'\|', '', text)
    text = _re.sub(r'[ \t]+', ' ', text)
    text = _re.sub(r'^\d+[\.)\]]\s*', '', text)
    return text.strip()


def _is_valid_block(parts: list) -> bool:
    if not parts or len(parts[0]) > 800:
        return False
    return any(len(a.strip()) < 200 for a in parts[1:])


def _clean_table_block(block: str) -> str:
    lines = block.split('\n')
    if not any('|' in l for l in lines):
        return block
    cells = []
    for line in lines:
        line = line.strip()
        if not line.startswith('|'):
            if line: cells.append(line)
            continue
        if re.match(r'^\|[\s\-\|]+\|$', line):
            continue
        parts = [p.strip() for p in line.split('|') if p.strip()]
        for p in parts:
            if not re.match(r'^=+$', p):
                cells.append(p)
    return '\n'.join(cells)


def _split_merged_block(parts: list) -> list:
    """FORMAT B: savollar orasidagi "++++" yozilmagan bo'lsa, ikki savol bir blokka tushadi
    (birinchi savol + variantlar, so'ng 2-savol matni + variantlar; ikkalasida '#' bor).
    Aniq belgi: '#' siz, '?' bilan tugaydigan element — o'zidan oldin ham, keyin ham '#' bor.
    Aks holda blok o'zgarishsiz qaytariladi."""
    if len(parts) < 7:
        return [parts]
    hashes = [i for i, p_ in enumerate(parts) if i > 0 and p_.lstrip().startswith("#")]
    if len(hashes) < 2:
        return [parts]
    for j in range(3, len(parts) - 2):
        p_ = parts[j].strip()
        if p_.startswith("#") or not p_.endswith("?") or len(p_) < 12:
            continue
        if any(h < j for h in hashes) and any(h > j for h in hashes):
            return _split_merged_block(parts[:j]) + _split_merged_block(parts[j:])
    return [parts]


def _parse_eq_hash(lines: list) -> list:
    """
    Asosiy logika (hujjatdan):
      +++ / ++++ → savollar chegarasi
      ==== → savol/javob chegarasi
      #    → to'g'ri javob belgisi
    """
    LBL = ["A", "B", "C", "D", "E", "F", "G", "H"]
    questions = []

    content = "\n".join(lines)

    # 1-QADAM: ++++ bo'yicha bloklarga ajratish
    # 3+ plus belgisi savollar chegarasi sifatida qo'llab-quvvatlanadi: +++, ++++, ...
    blocks = re.split(r'\+{3,}', content)
    blocks = [b.strip() for b in blocks if b.strip()]

    groups = []
    for block in blocks:
        block = _clean_table_block(block)

        # 2-QADAM: ==== bo'yicha parts ga ajratish
        parts = re.split(r'={3,}', block)
        parts = [p.strip() for p in parts if p.strip()]
        # "++++" unutilgan bo'lsa, ikki savol bitta blokka qo'shilib qoladi — ajratamiz
        groups.extend(_split_merged_block(parts))

    for parts in groups:
        if len(parts) < 2:
            continue
        if not _is_valid_block(parts):
            continue

        question = _clean_text(parts[0])
        if not question:
            continue

        # 3-QADAM: # bilan to'g'ri javobni topish
        correct_idx = -1
        clean_answers = []

        for ans in parts[1:]:
            ans = ans.strip()
            if ans.startswith('#'):
                if correct_idx == -1:
                    correct_idx = len(clean_answers)
                clean_answers.append(_clean_text(ans[1:]))
            else:
                clean_answers.append(_clean_text(ans))

        clean_answers = [a for a in clean_answers if a]
        if not clean_answers:
            continue

        has_mark = correct_idx != -1
        if has_mark and correct_idx >= len(clean_answers):
            # Xavfsizlik: marker topildi, lekin index chegaradan tashqari
            # chiqib ketgan bo'lsa (kutilmagan holat) — belgilanmagan deb olamiz
            has_mark = False
            correct_idx = -1

        opts = []
        for i, ans in enumerate(clean_answers):
            lbl = LBL[i] if i < len(LBL) else str(i + 1)
            opts.append(ans if _has_label(lbl, ans) else f"{lbl}) {ans}")

        questions.append({
            "type":             "multiple_choice",
            "question":         question,
            "options":          opts,
            "correct":          opts[correct_idx] if has_mark else "",
            "explanation":      "",
            "accepted_answers": [],
            "points":           1,
            "_marked":          has_mark,
        })

    return questions


# ═══════════════════════════════════════════════════════════
#  PDF PARSER
# ═══════════════════════════════════════════════════════════

def _parse_pdf(path: str) -> list:
    try:
        import pdfplumber
        pages = []
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    pages.append(t)
        full_text = "\n".join(pages)
    except Exception as e:
        log.error(f"PDF ochilmadi: {e}")
        return []

    lines = [l.strip() for l in full_text.split("\n") if l.strip()]

    # ─── MATNNI O'Z FORMATIDA PARSE QILAMIZ ───
    parsed = None
    q_cnt   = sum(1 for l in lines if l.startswith("?"))
    var_cnt = sum(1 for l in lines if any(l.startswith(v) for v in _VAR_STARTS))

    # FORMAT C: ? savol + = variant (differential)
    if q_cnt > 0 and var_cnt > q_cnt:
        parsed = _parse_question_eq(full_text)
    # FORMAT C2: ? savol, markersiz variantlar
    if not parsed and q_cnt > 0:
        parsed = _parse_question_no_marker(lines)
    # FORMAT B: ==== + ++++
    if not parsed and _is_eq_format(lines):
        parsed = _parse_eq_hash(lines)
    # FORMAT A: standart
    if not parsed:
        parsed = parse_text(full_text)
        # Sifat tekshiruvi: agar matn uzun bo'lib, juda kam savol
        # topilgan bo'lsa — bu FORMAT A mos kelmaganidan dalolat
        # beradi (masalan, raqamsiz FORMAT J matni "1 ta chiqindi
        # savol"ga aylanib qolishi mumkin). Bunday holda rad etamiz,
        # FORMAT J o'rniga ishlasin.
        if parsed and len(lines) > 30 and len(parsed) < max(3, len(lines) // 30):
            parsed = None
    # FORMAT J: savol/variant markersiz, ? yoki : bilan tugaydi,
    # birinchi variant = to'g'ri javob (test banki konventsiyasi).
    # ENG OXIRGI fallback — faqat boshqa hech qaysi format mos kelmasa
    # ishlatiladi (aks holda raqamli A)/B)/*/+ belgili savollarni
    # noto'g'ri ravishda tutib olib, to'g'ri javob belgisini yo'qotib
    # yuborishi mumkin).
    if not parsed:
        parsed = _parse_marker_free_sequential(lines)

    # ─── UNIVERSAL RASM BIRIKTIRISH ───
    # Format qanday bo'lishidan qat'i nazar, rasmlarni savollarga biriktiramiz
    if parsed:
        try:
            parsed = _attach_pdf_images(path, parsed, full_text)
        except Exception as _ie:
            log.warning(f"Rasm biriktirish: {_ie}")
        try:
            parsed = _apply_pdf_red_answers(path, parsed)
        except Exception as _re:
            log.warning(f"Qizil javob: {_re}")
        return parsed

    # Agar hech narsa topilmasa — bo'sh
    return parse_text(full_text)



# ═══════════════════════════════════════════════════════════
#  PDF: QIZIL RANGDAGI TO'G'RI JAVOB
# ═══════════════════════════════════════════════════════════
#
#  Ba'zi PDF testlarda to'g'ri variant qizil rangda yozilgan (masalan «Izoh: To'g'ri
#  javoblar qizil rangda ajratib ko'rsatilgan»). Matn qatorlari va rang fitz orqali olinadi,
#  savol va variantlar esa parse qilingan natijadagi tartib bo'yicha ketma-ket topiladi.
#  Qoida faqat shu fayl uchun ishlaydi: savollarning aksariyatida AYNAN BITTA variant
#  qizil bo'lsa, qizil variantlar to'g'ri javob deb olinadi. Aks holda hech narsa o'zgarmaydi.

_RED_MIN_SHARE = 0.6      # savollarning kamida shu ulushida bitta qizil variant bo'lsa
_RED_LOOKAHEAD = 60       # savol qatori shu qadar qatordan oldinroqda qidiriladi


def _is_red(color: int) -> bool:
    r, g, b = (color >> 16) & 255, (color >> 8) & 255, color & 255
    return r >= 170 and g <= 100 and b <= 100


def _pdf_color_lines(path: str) -> list:
    """PDF matn qatorlari tartibida: [(matn, qizilmi)]. Qizil = qatordagi harflarning
    ko'pchiligi qizil rangda. Xato bo'lsa bo'sh ro'yxat (parser buzilmaydi)."""
    try:
        import fitz
    except ImportError:
        return []
    out = []
    try:
        doc = fitz.open(path)
        for page in doc:
            for blk in page.get_text("dict").get("blocks", []):
                if blk.get("type") != 0:
                    continue
                for line in blk.get("lines", []):
                    txt, red_chars, all_chars = "", 0, 0
                    for sp in line.get("spans", []):
                        t = sp.get("text", "")
                        txt += t
                        n = sum(1 for ch in t if not ch.isspace())
                        all_chars += n
                        if _is_red(int(sp.get("color", 0))):
                            red_chars += n
                    txt = txt.strip()
                    if txt:
                        out.append((txt, all_chars > 0 and red_chars * 2 > all_chars))
        doc.close()
    except Exception as e:
        log.warning(f"PDF rang o'qilmadi: {e}")
        return []
    return out


def _rnorm(s: str) -> str:
    """Solishtirish uchun: kichik harf, faqat harf/raqam (label va bo'shliqsiz)."""
    s = re.sub(r"^\s*[A-Ja-j0-9]{1,3}\s*[).]\s*", "", str(s))
    return re.sub(r"[\W_]+", "", s.lower())


def _apply_pdf_red_answers(path: str, questions: list) -> list:
    """Qizil variantni to'g'ri javob deb belgilaydi. Faqat qoida fayl uchun to'g'ri kelsa."""
    if not questions or not any(q.get("options") for q in questions):
        return questions
    lines = _pdf_color_lines(path)
    if not any(red for _, red in lines):
        return questions

    from utils.quiz_model import set_correct
    norm_lines = [(_rnorm(t), red) for t, red in lines]
    plan = []                     # (question, index)
    checked = 0
    p = 0
    for q in questions:
        opts = q.get("options") or []
        qn = _rnorm(q.get("question", ""))[:25]
        if not opts or len(qn) < 4:
            continue
        # 1) savol qatorini topamiz (ketma-ket, oldinga qarab)
        qi = None
        for i in range(p, min(len(norm_lines), p + _RED_LOOKAHEAD)):
            if qn in norm_lines[i][0]:
                qi = i
                break
        if qi is None:
            continue
        checked += 1
        # 2) variantlarni ketma-ket topamiz; har birining qizilligi
        j = qi + 1
        reds, ok = [], True
        for k, opt in enumerate(opts):
            on = _rnorm(opt)[:20]
            if len(on) < 2:
                ok = False
                break
            found = None
            for m in range(j, min(len(norm_lines), j + 12)):
                if norm_lines[m][0].startswith(on):
                    found = m
                    break
            if found is None:
                ok = False
                break
            if norm_lines[found][1]:
                reds.append(k)
            j = found + 1
        p = j if ok else qi + 1
        if ok and len(reds) == 1:
            plan.append((q, reds[0]))

    # 3) qoida shu fayl uchun to'g'rimi: savollarning ulushi yetarlimi
    if checked == 0 or len(plan) / checked < _RED_MIN_SHARE:
        return questions
    for q, idx in plan:
        try:
            set_correct(q, idx)
            q["_marked"] = True
            q["_red_answer"] = True
        except IndexError:
            pass
    log.info(f"PDF qizil javoblar: {len(plan)}/{checked} savol belgilandi")
    return questions


# ═══════════════════════════════════════════════════════════
#  CORRECT MARKERS — Differential Analysis
# ═══════════════════════════════════════════════════════════
#
#  Mohiyat: variantlarni o'zaro taqqosla.
#  Qaysi variant BOSHQALARDAN FARQ QILSA — o'sha TO'G'RI.
#  Hammasi bir xil bo'lsa — BELGILANMAGAN.
#
#  Misol:
#    = Xato 1      marker: "= "
#    =+To'g'ri     marker: "=+"   ← FARQLI → TO'G'RI
#    = Xato 2      marker: "= "
#    = Xato 3      marker: "= "
# ═══════════════════════════════════════════════════════════

# Barcha taniqli variant belgilari (variant boshlanishi)
_VAR_STARTS = (
    '=', '+', '*', '#', '•', '►', '→', '✓', '✔', '√',
    '■', '●', '▶', '◆', '★', '☑', '-', '–', '—',
)


# Prefiksda uchrashi mumkin bo'lgan belgilar: variant belgilari + bo'sh joy + "to'g'ri" belgilari
_PREFIX_CHARS = frozenset(_VAR_STARTS) | frozenset(" \t\u00a0✅☑✔✓√+!")

# Hamma variant bir xil belgi bilan kelganda (hammasi "= ..."): odatda BELGILANMAGAN
# (admin Seryalik/AI bilan hal qiladi). True qilinsa — birinchi variant to'g'ri deb olinadi
# (faqat faylda birorta ham farqli belgi bo'lmasa). Standart: False.
EQ_ALLSAME_FIRST_CORRECT = False   # DOIMIY "birinchisi to'g'ri" deb OLINMAYDI: belgisiz savol — belgilanmagan

# "To'g'ri" ma'nosini beruvchi kuchli belgilar (tire/bo'sh joy esa oddiy matn bo'lishi mumkin)
_STRONG_MARKS = frozenset("+*✓✔√☑★✅")


def _extract_prefix(line: str) -> tuple:
    """
    Qatordan prefiks (marker) va toza matnni ajratadi.
    
    Qaytaradi: (prefix: str, clean: str) | (None, None) variant emas
    
    Misol:
      "=+To'g'ri"   → ("=+", "To'g'ri")
      "= Xato"      → ("= ", "Xato")
      "=Xato"       → ("=", "Xato")
      "*To'g'ri"    → ("*", "To'g'ri")
      "Oddiy matn"  → (None, None)
    """
    s = line.strip()
    if not s:
        return None, None
    
    # Variant belgisi bilan boshlanadimi?
    starts_with_marker = any(s.startswith(v) for v in _VAR_STARTS)
    if not starts_with_marker:
        return None, None
    
    # Prefiks = boshidagi BELGI-simvollar va bo'sh joylar ketma-ketligi.
    # («», "", (, [ kabi matn belgilari prefiksga kirmaydi — aks holda
    #  "= «Toshkent»" va "= Samarqand" noto'g'ri "farqli" bo'lib qolardi.)
    prefix = ""
    for ch in s:
        if ch in _PREFIX_CHARS:
            prefix += ch
        else:
            break
    
    clean = s[len(prefix):].strip()
    if not clean:
        return None, None
    
    return prefix, clean


def _find_correct_by_diff(raw_variants: list, guess_first: bool = False) -> tuple:
    """
    Differential analysis bilan to'g'ri javobni topadi.
    
    Qaytaradi: (variants: list[str], correct_idx: int)
      correct_idx = -1 → belgilanmagan
    
    Algoritm:
      1. Har variantdan prefiks ajrat
      2. Prefikslar orasidan ENG KAM UCHRAGANINI top
      3. Faqat 1 marta uchrasa → o'sha TO'G'RI
      4. Hammasi teng → BELGILANMAGAN
    """
    from collections import Counter
    
    parsed = []  # [(prefix, clean_text), ...]
    for raw in raw_variants:
        prefix, clean = _extract_prefix(raw)
        if prefix is None:
            continue
        parsed.append((prefix, clean))
    
    if not parsed:
        return [], -1
    
    # Prefikslarni sanab chiqamiz
    prefixes = [p for p, _ in parsed]
    counts = Counter(prefixes)
    
    correct_idx = -1
    
    if len(counts) > 1:
        # Eng kam uchraydigan prefiks
        min_count = min(counts.values())
        rarest = [p for p, c in counts.items() if c == min_count]
        
        # Teng kam uchragan prefikslar bo'lsa (masalan "- 5 daraja" kabi tire bilan boshlangan
        # oddiy variant ham "farqli" ko'rinadi): faqat KUCHLI belgi (+ * ✓ ✔ √ ☑ ★ ✅) borini olamiz
        if len(rarest) > 1:
            strong = [p for p in rarest if any(ch in _STRONG_MARKS for ch in p)]
            if len(strong) == 1:
                rarest = strong
        # Faqat bitta farqli prefiks bo'lsa — o'sha to'g'ri
        if len(rarest) == 1:
            rare_prefix = rarest[0]
            for i, (p, _) in enumerate(parsed):
                if p == rare_prefix:
                    correct_idx = i
                    break
    
    # Hammasi bir xil belgi: (faqat so'ralsa) birinchi variant to'g'ri
    if correct_idx < 0 and guess_first and len(counts) == 1 and len(parsed) >= 2:
        correct_idx = 0

    # Toza variantlarni qaytaramiz
    clean_variants = [clean for _, clean in parsed]
    return clean_variants, correct_idx


def _parse_question_eq(text: str) -> list:
    """
    FORMAT C — ? savol, variantlar (differential analysis bilan):

    Qo'llab-quvvatlanadigan barcha holatlar:

    Holat 1 — Farqli marker (to'g'ri aniqladi):
      ? Savol
      = Xato 1
      =+ To'g'ri    ← =+ farqli → TO'G'RI
      = Xato 2
      = Xato 3

    Holat 2 — Bitta marker boshqacha:
      ? Savol
      = Variant 1
      * To'g'ri     ← * farqli → TO'G'RI
      = Variant 2
      = Variant 3

    Holat 3 — Hammasi bir xil (belgilanmagan):
      ? Savol
      = Variant 1
      = Variant 2
      = Variant 3
      = Variant 4

    Holat 4 — Eski format (bo'sh joysiz = to'g'ri):
      ? Savol
      = Xato 1
      =To'g'ri      ← bo'sh joy yo'q, boshqalari bo'sh joylik → FARQLI
      = Xato 2
    """
    LBL = ["A", "B", "C", "D", "E", "F", "G", "H"]
    questions = []
    blocks = []     # [(savol_matni, [xom variantlar])]
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    i = 0

    while i < len(lines):
        # Savol qatorini topamiz
        if not lines[i].startswith("?"):
            i += 1
            continue

        # Savol matni
        # Savol belgisi bitta "?" ham, "???" ham bo'lishi mumkin — hammasi olib tashlanadi
        q_parts = [lines[i].lstrip("?").strip()]
        i += 1
        while i < len(lines):
            if lines[i].startswith("?"):
                break
            prefix, _ = _extract_prefix(lines[i])
            if prefix is not None:
                break
            q_parts.append(lines[i])
            i += 1

        q_text = " ".join(q_parts).strip()
        if not q_text:
            continue

        # Xom variantlarni yig'amiz
        raw_variants = []
        while i < len(lines) and not lines[i].startswith("?"):
            prefix, clean = _extract_prefix(lines[i])
            if prefix is not None:
                raw_variants.append(lines[i])
            i += 1

        if not raw_variants:
            continue
        blocks.append((q_text, raw_variants))

    # 1-o'tish: differential tahlil
    results = []
    for q_text, raw in blocks:
        cv, ci = _find_correct_by_diff(raw)
        if cv:
            results.append([q_text, raw, cv, ci])

    # 2-o'tish: faylda birorta ham farqli belgi topilmagan bo'lsa (hammasi "= ...") —
    # har savolning birinchi varianti to'g'ri. Aralash faylda (ba'zi savollar belgilangan)
    # belgisizlari BELGILANMAGAN qoladi — muallif javobni belgilagan, bu yerda unutgan.
    file_has_marks = any(ci >= 0 for _, _, _, ci in results)
    guess_all = EQ_ALLSAME_FIRST_CORRECT and not file_has_marks
    for r in results:
        q_text, raw, clean_variants, correct_idx = r
        guessed = False
        if guess_all and correct_idx < 0:
            _, g_idx = _find_correct_by_diff(raw, guess_first=True)
            if g_idx >= 0:
                correct_idx, guessed = g_idx, True

        # A) B) C) D) label qo'shish
        opts = []
        for j, v in enumerate(clean_variants):
            lbl = LBL[j] if j < len(LBL) else str(j + 1)
            opts.append(v if _has_label(lbl, v) else f"{lbl}) {v}")

        q = {
            "type":             "multiple_choice",
            "question":         q_text,
            "options":          opts,
            "correct":          opts[correct_idx] if correct_idx >= 0 else "",
            "explanation":      "",
            "accepted_answers": [],
            "points":           1,
            "_marked":          correct_idx >= 0,
        }
        if guessed:
            q["_guessed"] = True
        questions.append(q)

    return questions


# ═══════════════════════════════════════════════════════════
#  TXT PARSER
# ═══════════════════════════════════════════════════════════

def _parse_txt(path: str) -> list:
    text = _read_txt(path)
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    # FORMAT C: ? savol + = variant (differential)
    if sum(1 for l in lines if l.startswith("?")) > 0:
        # Avval differential analiz
        q = _parse_question_eq(text)
        if q:
            return q
        # FORMAT C2: ? savol, markersiz variant
        q = _parse_question_no_marker(lines)
        if q:
            return q
    # FORMAT B: ==== + # + ++++
    if _is_eq_format(lines):
        q = _parse_eq_hash(lines)
        if q:
            return q
    # FORMAT A: standart
    q = parse_text(text)
    if q and len(lines) > 30 and len(q) < max(3, len(lines) // 30):
        q = None
    if q:
        return q
    # FORMAT J: savol/variant markersiz, ? yoki : bilan tugaydi,
    # birinchi variant = to'g'ri javob (test banki konventsiyasi).
    # ENG OXIRGI fallback.
    return _parse_marker_free_sequential(lines)

def _read_txt(path: str) -> str:
    for enc in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
        try:
            with open(path, encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            pass
    return ""


# ═══════════════════════════════════════════════════════════
#  FORMAT A — STANDART RAQAMLI (mavjud logika saqlanadi)
# ═══════════════════════════════════════════════════════════

def _parse_text_legacy(text: str) -> list:
    """Eski FORMAT A mantig'i (_parse_block) — to'g'ri javob belgilarini aniq taniydi."""
    text = text.replace("\r\n", "\n")
    blocks = re.split(r"\n(?=\d+[\.)] *\S)", "\n" + text.strip())
    result = []
    for b in blocks:
        q = _parse_block(b.strip())
        if q:
            result.append(q)
    return result


def parse_text(text: str) -> list:
    """Matn parseri: yangi (utils.quiz_text) va eski (_parse_block) — yaxshisi tanlanadi."""
    cands = []
    try:
        from utils.quiz_text import parse_quiz_text
        uq, _rep = parse_quiz_text(text)
        if uq:
            cands.append(("unified", uq))
    except Exception as e:
        log.warning(f"parse_text: unified ishlamadi: {e}")
    lq = [q for q in _parse_text_legacy(text) if _q_valid(q)]     # variantsiz/1 variantli axlat olinmaydi
    if lq:
        cands.append(("legacy", lq))
    cands = [(n, _sanitize_questions(q)) for n, q in cands]
    return _pick_best(cands)[1] if cands else []


def _clean_dup_label(text: str) -> str:
    """
    Variant boshidagi takroriy label ni tozalaydi.
    "A) a)Matn"  → "Matn"
    "B) b) Matn" → "Matn"
    "a)Matn"     → "Matn"
    Faqat MOS keluvchi takror (A)a)) yoki yakka kichik (a)) tozalanadi.
    """
    if not text:
        return text
    t = text.strip()
    # 1. Katta + kichik MOS label: "A) a)" yoki "A)a)" yoki "A. a."
    m = re.match(r'^([A-Za-z])\s*[).]\s*([a-z])\s*[).]\s*', t)
    if m and m.group(1).lower() == m.group(2).lower():
        return t[m.end():].strip()
    # 2. Yakka kichik label boshida: "a)Matn" (lekin katta emas)
    m2 = re.match(r'^([a-z])\s*[).]\s*(?=\S)', t)
    if m2:
        return t[m2.end():].strip()
    return t


def _is_correct_marker(line: str) -> tuple:
    """
    To'g'ri javob belgisini aniqlaydi — 3 ta holat:

    1. BOSHIDA marker:   *A) variant   +B) variant   ===C) variant
    2. LABEL+MARKER:     A)* variant   A)+ variant   A)# variant
    3. OXIRIDA marker:   A) variant*   A) variant +   A) variant#
    """
    ls = line.strip()
    if not ls:
        return False, ls

    _M = r'[*+#•►→✓✔√■●▶◆★☑\-=@~^]'

    # 1. BOSHIDA: ===... yoki marker+harf
    if ls.startswith("==="):
        return True, ls[3:].strip()

    # ==N (2+ teng belgi): ==To'g'ri, ==== ...
    m_eq = re.match(r'^={2,}\s*(.+)$', ls)
    if m_eq:
        return True, m_eq.group(1).strip()

    # --N (2+ tire): --To'g'ri, --- ...
    m_dash = re.match(r'^-{2,}\s*(.+)$', ls)
    if m_dash:
        return True, m_dash.group(1).strip()

    # =* =+ =# =- =• kombinatsiya (= + boshqa marker)
    m_comb = re.match(rf'^=[{re.escape("*+#•►→✓✔√■●▶◆★☑-@~^")}]\s*(.+)$', ls)
    if m_comb:
        return True, m_comb.group(1).strip()

    # marker + harf/raqam (bitta marker, keyin harf)
    if re.match(rf'^{_M}\s*[A-Za-zA-Яа-яёЁ0-9]', ls):
        return True, ls[1:].strip()

    # harfsiz: faqat marker + matn (masalan: * To'g'ri, + Javob)
    if re.match(rf'^{_M}\s+\S', ls):
        return True, ls[1:].strip()

    # 2. LABEL+MARKER O'RTADA: A)* variant, A)+ variant, A)# variant
    m = re.match(
        r'^([A-Ha-hА-Яа-яёЁ1-9])\s*[).]\s*'
        r'([*+#•►→✓✔√■●▶◆★☑\-=])\s*'
        r'(.+)$', ls
    )
    if m:
        label, marker, text = m.group(1), m.group(2), m.group(3).strip()
        if marker in ('-', '=') and not re.match(r'^[A-Za-zA-Яа-яёЁ0-9(«"\']', text):
            return False, ls
        return True, f"{label}) {text}"

    # 3. OXIRIDA: A) variant* yoki A) variant +
    m2 = re.match(
        r'^([A-Ha-hА-Яа-яёЁ1-9])\s*[).]\s*'
        r'(.+?)\s*'
        r'([*+#•►→✓✔√■●▶◆★☑=])\s*$', ls
    )
    if m2:
        label, text, marker = m2.group(1), m2.group(2).strip(), m2.group(3)
        if len(text) < 1:
            return False, ls
        return True, f"{label}) {text}"

    return False, ls


def _parse_block(block: str) -> dict | None:
    lines = [l.rstrip() for l in block.split("\n") if l.strip()]
    if not lines:
        return None

    forced = None
    if lines[0].upper().startswith("TYPE:"):
        forced = lines[0].split(":", 1)[1].strip().lower()
        lines = lines[1:]
    if not lines:
        return None

    q_text = re.sub(r"^\d+[\.)] *", "", lines[0]).strip()
    if not q_text:
        return None

    opts = []; corr = None; expl = ""; javob = None; acc = []; photo_id = None

    pm = re.match(r"^\[rasm:\s*([^\]]+)\]\s*", q_text)
    if pm:
        photo_id = pm.group(1).strip()
        q_text = q_text[pm.end():].strip()

    for line in lines[1:]:
        ls = line.strip()
        if not ls:
            continue
        if ls.startswith("[rasm:") and ls.endswith("]"):
            photo_id = ls[6:-1].strip()
            continue
        if ls.lower().startswith("izoh:"):
            expl = ls.split(":", 1)[1].strip()
            continue
        if re.match(r"^(qabul|accepted)\s*:", ls, re.IGNORECASE):
            acc = [a.strip() for a in re.split(r"[,;]", ls.split(":", 1)[1]) if a.strip()]
            continue
        if ls.lower().startswith("javob:"):
            javob = ls.split(":", 1)[1].strip()
            continue
        is_correct, cleaned = _is_correct_marker(ls)
        if is_correct:
            cleaned = _clean_dup_label(cleaned)
            opts.append(cleaned)
            corr = cleaned
            continue
        if re.match(r"^[A-Za-zA-Яа-яёЁ0-9]\s*[\).]\s*", ls):
            opts.append(_clean_dup_label(ls))
            continue

    if forced:
        qtype = forced
    elif javob is not None:
        jl = javob.lower().strip()
        if jl in ("ha", "yoq", "yo'q", "true", "false", "yes", "no"):
            qtype = "true_false"
        else:
            qtype = "fill_blank"
    elif opts:
        qtype = "multiple_choice"
    else:
        qtype = "text_input"

    if qtype == "true_false":
        corr = "Ha" if (javob or "").lower().strip() in ("ha", "true", "yes") else "Yo'q"
    elif qtype in ("text_input", "fill_blank"):
        corr = javob or corr or ""
    # multiple_choice uchun: agar hech qaysi variantda marker topilmagan
    # bo'lsa, corr ni BO'SH qoldiramiz (pastda has_marked=False bo'ladi) —
    # birinchi variantni "to'g'ri" deb OLINMAYDI.

    # Variantlardan markerlarni tozalaymiz
    # _is_correct_marker allaqachon toza matn qaytaradi
    # Lekin opts da hali marker qolgan bo'lishi mumkin
    def _strip_marker(text: str) -> str:
        ok, clean = _is_correct_marker(text)
        if ok:
            return clean
        # Oddiy variant — label ni saqlaymiz
        return re.sub(r"^===\s*", "", text).strip()

    clean_opts = [_strip_marker(o) for o in opts]
    if corr:
        corr = _strip_marker(corr)

    # multiple_choice/multi_select uchun: variant orasida * + # va h.k.
    # belgisi borligini tekshiramiz. true_false/fill_blank/text_input
    # uchun esa "Javob:" yorlig'i orqali javob berilgan-bermaganini
    # tekshiramiz — bu turlar uchun * # kabi belgi tabiatan ishlatilmaydi.
    if qtype in ("multiple_choice", "multi_select"):
        has_marked = any(_is_correct_marker(l)[0] for l in lines[1:] if l.strip())
    else:
        has_marked = bool(corr)

    result = {
        "type":             qtype,
        "question":         q_text,
        "options":          clean_opts if qtype in ("multiple_choice", "multi_select") else [],
        "correct":          corr or "",
        "explanation":      expl,
        "accepted_answers": acc,
        "points":           1,
        "_marked":          has_marked,
    }
    if photo_id:
        result["photo"] = photo_id
    return result


# ═══════════════════════════════════════════════════════════
# FORMAT C2: ? savol, markersiz variantlar (PDF)
# ═══════════════════════════════════════════════════════════

def _parse_question_no_marker(lines: list) -> list:
    """? savol, keyingi qatorlar variant (= markersiz)"""
    LBL = ["A","B","C","D","E","F","G","H"]
    questions = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line.startswith("?"):
            i += 1
            continue
        q_text = line[1:].strip()
        i += 1
        if not q_text:
            continue
        variants = []
        while i < len(lines):
            vl = lines[i].strip()
            if vl.startswith("?"):
                break
            if any(vl.startswith(v) for v in _VAR_STARTS):
                break
            if not vl:
                i += 1
                continue
            variants.append(vl)
            i += 1
        if len(variants) < 2:
            continue
        opts = []
        for j, v in enumerate(variants):
            lbl = LBL[j] if j < len(LBL) else str(j+1)
            opts.append(v if _has_label(lbl, v) else f"{lbl}) {v}")
        questions.append({
            "type": "multiple_choice", "question": q_text,
            "options": opts, "correct": "",  # Belgi yo'q — A variant TO'G'RI DEB OLINMAYDI
            "explanation": "", "accepted_answers": [], "points": 1,
            "_marked": False,
        })
    return questions


# ═══════════════════════════════════════════════════════════
# FORMAT X: XLSX parser
# ═══════════════════════════════════════════════════════════

def _parse_xlsx(path: str) -> list:
    """XLSX/XLS fayldan savollar"""
    try:
        import pandas as pd
    except ImportError:
        log.error("pandas o'rnatilmagan")
        return []
    try:
        xl = pd.ExcelFile(path)
    except Exception as e:
        log.error(f"XLSX ochilmadi: {e}")
        return []
    all_q = []
    for sheet in xl.sheet_names:
        try:
            df = pd.read_excel(xl, sheet_name=sheet, header=None)
            all_q.extend(_parse_xlsx_sheet(df))
        except Exception as e:
            log.warning(f"Sheet '{sheet}': {e}")
    return all_q


def _parse_xlsx_sheet(df) -> list:
    """Bitta XLSX sheet dan savollar"""
    import pandas as pd
    LBL = ["A","B","C","D","E","F","G","H"]
    Q_KW   = ["savol","вопрос","question","topshiriq"]
    C_KW   = ["to'g'ri","tog'ri","to`g`ri","правильн","correct","answer","togri"]
    BAD_KW = ["noto'g'ri","xato","incorrect","wrong","notogri"]

    header_row = None
    for ri in range(min(5, len(df))):
        row_vals = [str(v).strip().lower() for v in df.iloc[ri]
                    if str(v).strip() and str(v) != "nan"]
        if any(any(k in v for k in Q_KW) for v in row_vals):
            header_row = ri
            break

    header = [str(v).strip().lower() if str(v) != "nan" else ""
              for v in df.iloc[header_row]] if header_row is not None else []

    q_col = -1; corr_col = -1; opt_cols = []
    if header:
        for i, h in enumerate(header):
            if any(k in h for k in Q_KW): q_col = i
            elif any(k in h for k in C_KW) and not any(k in h for k in BAD_KW):
                corr_col = i
            elif any(k in h for k in BAD_KW) or h in ('a','b','c','d','e','f'):
                opt_cols.append(i)
            elif h in ("javob", "javoblar", "kalit") and corr_col == -1:
                corr_col = i            # yagona "Javob" ustuni — to'g'ri javob (harf/raqam/matn)
    if q_col == -1: q_col = 0
    if corr_col == -1 and not opt_cols:
        # Sarlavhasiz jadval: variantlar orasida aniq belgi (+ * ✓ =) bo'lsa — belgi rejimi
        # (aks holda 2-ustun "to'g'ri javob" deb olinardi va belgilangan variant e'tiborsiz qolardi)
        _mk_start = ("+", "*", "✓", "✔", "√", "☑", "=")
        _scan = 0
        for _ri in range(min(10, len(df))):
            for _ci in range(q_col + 1, df.shape[1]):
                _v = str(df.iat[_ri, _ci]).strip()
                if _v and _v != "nan" and _v.startswith(_mk_start) and _is_correct_marker(_v)[0]:
                    _scan += 1
        if _scan >= 2:
            opt_cols = list(range(q_col + 1, min(df.shape[1], q_col + 8)))
        else:
            # Sarlavhasiz va belgisiz jadval: to'g'ri javob NOMA'LUM — birinchi/2-ustun
            # "to'g'ri" deb TAXMIN QILINMAYDI, savollar belgilanmagan qoladi.
            opt_cols = list(range(q_col + 1, min(df.shape[1], q_col + 8)))

    data_start = (header_row + 1) if header_row is not None else 0
    questions  = []
    for ri in range(data_start, len(df)):
        row  = df.iloc[ri]
        vals = [str(v).strip() if (str(v) != "nan" and v == v) else "" for v in row]
        q_text = re.sub(r"^\d+[\.\)\t]\s*", "", vals[q_col] if q_col < len(vals) else "").strip()
        if not q_text or len(q_text) < 3: continue
        marked = False; correct = ""; variants = []
        key_cidx = -1
        if corr_col >= 0:
            correct = vals[corr_col] if corr_col < len(vals) else ""
            if not correct: continue
            # Harf/raqam kalit ("B", "3") — alohida variant EMAS, variantlar ichidan tanlanadi
            km = re.fullmatch(r"\s*([A-Ja-j]|\d{1,2})\s*[\).]?\s*", correct)
            pool_all = [vals[i] if i < len(vals) else "" for i in opt_cols if i != corr_col]
            if km and len([v for v in pool_all if v]) >= 2:
                t = km.group(1)
                ki = (ord(t.upper()) - 65) if t.isalpha() else int(t) - 1
                if 0 <= ki < len(pool_all) and pool_all[ki]:
                    key_cidx = sum(1 for v in pool_all[:ki] if v)
                    variants = [v for v in pool_all if v]
                    marked = True
                else:
                    continue            # kalit variantga to'g'ri kelmadi — savol belgilanmagan qoladi
            else:
                is_c, clean = _is_correct_marker(correct)
                if is_c: correct = clean
                wrong = [vals[i] for i in opt_cols if i < len(vals) and vals[i] and i != corr_col]
                norm = lambda t: re.sub(r"\s+", " ", t).strip().lower()
                hit = [j for j, w in enumerate(wrong) if norm(w) == norm(correct)]
                if hit and len(wrong) >= 2:       # to'g'ri javob matni variantlar ichida bor — takrorlanmaydi
                    variants = wrong
                    key_cidx = hit[0]
                else:
                    variants = [correct] + wrong
                marked = True
        else:
            opt_pool = [vals[i] for i in opt_cols if i < len(vals) and vals[i]]
            if not opt_pool:
                opt_pool = [vals[i] for i in range(q_col+1, min(len(vals), q_col+6)) if vals[i]]
            cidx = -1; clean_pool = []
            for vi, v in enumerate(opt_pool):
                ic, cl = _is_correct_marker(v)
                if ic and cidx == -1: cidx = vi; clean_pool.append(cl)
                else: clean_pool.append(v)
            opt_pool = clean_pool
            if cidx >= 0:
                variants = opt_pool          # asl tartib saqlanadi (to'g'ri javob A ga ko'chirilmaydi)
                key_cidx = cidx
                correct = opt_pool[cidx]
                marked = True
            else:
                if not opt_pool: continue
                correct = ""; variants = opt_pool  # Belgi yo'q — birinchi variant TO'G'RI DEB OLINMAYDI
        if len(variants) < 2: continue
        opts = []
        for i, v in enumerate(variants):
            lbl = LBL[i] if i < len(LBL) else str(i+1)
            opts.append(v if _has_label(lbl, v) else f"{lbl}) {v}")
        questions.append({
            "type": "multiple_choice", "question": q_text,
            "options": opts,
            "correct": (opts[key_cidx] if key_cidx >= 0 else opts[0]) if marked else "",
            "explanation": "", "accepted_answers": [], "points": 1,
            "_marked": marked,
        })
    return questions


# ═══════════════════════════════════════════════════════════
# FORMAT H: Rasmli DOCX parser
# ═══════════════════════════════════════════════════════════

def _parse_docx_with_images(doc) -> list:
    """# savol + inline rasm + - variantlar"""
    import os
    from docx.oxml.ns import qn as _qn
    LBL = ["A","B","C","D","E","F","G","H"]
    questions = []
    img_map = {}
    for i, p in enumerate(doc.paragraphs):
        blips = p._element.findall('.//' + _qn('a:blip'))
        if blips:
            for blip in blips:
                rId = blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
                if rId:
                    try:
                        part  = doc.part.related_parts[rId]
                        pname = str(part.partname)
                        if 'NULL' in pname.upper(): continue
                        img_map[i] = (part.blob, os.path.splitext(pname)[1].lower() or '.png')
                    except Exception:
                        pass
    if not img_map:
        return []
    paras = doc.paragraphs
    n = len(paras)
    i = 0
    while i < n:
        p    = paras[i]
        text = p.text.strip()
        if not (text.startswith('#') or (text and '#' in text[:5] and text[0] in ('#','\xa0'))):
            i += 1; continue
        q_text = text.lstrip('#\xa0').strip()
        i += 1
        img_bytes = img_ext = None
        if i < n and i in img_map:
            img_bytes, img_ext = img_map[i]; i += 1
        variants = []; correct_idx = -1
        while i < n:
            vp = paras[i]; vt = vp.text.strip()
            if vt.startswith('#') or (vt and '#' in vt[:5] and vt[0] in ('#','\xa0')): break
            if i in img_map and not vt: break
            if not vt: i += 1; continue
            if vt.startswith(('-','*','+','•')):
                is_c, clean = _is_correct_marker(vt)
                if vt.startswith('-') and not is_c: clean = vt[1:].strip()
                if is_c and correct_idx == -1: correct_idx = len(variants)
                variants.append(clean or vt[1:].strip())
            i += 1
        if not q_text or len(variants) < 2: continue
        opts = []
        for j, v in enumerate(variants):
            lbl = LBL[j] if j < len(LBL) else str(j+1)
            opts.append(v if _has_label(lbl, v) else f"{lbl}) {v}")
        has_mark = correct_idx >= 0
        q = {
            "type": "multiple_choice", "question": q_text,
            "options": opts, "correct": opts[correct_idx] if has_mark else "",
            "explanation": "", "accepted_answers": [], "points": 1,
            "_marked": has_mark, "_has_image": img_bytes is not None,
        }
        if img_bytes:
            q["_img_bytes"] = img_bytes; q["_img_ext"] = img_ext
        questions.append(q)
    return questions


def _parse_docx_numbered_with_images(doc) -> list:
    """
    FORMAT H2: "1. Savol matni?" / "12) Savol matni" uslubidagi
    raqamli savollar, variantlar A)-H) va to'g'ri javob "*" prefiksi
    bilan belgilangan (masalan "*D) javob"), rasmlar esa savol
    matnidan OLDINGI paragraf(lar)da joylashgan.

    MUHIM: manba faylda rasm avval, undan keyin savol matni keladi —
    ya'ni rasm o'zidan KEYIN kelgan savolga tegishli, undan OLDINGI
    savolga emas. Shu sababli rasmlarni "keyingi topilgan savolga"
    bog'laymiz.
    """
    import os
    from docx.oxml.ns import qn as _qn

    LBL = ["A", "B", "C", "D", "E", "F", "G", "H"]
    Q_RE = re.compile(r'^\d+\s*[.)]\s*\S')
    OPT_RE = re.compile(r'^\*?\s*([A-Ha-h])\s*[).]\s*(.+)$')

    paras = doc.paragraphs
    n = len(paras)

    # Har bir paragrafdagi rasmlarni yig'ib olamiz (bir nechta rasm
    # ketma-ket alohida paragraflarda kelishi ham mumkin).
    img_map = {}
    for i, p in enumerate(paras):
        blips = p._element.findall('.//' + _qn('a:blip'))
        for blip in blips:
            rId = blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
            if not rId:
                continue
            try:
                part = doc.part.related_parts[rId]
                pname = str(part.partname)
                if 'NULL' in pname.upper():
                    continue
                img_map.setdefault(i, []).append(
                    (part.blob, os.path.splitext(pname)[1].lower() or '.png')
                )
            except Exception:
                pass

    if not img_map:
        return []

    questions = []
    pending_images = []  # rasm(lar) hali savolga bog'lanmagan
    i = 0
    while i < n:
        if i in img_map:
            pending_images.extend(img_map[i])
            i += 1
            continue

        text = paras[i].text.strip()
        if not Q_RE.match(text):
            i += 1
            continue

        # Savol topildi — hozirgacha to'plangan rasm(lar) shu savolga tegishli
        q_images = pending_images
        pending_images = []

        q_text = re.sub(r'^\d+\s*[.)]\s*', '', text).strip()
        i += 1

        variants = []
        correct_idx = -1
        while i < n:
            if i in img_map:
                # Rasm savol matni va variantlar ORASIDA bo'lsa — shu savolga tegishli.
                # Variantlardan keyin bo'lsa va undan keyin yangi savol kelsa — keyingi savolga.
                nxt = next((paras[k].text.strip() for k in range(i + 1, n) if paras[k].text.strip()), "")
                if not variants or (nxt and OPT_RE.match(nxt) and not Q_RE.match(nxt)):
                    q_images.extend(img_map[i])
                    i += 1
                    continue
                break
            vt = paras[i].text.strip()
            if not vt:
                i += 1
                continue
            if Q_RE.match(vt):
                break
            m = OPT_RE.match(vt)
            if not m:
                i += 1
                continue
            is_correct = vt.strip().startswith('*')
            label, opt_text = m.group(1), m.group(2).strip()
            if is_correct and correct_idx == -1:
                correct_idx = len(variants)
            variants.append(opt_text)
            i += 1

        if not q_text or len(variants) < 2:
            continue

        opts = [f"{LBL[k] if k < len(LBL) else k+1}) {v}" for k, v in enumerate(variants)]
        has_mark = correct_idx >= 0
        q = {
            "type": "multiple_choice", "question": q_text,
            "options": opts, "correct": opts[correct_idx] if has_mark else "",
            "explanation": "", "accepted_answers": [], "points": 1,
            "_marked": has_mark, "_has_image": len(q_images) > 0,
        }
        if q_images:
            img_bytes, img_ext = q_images[0]
            q["_img_bytes"] = img_bytes
            q["_img_ext"] = img_ext
            if len(q_images) > 1:
                q["_extra_images"] = q_images[1:]
        questions.append(q)

    return questions


def _parse_docx_via_zip(path: str) -> list:
    """NULL relationship xatosi bo'lganda ZIP orqali o'qiydi"""
    try:
        import zipfile
        from lxml import etree
    except ImportError:
        return []
    LBL = ["A","B","C","D","E","F","G","H"]
    questions = []
    try:
        with zipfile.ZipFile(path) as z:
            img_cache = {}
            try:
                rels_xml  = z.read('word/_rels/document.xml.rels')
                rels_root = etree.fromstring(rels_xml)
                for rel in rels_root:
                    rId    = rel.get('Id','')
                    target = rel.get('Target','')
                    rtype  = rel.get('Type','')
                    if 'image' in rtype and 'NULL' not in target.upper() and target:
                        fname = target.split('/')[-1]
                        try:
                            img_bytes = z.read(f'word/media/{fname}')
                            ext = os.path.splitext(fname)[1].lower() or '.png'
                            img_cache[rId] = (img_bytes, ext)
                        except Exception:
                            pass
            except Exception:
                pass
            doc_xml = z.read('word/document.xml')
            root    = etree.fromstring(doc_xml)
            W       = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
            R_NS    = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
            A_NS    = 'http://schemas.openxmlformats.org/drawingml/2006/main'
            paras   = root.findall(f'.//{{{W}}}p')
            n = len(paras); i = 0
            while i < n:
                p     = paras[i]
                texts = ''.join(t.text or '' for t in p.findall(f'.//{{{W}}}t'))
                text  = texts.strip()
                if not (text.startswith('#') or (text and '#' in text[:5])):
                    i += 1; continue
                q_text = text.lstrip('#\xa0').strip(); i += 1
                img_bytes = img_ext = None
                if i < n:
                    np = paras[i]
                    all_blips = np.findall('.//{*}blip')
                    if all_blips:
                        for blip in all_blips:
                            rId = blip.get(f'{{{R_NS}}}embed','')
                            if rId and rId in img_cache:
                                img_bytes, img_ext = img_cache[rId]; break
                        i += 1
                variants = []; correct_idx = -1
                while i < n:
                    vp   = paras[i]
                    vtxt = ''.join(t.text or '' for t in vp.findall(f'.//{{{W}}}t')).strip()
                    if vtxt.startswith('#') or (vtxt and '#' in vtxt[:5]): break
                    if not vtxt: i += 1; continue
                    if vtxt.startswith(('-','*','+','•')):
                        is_c, clean = _is_correct_marker(vtxt)
                        if vtxt.startswith('-') and not is_c: clean = vtxt[1:].strip()
                        if is_c and correct_idx == -1: correct_idx = len(variants)
                        variants.append(clean or vtxt[1:].strip())
                    i += 1
                if not q_text or len(variants) < 2: continue
                opts = []
                for j, v in enumerate(variants):
                    lbl = LBL[j] if j < len(LBL) else str(j+1)
                    opts.append(v if _has_label(lbl, v) else f"{lbl}) {v}")
                has_mark = correct_idx >= 0
                q = {
                    "type": "multiple_choice", "question": q_text,
                    "options": opts, "correct": opts[correct_idx] if has_mark else "",
                    "explanation": "", "accepted_answers": [], "points": 1,
                    "_marked": has_mark, "_has_image": img_bytes is not None,
                }
                if img_bytes:
                    q["_img_bytes"] = img_bytes; q["_img_ext"] = img_ext
                questions.append(q)
    except Exception as e:
        log.error(f"_parse_docx_via_zip: {e}")
    return questions



# ═══════════════════════════════════════════════════════════
# FORMAT P-IMG: Rasmli PDF parser (PyMuPDF)
# ═══════════════════════════════════════════════════════════

def _parse_pdf_with_images(path: str) -> list:
    """
    Rasmli PDF dan savollar + rasmlarni ajratadi (PyMuPDF).

    Har sahifada matn QATORLARI va rasmlar Y-koordinata bo'yicha
    aralashtiriladi. # bilan boshlangan qator = yangi savol.
    Savoldan keyingi rasm o'sha savolga biriktiriladi.
    """
    try:
        import fitz
    except ImportError:
        log.warning("PyMuPDF yo'q")
        return []

    LBL = ["A","B","C","D","E","F","G","H"]
    questions = []
    try:
        doc = fitz.open(path)
    except Exception as e:
        log.error(f"PDF (fitz) ochilmadi: {e}")
        return []

    # Elementlar: (page, y, kind, data)
    # kind: "line" (matn qatori) yoki "image"
    elements = []
    for page_no, page in enumerate(doc):
        # Matnni qator-qator olamiz (dict bilan aniqroq)
        try:
            pd = page.get_text("dict")
            for blk in pd.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                for line in blk.get("lines", []):
                    spans = line.get("spans", [])
                    txt = "".join(sp.get("text","") for sp in spans).strip()
                    if txt:
                        y = line.get("bbox", [0,0,0,0])[1]
                        elements.append((page_no, y, "line", txt))
        except Exception:
            # Fallback: blocks
            for b in page.get_text("blocks"):
                if b[6] == 0 and b[4].strip():
                    for ln in b[4].strip().split("\n"):
                        if ln.strip():
                            elements.append((page_no, b[1], "line", ln.strip()))

        # Rasmlar
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            try:
                bbox = page.get_image_bbox(img_info)
                y = bbox.y0
            except Exception:
                y = 999999
            try:
                base = doc.extract_image(xref)
                elements.append((page_no, y, "image",
                                 (base["image"], "." + base.get("ext","png"))))
            except Exception:
                pass

    doc.close()
    elements.sort(key=lambda e: (e[0], e[1]))

    # Savol belgisi: # yoki ?  | Variant belgisi: - * + • yoki =
    Q_MARK = ("#", "?")
    V_MARK = ("-", "*", "+", "•", "=")

    # Savol-rasm-variant ketma-ketligi
    i = 0
    n = len(elements)
    while i < n:
        _, _, kind, data = elements[i]
        if kind == "line" and data.startswith(Q_MARK):
            q_text = data.lstrip("#?\xa0 ").strip()
            i += 1
            img_bytes = img_ext = None
            variants = []
            correct_idx = -1
            while i < n:
                _, _, k2, d2 = elements[i]
                if k2 == "line" and d2.startswith(Q_MARK):
                    break
                if k2 == "image" and img_bytes is None:
                    img_bytes, img_ext = d2
                    i += 1
                    continue
                if k2 == "line":
                    line = d2.strip()
                    if line.startswith(V_MARK):
                        is_c, clean = _is_correct_marker(line)
                        # - yoki = bilan boshlanса va marker emas — oddiy variant
                        if line[0] in ("-", "=") and not is_c:
                            clean = line[1:].strip()
                        if is_c and correct_idx == -1:
                            correct_idx = len(variants)
                        variants.append(clean or line[1:].strip())
                    elif variants:
                        # Variant davomi (uzun variant)
                        variants[-1] += " " + line
                    else:
                        # Savol davomi
                        q_text += " " + line
                i += 1

            if q_text and len(variants) >= 2:
                opts = []
                for j, v in enumerate(variants):
                    lbl = LBL[j] if j < len(LBL) else str(j+1)
                    opts.append(v if _has_label(lbl, v) else f"{lbl}) {v}")
                has_mark = correct_idx >= 0
                q = {
                    "type": "multiple_choice", "question": q_text,
                    "options": opts, "correct": opts[correct_idx] if has_mark else "",
                    "explanation": "", "accepted_answers": [], "points": 1,
                    "_marked": has_mark, "_has_image": img_bytes is not None,
                }
                if img_bytes:
                    q["_img_bytes"] = img_bytes
                    q["_img_ext"] = img_ext
                questions.append(q)
        else:
            i += 1

    return questions

# NOTE: _pdf_via_docx() (LibreOffice orqali PDF→DOCX) olib tashlandi —
# hech qayerda chaqirilmasdi (dead code) va PyMuPDF asosidagi
# _attach_pdf_images() PDF rasmlarini allaqachon sof Python bilan
# to'g'ridan-to'g'ri PDF'dan ajratib, savollarga biriktiradi.

# ═══════════════════════════════════════════════════════════
# UNIVERSAL RASM BIRIKTIRISH (barcha PDF formatlar uchun)
# ═══════════════════════════════════════════════════════════

# Oxirgi PDF rasm hisoboti — parse_file dan keyin darhol o'qiladi (sinxron, aralashmaydi)
LAST_PDF_IMAGE_REPORT: dict = {}


def _assign_images(images: list, q_positions: list, questions: list):
    """Rasmlarni savollarga biriktiradi. images: [(gy, bytes, ext, page)], q_positions: [(gy, qi)].
    → (per_image) ro'yxat: {"idx", "page", "q" (1-based | None), "action", "reason"}"""
    records = []
    for k, (img_y, img_bytes, img_ext, page) in enumerate(images, start=1):
        rec = {"idx": k, "page": page, "q": None, "action": "qo'shilmadi", "reason": ""}
        if not q_positions:
            rec["reason"] = "savol matni PDF da topilmadi"
            records.append(rec)
            continue
        best_qi, best = None, float("inf")
        for q_y, qi in q_positions:               # rasmdan yuqoridagi eng yaqin savol
            if q_y <= img_y and img_y - q_y < best:
                best, best_qi = img_y - q_y, qi
        if best_qi is None:                        # yuqorida yo'q — eng yaqin pastdagisi
            for q_y, qi in q_positions:
                if abs(q_y - img_y) < best:
                    best, best_qi = abs(q_y - img_y), qi
        if best_qi is None:
            rec["reason"] = "mos savol topilmadi"
        elif questions[best_qi].get("_img_bytes"):
            rec["reason"] = "bu savolda rasm allaqachon bor"
            rec["q"] = best_qi + 1
        else:
            questions[best_qi]["_img_bytes"] = img_bytes
            questions[best_qi]["_img_ext"] = img_ext
            questions[best_qi]["_has_image"] = True
            rec.update(q=best_qi + 1, action="qo'shildi", reason="")
        records.append(rec)
    return records


def _publish_pdf_report(found: int, records: list, fitz_ok: bool, note: str = "") -> None:
    global LAST_PDF_IMAGE_REPORT
    LAST_PDF_IMAGE_REPORT = {
        "source": "pdf", "found": found, "fitz": fitz_ok, "note": note,
        "attached": sum(1 for r in records if r["action"] == "qo'shildi"),
        "records": records,
    }


def pdf_image_counts(path: str = None) -> tuple:
    """(topilgan_rasm, savolga_biriktirilgan, sabablar_Counter). path berilsa shu fayl uchun, aks holda oxirgisi."""
    from collections import Counter
    r = PDF_REPORTS.get(path) if path else LAST_PDF_IMAGE_REPORT
    r = r or {}
    if not r or r.get("source") != "pdf":
        return 0, 0, Counter()
    reasons = Counter(rec["reason"] for rec in r.get("records", []) if rec["action"] != "qo'shildi")
    if r.get("note"):
        reasons[r["note"]] += max(0, r["found"] - r["attached"]) or 1
    return r["found"], r["attached"], reasons


def pdf_report_text(file_name: str, total: int, path: str = None) -> str:
    """Foydalanuvchiga: faylda topilgan testlar soni va rasmlardan foydalanish holati."""
    found, attached, reasons = pdf_image_counts(path)
    lines = [f"📄 <b>«{file_name}»</b>",
             f"📝 Faylda topilgan testlar: <b>{total}</b> ta"]
    if found == 0:
        lines.append("🖼 Rasm topilmadi")
        return "\n".join(lines) + "\n"
    lines.append(f"🖼 Rasmlar topildi: <b>{found}</b> ta")
    lines.append(f"✅ Savolga biriktiriladi: <b>{attached}</b> ta")
    if found - attached > 0:
        lines.append(f"🚫 Biriktirilmaydi: <b>{found - attached}</b> ta")
        for reason, n in reasons.most_common(4):
            lines.append(f"   • {reason} ({n})")
    return "\n".join(lines) + "\n"


def pdf_image_summary() -> str:
    """Foydalanuvchi uchun HTML hisobot: topilgan rasmlar soni va har biri qo'shildimi-yo'qmi.
    PDF bo'lmasa — bo'sh qator."""
    r = LAST_PDF_IMAGE_REPORT
    if not r or r.get("source") != "pdf":
        return ""
    found, att = r["found"], r["attached"]
    if found == 0:
        return "\n📷 <b>PDF da rasm topilmadi.</b>\n"
    lines = [f"\n📷 <b>PDF da {found} ta rasm topildi</b>",
             f"✅ Savolga qo'shildi: <b>{att}</b> ta"]
    if r.get("note"):
        lines.append(f"⚠️ {r['note']}")
    recs = r.get("records", [])
    for rec in recs[:25]:
        if rec["action"] == "qo'shildi":
            lines.append(f"🖼 #{rec['idx']} (sahifa {rec['page']}) → <b>{rec['q']}-savolga qo'shildi</b>")
        else:
            qpart = f" (savol {rec['q']})" if rec.get("q") else ""
            lines.append(f"🚫 #{rec['idx']} (sahifa {rec['page']}) → qo'shilmadi{qpart}: {rec['reason']}")
    if len(recs) > 25:
        lines.append(f"… va yana {len(recs) - 25} ta rasm")
    return "\n".join(lines) + "\n"


def _attach_pdf_images(path: str, questions: list, full_text: str) -> list:
    """
    PDF dagi rasmlarni savollarga biriktiradi — FORMAT FARQI YO'Q.

    Mantiq:
      1. PDF dan barcha rasmlarni (bytes + Y-koordinata) ajratamiz
      2. Har savol matnining PDF dagi Y-pozitsiyasini topamiz
      3. Har rasmni — undan YUQORIDAGI eng yaqin savolga biriktiramiz
         (rasm odatda savol matnidan keyin keladi)

    Bu # , ? , ==== — barcha formatlarda bir xil ishlaydi.
    """
    try:
        import fitz
    except ImportError:
        # PyMuPDF yo'q — rasm biriktirib bo'lmaydi (lekin matn ishlaydi)
        try:
            import pdfplumber
            with pdfplumber.open(path) as _pdf:
                _found = sum(len(p.images) for p in _pdf.pages)
        except Exception:
            _found = 0
        _publish_pdf_report(_found, [], False,
                            note="PyMuPDF o'rnatilmagan — rasmlar savollarga biriktirilmadi" if _found else "")
        return questions

    try:
        doc = fitz.open(path)
    except Exception as e:
        log.warning(f"_attach_pdf_images fitz: {e}")
        return questions

    # ─── 1. Rasmlarni ajratamiz (global Y bilan) ───
    images = []  # (global_y, img_bytes, img_ext, page_no)
    page_y_offset = 0.0
    for pno, page in enumerate(doc, start=1):
        page_h = page.rect.height
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            try:
                bbox = page.get_image_bbox(img_info)
                gy = page_y_offset + bbox.y0
            except Exception:
                gy = page_y_offset
            try:
                base = doc.extract_image(xref)
                images.append((gy, base["image"], "." + base.get("ext", "png"), pno))
            except Exception:
                pass
        page_y_offset += page_h

    if not images:
        doc.close()
        _publish_pdf_report(0, [], True)
        return questions

    # ─── 2. Savol matnlarining global Y pozitsiyasi ───
    # Har savolning birinchi 15 belgisini PDF dan qidiramiz
    q_positions = []  # (global_y, q_index)
    page_y_offset = 0.0
    page_texts = []
    for page in doc:
        page_texts.append((page_y_offset, page))
        page_y_offset += page.rect.height

    def _find_q_y(q_text):
        """Savol matnining global Y koordinatasini topadi"""
        # Savol matnidan qidiruv uchun bo'lak (markerlarsiz, qisqa)
        probe = re.sub(r'^[#?=*+\-•\s]+', '', q_text).strip()[:20]
        if len(probe) < 4:
            return None
        for y_off, page in page_texts:
            try:
                rects = page.search_for(probe, quads=False)
                if rects:
                    return y_off + rects[0].y0
            except Exception:
                continue
        return None

    for qi, q in enumerate(questions):
        gy = _find_q_y(q.get("question", ""))
        if gy is not None:
            q_positions.append((gy, qi))

    doc.close()

    if not q_positions:
        _publish_pdf_report(len(images), [
            {"idx": k, "page": pg, "q": None, "action": "qo'shilmadi",
             "reason": "savol matni PDF da topilmadi"}
            for k, (_gy, _b, _e, pg) in enumerate(images, start=1)], True)
        return questions

    q_positions.sort()

    # ─── 3. Har rasmni eng yaqin (yuqoridagi) savolga biriktiramiz ───
    records = _assign_images(images, q_positions, questions)
    _publish_pdf_report(len(images), records, True)
    img_attached = sum(1 for q in questions if q.get("_img_bytes"))
    log.info(f"PDF rasm: topildi={len(images)}, biriktirildi={img_attached}")
    return questions
