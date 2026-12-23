import argparse
from pathlib import Path

from app.analysis import Settings, analyze
from app.parser import parse_files
from app.references import load_reference

ROOT = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser(description="Оценка соответствия ОПОП профилю «Искусственный интеллект»")
    ap.add_argument("files", nargs="+", help="файлы ОПОП (DOCX, PDF)")
    ap.add_argument("--reference", default=str(ROOT / "data/references/bmpk_2024.xlsx"),
                    help="файл эталонной модели (XLSX, CSV)")
    ap.add_argument("--method", choices=["dictionary", "semantic", "hybrid"], default="hybrid")
    ap.add_argument("--threshold", type=float, default=None)
    args = ap.parse_args()

    program = parse_files(args.files)
    reference = load_reference(args.reference)
    settings = Settings(method=args.method)
    if args.threshold is not None:
        settings.threshold = args.threshold
        if not 0 < settings.threshold <= 1:
            ap.error("Порог должен быть больше 0 и не больше 1.")
    res = analyze(program, reference, settings)

    print(f"ОПОП:    {res.program_title}")
    print(f"Эталон:  {res.reference_title}")
    print(f"Метод:   {res.method}, порог {settings.threshold}\n")
    print(f"{'Код':<7} {'ИИ':<4} {'Близ.':<6} {'Эталон':<7} Формулировка")
    for r in res.competencies:
        mark = "да" if r.is_ai else "-"
        print(f"{r.code:<7} {mark:<4} {r.score:<6.2f} {r.ref_code or '':<7} {r.text[:70]}")
    print(f"\nK1 (доля ПК, относящихся к ИИ)      = {res.k1:5.1f} %")
    print(f"K2 (покрытие эталона)               = {res.k2:5.1f} %")
    print(f"K  (интегральный)                   = {res.k:5.1f} %")
    print(f"Заключение: ОПОП {res.conclusion.upper()} профилю «Искусственный интеллект»\n")
    if res.non_ai_profile_disciplines:
        print("Профильные дисциплины без компетенций ИИ:")
        for d in res.non_ai_profile_disciplines:
            print("  -", d)
    if res.uncovered_reference:
        print("Компетенции эталона, не отраженные в ОПОП:")
        for u in res.uncovered_reference:
            print("  -", u)


if __name__ == "__main__":
    main()
