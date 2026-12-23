import io
from datetime import datetime
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONTS = Path(__file__).resolve().parent / "static" / "fonts"
NAVY = colors.HexColor("#12324a")
TEAL = colors.HexColor("#0e7c7b")
TEAL_SOFT = colors.HexColor("#e2f1f0")
AMBER = colors.HexColor("#e3a21a")
INK = colors.HexColor("#1c2b36")
MUTED = colors.HexColor("#5e6e7a")
LINE = colors.HexColor("#dce3e9")
VERDICT = {"соответствует": "#2d7d5a", "частично соответствует": "#b8740c", "не соответствует": "#c0392b"}
ZONES = ("#f1c9c3", "#f1dcae", "#bfe0cf")

METHOD_NAMES = {"dictionary": "словарный", "semantic": "семантический", "hybrid": "гибридный"}
_registered = False


def _fonts():
    global _registered
    if not _registered:
        pdfmetrics.registerFont(TTFont("DejaVu", str(FONTS / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONTS / "DejaVuSans-Bold.ttf")))
        pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold")
        _registered = True


def _styles():
    base = dict(fontName="DejaVu", textColor=INK, alignment=TA_LEFT)
    return {
        "title": ParagraphStyle("title", fontName="DejaVu-Bold", fontSize=17, leading=21, textColor=NAVY, spaceAfter=4),
        "sub": ParagraphStyle("sub", fontSize=9.5, leading=13, textColor=MUTED, **{k: v for k, v in base.items() if k != "textColor"}),
        "h2": ParagraphStyle("h2", fontName="DejaVu-Bold", fontSize=12, leading=15, textColor=NAVY, spaceBefore=14, spaceAfter=6, keepWithNext=1),
        "body": ParagraphStyle("body", fontSize=9.5, leading=13, **base),
        "cell": ParagraphStyle("cell", fontSize=8.5, leading=11, **base),
        "cellb": ParagraphStyle("cellb", fontName="DejaVu-Bold", fontSize=8.5, leading=11, textColor=INK),
        "verdict": ParagraphStyle("verdict", fontSize=13, leading=17, **base),
    }


def _esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _scale(k: float, levels, width=170 * mm) -> Drawing:
    h = 16 * mm
    d = Drawing(width, h)
    y, bh = 6 * mm, 4 * mm
    bounds = [0, levels[0], levels[1], 100]
    for i in range(3):
        x0, x1 = width * bounds[i] / 100, width * bounds[i + 1] / 100
        d.add(Rect(x0, y, x1 - x0, bh, fillColor=colors.HexColor(ZONES[i]), strokeColor=None))
    for v in bounds:
        x = width * v / 100
        anchor = "start" if v == 0 else ("end" if v == 100 else "middle")
        d.add(String(x, 1.5 * mm, str(int(v)), fontName="DejaVu", fontSize=7, fillColor=MUTED, textAnchor=anchor))
    xk = width * max(0, min(100, k)) / 100
    d.add(Line(xk, y - 1.5 * mm, xk, y + bh + 2.5 * mm, strokeColor=AMBER, strokeWidth=2.2))
    d.add(String(xk, y + bh + 3.5 * mm, f"{k:.1f} %", fontName="DejaVu-Bold", fontSize=8, fillColor=NAVY, textAnchor="middle"))
    return d


def _bar(value: float, width=38 * mm) -> Drawing:
    d = Drawing(width, 3 * mm)
    d.add(Rect(0, 0.5 * mm, width, 2 * mm, fillColor=LINE, strokeColor=None))
    d.add(Rect(0, 0.5 * mm, width * max(0, min(100, value)) / 100, 2 * mm, fillColor=TEAL, strokeColor=None))
    return d


