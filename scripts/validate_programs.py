import argparse
import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.analysis import Settings, analyze
from app.parser import ParseError, parse_files
from app.references import load_reference

COLUMNS = ["ОПОП", "УК", "ОПК", "ПК", "дисциплин", "K1", "K2", "K", "заключение",
           "ИИ только в названии", "погранично", "ближайшая профессия", "разбор, с", "анализ, с"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*", type=Path)
    ap.add_argument("--method", default="dictionary", choices=["dictionary", "semantic", "hybrid"])
    ap.add_argument("--reference", type=Path, default=ROOT / "data" / "references" / "bmpk_2024.xlsx")
    ap.add_argument("--csv", type=Path, help="записать результаты в файл CSV")
    args = ap.parse_args()

    folders = args.folders or [ROOT / "data" / "samples", ROOT / "data" / "samples" / "real",
                               ROOT / "data" / "samples" / "ОПОПЫ"]
    files = sorted(f for d in folders if d.exists() for f in d.iterdir() if f.suffix.lower() in (".pdf", ".docx"))
    ref = load_reference(args.reference)
    settings = Settings(method=args.method)
    print(f"Эталон: {ref.title}\nМетод: {args.method}\n")
    print(f"{'ОПОП':45} {'УК':>3} {'ОПК':>3} {'ПК':>3} {'дисц':>4} {'K1':>6} {'K2':>6} {'K':>6}  заключение")
    rows = []
    for f in files:
        t0 = time.perf_counter()
        try:
            program = parse_files([f])
        except ParseError as e:
            print(f"{f.stem[:45]:45} ошибка разбора: {e}")
            rows.append([f.stem] + [""] * 7 + [f"ошибка разбора: {e}"] + [""] * 5)
            continue
        t1 = time.perf_counter()
        r = analyze(program, ref, settings)
        t2 = time.perf_counter()
        n = {k: sum(c.kind == k for c in program.competencies) for k in ("УК", "ОПК", "ПК")}
        flags = (" (ИИ только в названии)" if r.declared_only else "") + (" (погранично)" if r.borderline else "")
        print(f"{f.stem[:45]:45} {n['УК']:3} {n['ОПК']:3} {n['ПК']:3} {len(program.disciplines):4} "
              f"{r.k1:6.1f} {r.k2:6.1f} {r.k:6.1f}  {r.conclusion}{flags}")
        rows.append([f.stem, n["УК"], n["ОПК"], n["ПК"], len(program.disciplines), r.k1, r.k2, r.k, r.conclusion,
                     "да" if r.declared_only else "", "да" if r.borderline else "",
                     r.professions[0]["profession"] if r.professions else "",
                     round(t1 - t0, 2), round(t2 - t1, 2)])
    done = [r for r in rows if r[1] != ""]
    print(f"\nВсего: {len(rows)}, разобрано: {len(done)}")
    for c in ("соответствует", "частично соответствует", "не соответствует"):
        print(f"  {c}: {sum(r[8] == c for r in done)}")
    if done:
        print(f"Наибольшее время: разбор {max(r[12] for r in done):.2f} с, анализ {max(r[13] for r in done):.2f} с")
    if args.csv:
        with open(args.csv, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(COLUMNS)
            w.writerows(rows)
        print(f"Результаты записаны в {args.csv}")


if __name__ == "__main__":
    main()
