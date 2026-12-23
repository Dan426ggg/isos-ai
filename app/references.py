import math
import csv
from pathlib import Path

from app.models import RefCompetency, Reference
from app.text import auto_keywords


class ReferenceError_(Exception):
    pass


def _yes(value, default=True) -> bool:
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() in ("да", "yes", "1", "true", "+")


def _rows_xlsx(path: Path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
        title = None
        if "сведения" in wb.sheetnames:
            for k, v in wb["сведения"].iter_rows(values_only=True):
                if k == "наименование":
                    title = v
    finally:
        wb.close()
    return rows, title


def _rows_csv(path: Path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        sample = f.read(2048)
        f.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
        return list(csv.reader(f, dialect)), None


LOADERS = {".xlsx": _rows_xlsx, ".csv": _rows_csv}


def load_reference(path: str | Path) -> Reference:
    path = Path(path)
    loader = LOADERS.get(path.suffix.lower())
    if loader is None:
        raise ReferenceError_(f"Неизвестный формат эталона: {path.name}")
    rows, title = loader(path)
    if not rows:
        raise ReferenceError_("Файл эталона пуст.")
    header = [str(h or "").strip().lower() for h in rows[0]]
    for col in ("код", "наименование"):
        if col not in header:
            raise ReferenceError_(f"В файле эталона нет столбца «{col}».")
    idx = {name: header.index(name) for name in header if name}

    def get(row, name):
        i = idx.get(name)
        return row[i] if i is not None and i < len(row) else None

    prof_cols = {h.split(":", 1)[1].strip(): i for i, h in enumerate(header) if h.startswith("уровень:")}
    prof_names = {name: str(rows[0][i]).split(":", 1)[1].strip() for name, i in prof_cols.items()}
    professions: dict[str, dict[str, int]] = {prof_names[n]: {} for n in prof_cols}
    comps, block_weights = [], {}
    for row in rows[1:]:
        code, name = get(row, "код"), get(row, "наименование")
        if not code or not name:
            continue
        if not str(code).strip() or not str(name).strip():
            raise ReferenceError_("Укажите код и наименование компетенции.")
        if any(c.code == str(code).strip() for c in comps):
            raise ReferenceError_(f"Повторяется код компетенции: {code}")
        kw_raw = get(row, "ключевые_слова") or ""
        keywords = [k.strip().lower() for k in str(kw_raw).split(";") if k.strip()]
        auto = not keywords
        if auto:
            keywords = auto_keywords(str(name))
        comps.append(RefCompetency(
            code=str(code).strip(), name=str(name).strip(), block=str(get(row, "блок") or "").strip(),
            keywords=keywords, ai_core=_yes(get(row, "ядро_ии")), required=_yes(get(row, "требуется")),
            auto_keywords=auto, area=str(get(row, "направление") or "").strip()))
        for name_l, i in prof_cols.items():
            raw = row[i] if i < len(row) else None
            try:
                value = float(str(raw).replace(",", ".")) if raw not in (None, "") else 0.0
                if value not in (0, 1, 2, 3):
                    raise ValueError
                level = int(value)
            except ValueError:
                raise ReferenceError_(f"Уровень профессии «{prof_names[name_l]}» должен быть числом 0–3: {raw}")
            if level > 0:
                professions[prof_names[name_l]][comps[-1].code] = level
        w = get(row, "вес_блока")
        if w not in (None, "") and comps[-1].block not in block_weights:
            try:
                block_weights[comps[-1].block] = float(str(w).replace(",", "."))
            except ValueError:
                raise ReferenceError_(f"Вес блока «{comps[-1].block}» должен быть числом: {w}")
            if not math.isfinite(block_weights[comps[-1].block]) or block_weights[comps[-1].block] < 0:
                raise ReferenceError_(f"Вес блока «{comps[-1].block}» должен быть конечным неотрицательным числом.")
    if not comps:
        raise ReferenceError_("В файле эталона нет ни одной компетенции.")
    return Reference(title or path.stem, comps, block_weights, {p: l for p, l in professions.items() if l})