def build_report(analysis: dict, result: dict, settings: dict, author: str) -> bytes:
    _fonts()
    st = _styles()
    buf = io.BytesIO()
    generated = datetime.now().strftime("%d.%m.%Y %H:%M")

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, A4[1] - 9 * mm, A4[0], 9 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("DejaVu-Bold", 8.5)
        canvas.drawString(20 * mm, A4[1] - 6 * mm, "ИСОС-ИИ")
        canvas.setFont("DejaVu", 8)
        canvas.drawString(37 * mm, A4[1] - 6 * mm, "Отчет об оценке соответствия образовательной программы профилю «Искусственный интеллект»")
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 10 * mm, f"Сформирован {generated}, пользователь {author}")
        canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, f"Страница {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=18 * mm, title=f"Отчет ИСОС-ИИ: {analysis['title']}", author=author)
    story = []

    story.append(Paragraph(_esc(analysis["title"]), st["title"]))
    story.append(Paragraph(f"Эталон: {_esc(result['reference_title'])}<br/>"
                           f"Метод сопоставления: {METHOD_NAMES.get(result['method'], result['method'])}; "
                           f"дата загрузки ОПОП: {analysis['created_at']}", st["sub"]))
    story.append(Spacer(1, 8 * mm))

    color = VERDICT.get(result["conclusion"], "#1c2b36")
    story.append(Paragraph(f'Интегральный показатель <b>K = {result["k"]:.1f} %</b>. Программа '
                           f'<font color="{color}"><b>{result["conclusion"]}</b></font> профилю «Искусственный интеллект».',
                           st["verdict"]))
    story.append(Spacer(1, 3 * mm))
    story.append(_scale(result["k"], settings["levels"]))
    lv = settings["levels"]
    if result.get("declared_only"):
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph('<font color="#9c6a12"><b>ИИ заявлен в названии или описании программы, но не отражен в ее '
                               'профессиональных компетенциях</b> – ни одна ПК не относится к области ИИ.</font>',
                               st["body"]))
    if result.get("borderline"):
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph('<font color="#9c6a12"><b>Оценка близка к границе уровней</b> – заключение может измениться '
                               'при других весах или после уточнения данных; рекомендуется экспертная проверка.</font>',
                               st["body"]))
    story.append(Paragraph(f"Не соответствует при K &lt; {lv[0]:g} %, частично соответствует при {lv[0]:g} % ≤ K &lt; {lv[1]:g} %, "
                           f"соответствует при K ≥ {lv[1]:g} %.", st["sub"]))

    story.append(Paragraph("Показатели соответствия", st["h2"]))
    w = settings["weights"]
    rows = [[Paragraph("Показатель", st["cellb"]), Paragraph("Вес", st["cellb"]), Paragraph("Значение", st["cellb"]), ""]]
    label1 = "доля компетенций ИИ среди ПК" if result.get("basis", "ПК") == "ПК" else "доля компетенций ИИ среди всех компетенций (ПК отсутствуют)"
    label2 = ("доля отраженных направлений эталона" if result.get("k2_mode") == "areas"
              else "средневзвешенное покрытие блоков эталона")
    for key, name, weight in (("k1", "K1 – " + label1, w[0]), ("k2", "K2 – " + label2, w[1])):
        rows.append([Paragraph(name, st["cell"]), Paragraph(f"{weight:g}", st["cell"]),
                     Paragraph(f"<b>{result[key]:.1f} %</b>", st["cell"]), _bar(result[key])])
    rows.append([Paragraph("<b>K – интегральный показатель</b> = w1·K1 + w2·K2", st["cell"]), "",
                 Paragraph(f"<b>{result['k']:.1f} %</b>", st["cell"]), _bar(result["k"])])
    t = Table(rows, colWidths=[94 * mm, 12 * mm, 22 * mm, 42 * mm])
    t.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, 0), 1, NAVY), ("LINEBELOW", (0, 1), (-1, -2), 0.4, LINE),
        ("BACKGROUND", (0, -1), (-1, -1), TEAL_SOFT), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t)

    by_areas = result.get("k2_mode") == "areas"
    if result.get("k2_blocks"):
        story.append(Paragraph("Покрытие эталона по " + ("направлениям" if by_areas else "блокам"), st["h2"]))
        head = ("Направление эталона", "Комп.", "Отражено", "") if by_areas else ("Блок эталона", "Вес", "Отражено", "")
        rows = [[Paragraph(h, st["cellb"]) for h in head]]
        for b in result["k2_blocks"]:
            second = str(b["total"]) if by_areas else f"{b['weight']:g}".replace(".", ",")
            third = (", ".join(b.get("codes", [])) or "нет") if by_areas else f"{b['covered']} из {b['total']}"
            rows.append([Paragraph(_esc(b["block"]), st["cell"]), Paragraph(second, st["cell"]),
                         Paragraph(_esc(third), st["cell"]), _bar(b["value"])])
        tb = Table(rows, colWidths=[94 * mm, 12 * mm, 22 * mm, 42 * mm])
        tb.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1, NAVY), ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        story.append(tb)
        story.append(Paragraph("K2 – доля направлений эталона, по которым в ОПОП есть хотя бы одна компетенция."
                               if by_areas else "K2 = Σ Wb·Pb / Σ Wb, где Pb – доля отраженных обязательных компетенций "
                               "блока, Wb – вес блока, заданный в эталоне.", st["sub"]))

    if result.get("professions"):
        story.append(Paragraph("Ближайшая профессия эталона", st["h2"]))
        rows = [[Paragraph(h, st["cellb"]) for h in ("Профессия", "Требований", "Покрытие", "")]]
        for p in result["professions"]:
            rows.append([Paragraph(_esc(p["profession"]), st["cell"]), Paragraph(str(p["total"]), st["cell"]),
                         Paragraph(f"{p['value']:.0f} %", st["cell"]), _bar(p["value"])])
        tp = Table(rows, colWidths=[94 * mm, 12 * mm, 22 * mm, 42 * mm])
        tp.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1, NAVY), ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                                ("BACKGROUND", (0, 1), (-1, 1), TEAL_SOFT), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        story.append(tp)
        story.append(Paragraph("Покрытие – доля требований профессии, отраженных в ОПОП, с весом по уровню владения. "
                               "Справочная информация, на заключение не влияет.", st["sub"]))

    if result.get("sensitivity"):
        story.append(Paragraph("Устойчивость заключения к весам показателей", st["h2"]))
        rows = [[Paragraph(h, st["cellb"]) for h in ("Веса K1 / K2", "K, %", "Заключение")]]
        cur = []
        for n, s in enumerate(result["sensitivity"], start=1):
            label = " / ".join(f"{x:g}" for x in s["weights"]) + (" (текущие)" if s["current"] else "")
            rows.append([Paragraph(label, st["cell"]), Paragraph(f"{s['k']:.1f}", st["cell"]),
                         Paragraph(s["conclusion"], st["cell"])])
            if s["current"]:
                cur.append(n)
        ts = Table(rows, colWidths=[70 * mm, 25 * mm, 75 * mm])
        ts.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1, NAVY), ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
                               + [("BACKGROUND", (0, n), (-1, n), TEAL_SOFT) for n in cur]))
        story.append(ts)

    def bullet_list(title, items, empty):
        part = [Paragraph(f"{title} ({len(items)})", st["h2"])]
        if items:
            cells = [Paragraph("•&nbsp;&nbsp;" + _esc(i), st["cell"]) for i in items]
            half = (len(cells) + 1) // 2
            rows = [[cells[r], cells[r + half] if r + half < len(cells) else ""] for r in range(half)]
            tl = Table(rows, colWidths=[85 * mm, 85 * mm])
            tl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                    ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
            part.append(tl)
        else:
            part.append(Paragraph(empty, st["body"]))
        return part

    story += bullet_list("Компетенции эталона, не отраженные в ОПОП", result["uncovered_reference"],
                         "Все обязательные компетенции эталона отражены в программе.")
    if result["ai_disciplines"] or result["non_ai_profile_disciplines"]:
        story += bullet_list("Справочно: дисциплины, формирующие компетенции ИИ", result["ai_disciplines"], "Нет.")
        story += bullet_list("Справочно: профильные дисциплины без компетенций ИИ",
                             result["non_ai_profile_disciplines"], "Нет.")

    comps = result["competencies"]
    n_ai = sum(c["is_ai"] for c in comps)
    story.append(Paragraph(f"Компетенции ОПОП: всего {len(comps)}, отнесено к ИИ {n_ai}", st["h2"]))
    head = [Paragraph(h, st["cellb"]) for h in ("Код", "Формулировка", "Выбранная компетенция эталона", "Близость", "ИИ")]
    data = [head]
    ai_rows = []
    for i, c in enumerate(comps, start=1):
        ref = f"<b>{_esc(c['ref_code'])}</b> {_esc(c['ref_name'])}" if c["ref_code"] else "—"
        mark = "да" + (" (вручную)" if c["manual"] else "") if c["is_ai"] else ("нет (вручную)" if c["manual"] else "нет")
        data.append([Paragraph(f"<b>{c['code']}</b>", st["cell"]), Paragraph(_esc(c["text"]), st["cell"]),
                     Paragraph(ref, st["cell"]), Paragraph(f"{c['score']:.3f}", st["cell"]), Paragraph(mark, st["cell"])])
        if c["is_ai"]:
            ai_rows.append(i)
    t = Table(data, colWidths=[16 * mm, 64 * mm, 45 * mm, 23 * mm, 22 * mm], repeatRows=1)
    style = [("LINEBELOW", (0, 0), (-1, 0), 1, NAVY), ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
             ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    style += [("BACKGROUND", (0, r), (-1, r), TEAL_SOFT) for r in ai_rows]
    t.setStyle(TableStyle(style))
    story.append(t)

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
