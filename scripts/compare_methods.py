import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.analysis import Settings, analyze
from app.parser import ParseError, parse_files
from app.references import load_reference

ROOT = Path(__file__).resolve().parents[1]
METHODS = [("dictionary", "словарный"), ("semantic", "семантический"), ("hybrid", "гибридный")]
SHORT = {"не соответствует": "не соотв.", "частично соответствует": "частично", "соответствует": "соотв."}


def main():
    folders = [Path(a) for a in sys.argv[1:]] or [ROOT / "data" / "samples", ROOT / "data" / "samples" / "real",
                                                  ROOT / "data" / "samples" / "ОПОПЫ"]
    files = sorted(f for d in folders if d.exists() for f in d.iterdir() if f.suffix.lower() in (".pdf", ".docx"))
    ref = load_reference(ROOT / "data" / "references" / "bmpk_2024.xlsx")
    print(f"Эталон: {ref.title}")
    print(f"Программ: {len(files)}. Первый запуск семантического метода загружает модель (до минуты).\n")

    head = f"{'ОПОП':42} {'ПК':>3}" + "".join(f" | {name[:5]:>5} ИИ-ПК {'K':>5} {'вывод':9}" for _, name in METHODS)
    print(head)
    print("-" * len(head))
    rows = []
    started = time.time()
    for f in files:
        try:
            program = parse_files([f])
        except ParseError as e:
            print(f"{f.stem[:42]:42} ошибка разбора: {e}")
            continue
        pk = {c.code for c in program.competencies if c.kind == "ПК"}
        line = f"{f.stem[:42]:42} {len(pk):3}"
        row = {"ОПОП": f.stem, "ПК": len(pk)}
        for method, name in METHODS:
            r = analyze(program, ref, Settings(method=method))
            ai_pk = sum(1 for c in r.competencies if c.is_ai and c.code in pk)
            line += f" | {'':5} {ai_pk:5} {r.k:5.1f} {SHORT[r.conclusion]:9}"
            row.update({f"{name}: ИИ-ПК": ai_pk, f"{name}: K1": r.k1, f"{name}: K2": r.k2,
                        f"{name}: K": r.k, f"{name}: заключение": r.conclusion})
        print(line)
        rows.append(row)

    out = ROOT / "data" / "compare_methods.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), delimiter=";")
        w.writeheader()
        w.writerows(rows)
    print(f"\nГотово за {time.time() - started:.0f} с. Таблица сохранена: {out}")
    for _, name in METHODS:
        changed = sum(1 for r in rows if r[f"{name}: заключение"] != r["словарный: заключение"])
        if name != "словарный":
            print(f"{name}: заключение отличается от словарного у {changed} из {len(rows)} программ")


if __name__ == "__main__":
    main()
