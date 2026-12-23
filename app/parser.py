import re
import unicodedata
from pathlib import Path

from app.models import Competency, Discipline, Program

_LAT = r"SS|MF|BD|ML|DL|PL|LC|LLM|FC|AIS|CV|NLP|RL|DS|DE|DO|SE|MLOPS"
_PRE = r"(?:М\s*-?\s*)?СПК\s*\(\s*\d+\s*\)|УК[А-ЯЁ]?о?|БКП|ОПК[А-ЯЁ]?о?|ПК[А-ЯЁ]?о?"
_NUM = r"(?:[A-Z]{2}\s*[-–—]\s*)?\d+(?:\.\d+)?"
_SUF = r"(?:[-–—]\s*[А-ЯЁA-Z]{2,4}){2,}\s*[-–—]\s*\d+"
CODE_RE = re.compile(rf"^\s*(?P<pre>{_PRE}|{_LAT})\s*[-–—]\s*(?P<num>{_NUM})(?!\d)(?:{_SUF})?\.?")
CODE_IN_TEXT_RE = re.compile(rf"(?<![А-Яа-яЁёA-Za-z-])(?P<pre>{_PRE})\s*[-–—]\s*(?P<num>{_NUM})(?!\d)(?:{_SUF})?\.?\s*")
FORMULATION_RE = re.compile(r"\s*[.:]?\s*(способ|готов|облада)", re.IGNORECASE)
HEADING_CHARS = 1500
NO_DISCIPLINES = {"", "не предусмотрены", "-", "–"}


class ParseError(Exception):
    pass


