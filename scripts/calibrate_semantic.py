import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.analysis import Settings, analyze
from app.parser import parse_files
from app.references import load_reference

SAMPLE = ROOT / "data/samples/ОПОП_09.03.01_СИИ_бакалавриат.docx"
REFS = {"БМПК 2024": ROOT / "data/references/bmpk_2024.xlsx",
        "Модель 2021": ROOT / "data/references/model_2021_bachelor.xlsx"}
THRESHOLDS = [0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75]


def main():
    program = parse_files([SAMPLE])
    for name, path in REFS.items():
        ref = load_reference(path)
        print(f"\n===== Эталон: {name} =====")
        dict_res = analyze(program, ref, Settings(method="dictionary"))
        dict_ai = {c.code: c.is_ai for c in dict_res.competencies}

        base = analyze(program, ref, Settings(method="semantic", threshold=0.0))
        print(f"{'Код':<7} {'Близ.':>6}  {'Эталон':<6} {'Слов.':<5} Формулировка")
        for c in base.competencies:
            print(f"{c.code:<7} {c.score:>6.3f}  {c.ref_code or '':<6} {'ИИ' if dict_ai[c.code] else '-':<5} {c.text[:60]}")

        print(f"\n{'Порог':>6} {'K1':>6} {'K2':>6} {'K':>6}  {'Согл.':>6}  Заключение")
        for t in THRESHOLDS:
            r = analyze(program, ref, Settings(method="semantic", threshold=t))
            agree = sum(c.is_ai == dict_ai[c.code] for c in r.competencies) / len(r.competencies)
            print(f"{t:>6.2f} {r.k1:>6.1f} {r.k2:>6.1f} {r.k:>6.1f}  {agree:>6.0%}  {r.conclusion}")
        print(f"\nСловарный метод: K1={dict_res.k1} K2={dict_res.k2} K={dict_res.k} – {dict_res.conclusion}")


if __name__ == "__main__":
    main()
