import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openpyxl import load_workbook

from app.analysis import Settings, analyze
from app.parser import parse_files
from app.references import load_reference


def read_labels(path: Path) -> dict[str, bool]:
    ws = load_workbook(path, data_only=True).worksheets[0]
    labels = {}
    for code, _text, _disc, mark in ws.iter_rows(min_row=2, max_col=4, values_only=True):
        if code and mark and str(mark).strip().lower() in ("да", "нет"):
            labels[str(code).strip()] = str(mark).strip().lower() == "да"
    return labels


def metrics(pred: dict[str, bool], gold: dict[str, bool]) -> dict:
    tp = sum(pred[c] and gold[c] for c in gold)
    fp = sum(pred[c] and not gold[c] for c in gold)
    fn = sum(not pred[c] and gold[c] for c in gold)
    tn = sum(not pred[c] and not gold[c] for c in gold)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "accuracy": (tp + tn) / len(gold),
            "precision": precision, "recall": recall, "f1": f1}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default=str(ROOT / "data/expert_labels.xlsx"))
    ap.add_argument("--opop", default=str(ROOT / "data/samples/ОПОП_09.03.01_СИИ_бакалавриат.docx"))
    ap.add_argument("--reference", default=str(ROOT / "data/references/bmpk_2024.xlsx"))
    args = ap.parse_args()

    gold = read_labels(Path(args.labels))
    if not gold:
        print("В файле разметки нет отметок «да»/«нет». Заполните столбец «ии».")
        return 1
    program = parse_files([args.opop])
    reference = load_reference(args.reference)
    missing = [c.code for c in program.competencies if c.code not in gold]
    if missing:
        print(f"Не размечены: {', '.join(missing)} – они не учитываются.")
    print(f"Размечено компетенций: {len(gold)}, из них ИИ по мнению эксперта: {sum(gold.values())}")
    print(f"Эталон: {reference.title}\n")

    methods = [("dictionary", "Словарный")]
    try:
        import sentence_transformers
        methods += [("semantic", "Семантический"), ("hybrid", "Гибридный")]
    except Exception:
        print("sentence-transformers недоступен – оценивается только словарный метод.\n")

    print(f"{'Метод':<14} {'Верно':>6} {'Точн.':>6} {'Полн.':>6} {'F1':>6}   TP FP FN TN")
    errors = {}
    for key, name in methods:
        res = analyze(program, reference, Settings(method=key))
        pred = {c.code: c.is_ai for c in res.competencies if c.code in gold}
        m = metrics(pred, {c: gold[c] for c in pred})
        print(f"{name:<14} {m['accuracy']:>6.0%} {m['precision']:>6.0%} {m['recall']:>6.0%} {m['f1']:>6.2f}"
              f"   {m['tp']:>2} {m['fp']:>2} {m['fn']:>2} {m['tn']:>2}")
        errors[name] = [(c.code, c.is_ai, c.ref_code, c.score) for c in res.competencies
                        if c.code in gold and c.is_ai != gold[c.code]]

    for name, errs in errors.items():
        print(f"\nРасхождения с экспертом – {name.lower()} метод ({len(errs)}):")
        for code, is_ai, ref_code, score in errs:
            kind = "лишнее «ИИ»" if is_ai else "пропуск ИИ"
            print(f"  {code:<7} {kind:<12} ближайшая {ref_code or '—':<6} близость {score:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