def _fix_ocr(text: str) -> str:
    text = re.sub(r"(?<![A-Za-zА-Яа-яЁё])[OО](?:II|П)[KК](?=[А-ЯЁ]?\s*[-–—])", "ОПК", text)
    text = re.sub(r"(?<![A-Za-zА-Яа-яЁё])(?:II|П)[KК](?=[А-ЯЁ]?\s*[-–—])", "ПК", text)
    text = re.sub(r"(?<![A-Za-zА-Яа-яЁё])[YУ][KК](?=[А-ЯЁ]?\s*[-–—]\s*\d)", "УК", text)
    text = re.sub(r"((?:[А-ЯЁ]{2,5}|[A-Z]{2})\s*[-–—]\s*)З(?=\s*[-–—\s])", r"\g<1>3", text)
    return re.sub(r"((?:[А-ЯЁ]{2,5}|[A-Z]{2})\s*[-–—]\s*)[lI](?![A-Za-zА-Яа-яЁё])", r"\g<1>1", text)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("̆", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip(" /")


def _kind(prefix: str) -> str:
    if prefix.startswith("УК") or prefix == "SS":
        return "УК"
    if prefix.startswith("ОПК") or prefix == "БКП":
        return "ОПК"
    return "ПК"


def _code(match) -> tuple[str, str]:
    prefix = re.sub(r"\s+", "", match.group("pre"))
    prefix = re.sub(r"^М-?", "", prefix)
    if prefix == "ПКо":
        prefix = "ПК"
    num = re.sub(r"\s*[-–—]\s*", "-", match.group("num"))
    num = ".".join(str(int(x)) if x.isdigit() else x for x in num.split("."))
    return f"{prefix}-{num}", _kind(prefix)


def _is_indicator(match, after: str) -> bool:
    return "." in match.group("num") and not FORMULATION_RE.match(after)


def _clean_cell(cell: str | None) -> str:
    cell = _fix_ocr(cell or "")
    return re.sub(r"([а-яё])-\s*\n\s*([а-яё])", r"\1\2", cell)


def _split_disciplines(cell: str) -> list[str]:
    items: list[str] = []
    for part in re.split(r"[\n;]", cell):
        name = _norm(part).rstrip(".,")
        if not name:
            continue
        if items and name[0].islower():
            items[-1] = f"{items[-1]} {name}"
        else:
            items.append(name)
    result = []
    for name in items:
        if name.lower() not in NO_DISCIPLINES and name not in result:
            result.append(name)
    return result


INDICATOR_RE = re.compile(r"(УК|ОПК|ПК)[А-ЯЁ]?\s*-\s*\d+\.\d+(?!\d)(?!\.?\s*[Сс]пособ)|^\s*ИД|\b(Знать|Уметь|Владеть|Знает|Умеет|Владеет)\b", re.I)
DISC_HEAD_RE = re.compile(r"\s*(наименовани\w*\s+(учебных\s+)?дисциплин|дисциплины|формирующие\s+дисциплины)", re.I)
HEADER_RE = re.compile(r"код и наименование|наименование категори|^\s*шифр\s*$|^\s*индекс\s*$|результаты обучения", re.I)


def _codes_in(cell: str) -> list[str]:
    return [_code(m)[0] for m in CODE_IN_TEXT_RE.finditer(_norm(cell))]


def _credits(cell: str) -> float | None:
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*$", cell or "")
    return float(m.group(1).replace(",", ".")) if m else None


class _TableReader:

    def __init__(self):
        self.competencies: list[Competency] = []
        self.links: list[list] = []
        self.mode = None
        self.ncols = 0
        self.disc_col = None
        self.name_col = self.comp_col = self.credit_col = None
        self.cur: Competency | None = None
        self.cur_col = None
        self.prev_header = False

    def _header(self, cells: list[str]) -> bool:
        low = [c.lower() for c in cells]
        if any(CODE_RE.match(c) for c in cells):
            return False
        if not any(HEADER_RE.search(c) or DISC_HEAD_RE.match(c) for c in cells):
            return False
        comp_col = next((i for i, c in enumerate(low) if re.match(r"\s*(формируемые\s+|коды\s+)?компетенц", c) and len(c) < 40), None)
        name_col = next((i for i, c in enumerate(low) if re.match(r"\s*наименование\s+дисциплин", c)), None)
        multi_row = self.prev_header and self.ncols == len(cells)
        self.ncols = len(cells)
        self.cur = None
        if multi_row and comp_col is None and name_col is None:
            col = next((i for i, c in enumerate(cells) if DISC_HEAD_RE.match(c)), None)
            if col is not None:
                self.disc_col = col
            return True
        if comp_col is not None and name_col is not None:
            self.mode, self.comp_col, self.name_col = "disc", comp_col, name_col
            self.credit_col = next((i for i, c in enumerate(low) if "з.е" in c or "зачетн" in c), None)
        else:
            self.mode = "comp"
            self.disc_col = next((i for i, c in enumerate(cells) if DISC_HEAD_RE.match(c)), None)
        return True

    def row(self, raw: list[str | None]):
        cells = [_clean_cell(c) for c in raw]
        if not any(c.strip() for c in cells):
            return
        is_header = self._header(cells)
        self.prev_header = is_header
        if is_header:
            return
        if len(cells) != self.ncols:
            self.mode, self.ncols, self.disc_col, self.cur = None, len(cells), None, None
        if self.mode == "disc":
            self._disc_row(cells)
        else:
            self._comp_row(cells)

    def _disc_row(self, cells):
        name = _norm(cells[self.name_col]) if self.name_col < len(cells) else ""
        codes = _codes_in(cells[self.comp_col]) if self.comp_col < len(cells) else []
        credits = _credits(cells[self.credit_col]) if self.credit_col is not None and self.credit_col < len(cells) else None
        index = _norm(cells[0]) if self.name_col > 0 else ""
        new = bool(index) or (name and name[0].isupper() and not self.links)
        if new and name:
            self.links.append([name, codes, credits])
        elif self.links:
            last = self.links[-1]
            if name and name[0].islower():
                last[0] = f"{last[0]} {name}"
            last[1].extend(c for c in codes if c not in last[1])
            if last[2] is None:
                last[2] = credits

    def _comp_row(self, cells):
        uniq_idx = []
        for i, c in enumerate(cells):
            if not uniq_idx or c != cells[uniq_idx[-1]]:
                uniq_idx.append(i)
        for pos, i in enumerate(uniq_idx):
            m = CODE_RE.match(cells[i])
            if not m:
                continue
            if len(CODE_IN_TEXT_RE.findall(cells[i])) >= 3:
                continue
            rest = cells[i][m.end():]
            nxt = uniq_idx[pos + 1:]
            if _is_indicator(m, rest if rest.strip() else (cells[nxt[0]] if nxt else "")):
                continue
            code, kind = _code(m)
            if re.search(r"[А-Яа-яЁё]{3}", rest) or not nxt:
                text_raw, col = rest, i
            elif INDICATOR_RE.search(cells[nxt[0]][:40]) and not FORMULATION_RE.match(cells[nxt[0]]):
                text_raw, col = "", i
            else:
                text_raw, col = CODE_RE.sub("", cells[nxt[0]]), nxt[0]
                nxt = nxt[1:]
            comp = Competency(code, kind, _norm(text_raw))
            comp.disciplines = self._disciplines(cells, nxt)
            self.competencies.append(comp)
            self.cur, self.cur_col = comp, col
            return
        if self.cur is None:
            return
        extra = _norm(cells[self.cur_col]) if self.cur_col < len(cells) else ""
        if extra and not INDICATOR_RE.search(extra) and not CODE_IN_TEXT_RE.search(extra):
            self.cur.text = f"{self.cur.text} {extra}".strip()
        for d in self._disciplines(cells, None):
            if self.cur.disciplines and d[0].islower():
                self.cur.disciplines[-1] = f"{self.cur.disciplines[-1]} {d}"
            elif d not in self.cur.disciplines:
                self.cur.disciplines.append(d)

    def _disciplines(self, cells, rest_idx):
        if self.mode == "comp" and self.disc_col is not None:
            return _split_disciplines(cells[self.disc_col]) if self.disc_col < len(cells) else []
        if rest_idx and self.mode is None:
            last = cells[rest_idx[-1]]
            if not INDICATOR_RE.search(last):
                return _split_disciplines(last)
        return []


def _from_rows(tables: list[list[list[str]]]) -> tuple[list[Competency], list[list]]:
    reader = _TableReader()
    for table in tables:
        for row in table:
            reader.row(row)
    for c in reader.competencies:
        text = re.sub(r"([а-яё])-\s+([а-яё])", r"\1\2", c.text)
        text = re.sub(r"\bСпо\s*-?\s*со\s*-?\s*бен", "Способен", text)
        c.text = re.sub(r"\s+", " ", text).strip(" .;")
    return reader.competencies, reader.links


def _from_text(text: str) -> list[Competency]:
    text = _fix_ocr(text)
    matches = list(CODE_IN_TEXT_RE.finditer(text))
    found: dict[str, Competency] = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = _norm(text[m.end():end])
        if not re.match(r"(способ|готов)", body.lower()):
            continue
        body = re.split(r"(?<=[.;])\s", body)[0].rstrip(".;")
        code, kind = _code(m)
        if code not in found or len(body) > len(found[code].text):
            found[code] = Competency(code, kind, body)
    return list(found.values())


SPK_RE = re.compile(r"\(\s*(?:М\s*-?\s*)?СПК\s*\(\s*(\d+)\s*\)\s*[-–—]\s*(\d+)\s*\)")


def _spk_from_text(text: str) -> list[Competency]:
    text = re.sub(r"\s+", " ", text)
    found, prev = [], 0
    for m in SPK_RE.finditer(text):
        seg = text[prev:m.start()]
        prev = m.end()
        body = seg[max(seg.rfind(";"), seg.rfind(":")) + 1:].strip(" ,.")
        body = re.sub(r"([а-яё])-\s+([а-яё])", r"\1\2", body)
        if len(body) >= 15:
            found.append(Competency(f"СПК({int(m.group(1))})-{int(m.group(2))}", "ПК", _norm(body)))
    return found


TAIL_RE = re.compile(r"\(\s*(?P<pre>УК|ОПК|ПК[А-ЯЁ]?)\s*[-–—]\s*(?P<num>\d+)\s*\)")


def _tail_from_text(text: str) -> list[Competency]:
    text = _fix_ocr(text)
    found: dict[str, Competency] = {}
    prev = 0
    for m in TAIL_RE.finditer(text):
        seg = text[prev:m.start()]
        prev = m.end()
        starts = [x.start() for x in re.finditer(r"(?<![А-Яа-яЁё])(Способен|Готов)", seg)]
        if starts:
            seg = seg[starts[-1]:]
        else:
            lines = [x.start() for x in re.finditer(r"(?m)^[ \t]*[А-ЯЁ][а-яё]", seg)]
            if not lines:
                continue
            seg = seg[lines[-1]:]
        body = re.sub(r"([а-яё])-\s+([а-яё])", r"\1\2", re.sub(r"\s+", " ", seg))
        body = _norm(body).strip(" ,.;")
        code, kind = _code(m)
        if 15 <= len(body) <= 400 and (code not in found or len(body) > len(found[code].text)):
            found[code] = Competency(code, kind, body)
    return list(found.values())


def _read_docx(path: Path) -> tuple[list[list[str]], str]:
    import docx
    document = docx.Document(str(path))
    tables = [[[cell.text for cell in row.cells] for row in table.rows] for table in document.tables]
    text = "\n".join(p.text for p in document.paragraphs)
    return tables, text


def _read_pdf(path: Path) -> tuple[list[list[str]], str]:
    import pdfplumber
    rows, pages = [], []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            pages.append(page.extract_text() or "")
            rows.extend(page.extract_tables())
    text = "\n".join(pages)
    if not text.strip():
        raise ParseError("В PDF-файле нет текстового слоя (документ отсканирован).")
    return rows, text


def _merge(found: list[Competency]) -> list[Competency]:
    merged: dict[str, Competency] = {}
    for c in found:
        if c.code not in merged:
            merged[c.code] = c
            continue
        m = merged[c.code]
        if len(c.text) > len(m.text):
            m.text = c.text
        for d in c.disciplines:
            if d not in m.disciplines:
                m.disciplines.append(d)
    order = {"УК": 0, "ОПК": 1, "ПК": 2}

    def natural(code: str):
        return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|[^\d\W]+", code)]
    return sorted(merged.values(), key=lambda c: (order[c.kind], natural(c.code)))


def _drop_indicators(found: list[Competency], text: str) -> list[Competency]:
    mephi_style = re.search(r"(?<![А-Яа-яЁё])[ЗУВ]\s*-\s*(?:УК|ОПК|ПК)", text)
    bases = {c.code for c in found if "." not in c.code}
    out = []
    for c in found:
        if "." in c.code:
            base, prefix = c.code.split(".")[0], c.code.split("-")[0]
            if re.fullmatch(_LAT, prefix) or (not mephi_style and base in bases):
                continue
        out.append(c)
    return out


def parse_files(paths: list[str | Path], title: str | None = None) -> Program:
    found: list[Competency] = []
    links: list[list] = []
    heading = ""
    for p in map(Path, paths):
        ext = p.suffix.lower()
        if ext == ".docx":
            rows, text = _read_docx(p)
        elif ext == ".pdf":
            rows, text = _read_pdf(p)
        else:
            raise ParseError(f"Неподдерживаемый формат файла: {p.name} (нужен DOCX или PDF).")
        if not heading:
            heading = re.sub(r"\s+", " ", text[:HEADING_CHARS]).strip()
        part, part_links = _from_rows(rows)
        have = {c.code for c in part if len(c.text) >= 20}
        in_text = [c for c in _from_text(text) + _spk_from_text(text) if c.code not in have]
        known = {c.code for c in part} | {c.code for c in in_text}
        file_found = part + in_text + [c for c in _tail_from_text(text) if c.code not in known]
        found.extend(_drop_indicators(file_found, text))
        links.extend(part_links)
    competencies = _merge(found)
    by_code = {c.code: c for c in competencies}
    credits: dict[str, float] = {}
    for name, codes, cr in links:
        if cr:
            credits[name] = cr
        for code in codes:
            if code in by_code and name not in by_code[code].disciplines:
                by_code[code].disciplines.append(name)
    if not competencies:
        raise ParseError("В документах не найдено ни одной компетенции с кодом вида УК-N, ОПК-N, ПК-N.")

    disciplines: dict[str, Discipline] = {}
    for c in competencies:
        for name in c.disciplines:
            d = disciplines.setdefault(name, Discipline(name, credits.get(name, 1.0)))
            if c.kind in ("ОПК", "ПК") and not re.search(r"практик|ВКР|научно-исследовательск|проектн", name, re.I):
                d.is_profile = True
    return Program(title or Path(paths[0]).stem, competencies, list(disciplines.values()), heading)
