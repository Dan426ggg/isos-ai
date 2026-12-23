import tempfile
import unittest
from pathlib import Path

import docx

from app.analysis import Settings, analyze
from app.parser import ParseError, parse_files
from app.references import load_reference
from app.text import found_keywords, normalize

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data/samples/ОПОП_09.03.01_СИИ_бакалавриат.docx"
BMPK = ROOT / "data/references/bmpk_2024.xlsx"
MODEL_2021 = ROOT / "data/references/model_2021_bachelor.xlsx"


def make_opop(rows, path):
    d = docx.Document()
    d.add_paragraph("Тестовая ОПОП")
    t = d.add_table(rows=1, cols=4)
    for cell, text in zip(t.rows[0].cells, ["Шифр", "Компетенция", "Индикаторы", "Дисциплины"]):
        cell.text = text
    for code, text, discs in rows:
        cells = t.add_row().cells
        cells[0].text, cells[1].text, cells[2].text, cells[3].text = code, text, "Не предусмотрены", "\n".join(discs)
    d.save(path)


class TestKeywords(unittest.TestCase):
    def test_word_forms(self):
        text = normalize("Методы машинного обучения и Базы данных")
        self.assertEqual(found_keywords(text, ["машинн обучен", "баз данн"]), ["машинн обучен", "баз данн"])

    def test_abbreviation_whole_word(self):
        self.assertEqual(found_keywords(normalize("системы ИИ"), ["ии"]), ["ии"])
        self.assertEqual(found_keywords(normalize("Мlops и Linux"), ["ml"]), [])


class TestParser(unittest.TestCase):
    def test_sample_opop(self):
        program = parse_files([SAMPLE])
        codes = [c.code for c in program.competencies]
        self.assertEqual(len(codes), 33)
        self.assertEqual(codes[0], "УК-1")
        self.assertEqual(codes[-1], "ПК-11")
        pk6 = next(c for c in program.competencies if c.code == "ПК-6")
        self.assertIn("машинного обучения", pk6.text)
        self.assertIn("Методы машинного обучения и искусственного интеллекта", pk6.disciplines)

    def test_wrong_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "opop.txt"
            p.write_text("УК-1 Способен")
            with self.assertRaises(ParseError):
                parse_files([p])


class TestTableLayouts(unittest.TestCase):

    def test_code_in_second_column_with_indicators(self):
        from app.parser import _from_rows
        table = [
            ["Категория", "Код и наименование универсальной компетенции", "Код и наименование индикатора"],
            ["Системное мышление", "УК-1. Способен осуществлять поиск,", "УК-1.1. Знать: методики"],
            [None, "критический анализ и синтез информации", "УК-1.2. Уметь: применять"],
        ]
        comps, _ = _from_rows([table])
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0].text, "Способен осуществлять поиск, критический анализ и синтез информации")
        self.assertEqual(comps[0].disciplines, [])

    def test_multirow_header_and_wrapped_disciplines(self):
        from app.parser import _from_rows
        table = [
            ["", "", "Результаты обучения", "Дисциплины учебного плана"],
            ["Код и наименование компетенции", "Код и наименование индикатора", "", ""],
            ["ОПК-1. Способен применять знания", "ИД1.ОПК-1.1. Знает", "Знает", "Математический анализ"],
            ["", "", "", "Системы искусственного"],
            ["", "", "", "интеллекта"],
        ]
        comps, _ = _from_rows([table])
        self.assertEqual(comps[0].disciplines, ["Математический анализ", "Системы искусственного интеллекта"])

    def test_discipline_to_competency_table(self):
        from app.parser import _from_rows
        table = [
            ["Индекс", "Наименование дисциплины (модулей) и практик", "Краткое содержание", "Компетенции", "Объем з.е."],
            ["Б1.В.05", "Машинное обучение", "Регрессия, классификация", "ПК-1; ПК- 2", "5"],
        ]
        _, links = _from_rows([table])
        self.assertEqual(links, [["Машинное обучение", ["ПК-1", "ПК-2"], 5.0]])


class TestUniversityFormats(unittest.TestCase):

    def test_bmstu_pilot_codes(self):
        from app.parser import _from_rows
        comps, _ = _from_rows([[["Шифр", "Собственные профессиональные компетенции (ПКП):", "Соответствие ФГОС ВО"],
                                ["УКП-1", "Способен осуществлять поиск информации", "УК-1"],
                                ["БКП-3", "Способен понимать принципы работы ИИ", "ОПК-2"],
                                ["ПКП-4", "Способен разрабатывать системы искусственного интеллекта", ""]]])
        self.assertEqual([(c.code, c.kind) for c in comps], [("УКП-1", "УК"), ("БКП-3", "ОПК"), ("ПКП-4", "ПК")])

    def test_mephi_dotted_competency_vs_indicator(self):
        from app.parser import _from_rows
        comps, _ = _from_rows([[["Задача", "Объект", "Код и наименование профессиональной компетенции", "Индикатор"],
                                ["-работа с данными", "Данные", "ПК-5.17 Способен осуществлять очистку данных",
                                 "З-ПК-5.17 Знать методы очистки данных"],
                                ["", "", "УК-1.1. Знать методы анализа", ""]]])
        self.assertEqual([c.code for c in comps], ["ПК-5.17"])
        self.assertIn("очистку данных", comps[0].text)

    def test_msu_specialized_after_text(self):
        from app.parser import _spk_from_text
        text = ("компетенциями: способность применять методы машинного обучения и интеллектуального "
                "анализа данных (М-СПК(1)–3); способность читать англоязычную литературу (МСПК(1)–4).")
        comps = _spk_from_text(text)
        self.assertEqual([c.code for c in comps], ["СПК(1)-3", "СПК(1)-4"])
        self.assertTrue(comps[0].text.startswith("способность применять методы машинного обучения"))

    def test_mirea_code_after_formulation(self):
        from app.parser import _tail_from_text
        text = ("общепрофессиональными компетенциями:\nСпособен применять фундаментальные знания в\n"
                "профессиональной деятельности (ОПК-1)\n- Применяет математические методы (ОПК-1.1)\n"
                "Способен применять методы машинного обучения для анализа данных (ПК- 2)")
        comps = _tail_from_text(text)
        self.assertEqual([c.code for c in comps], ["ОПК-1", "ПК-2"])
        self.assertTrue(comps[1].text.startswith("Способен применять методы машинного обучения"))
        comps = _tail_from_text("программа:\nпроизводственно-технологический\nОбрабатывает данные цифрового\n"
                                "следа пользователей (ПК-1) (Определена на основании стандарта)")
        self.assertEqual([(c.code, c.text) for c in comps], [("ПК-1", "Обрабатывает данные цифрового следа пользователей")])

    def test_mipt_alliance_codes_and_indicators(self):
        from app.parser import _drop_indicators, _from_rows
        comps, _ = _from_rows([[["Код и наименование компетенции", "Код и наименование индикатора достижения компетенции"],
                                ["ML-2 Способен применять методы машинного обучения", "ML-2.1 Различает типы задач"],
                                ["SS-1 Способен учитывать этику ИИ", "SS-1.1 Определяет риски"],
                                ["ПК-1 Способен ставить и решать задачи", "ПК-1.1 Способен находить информацию"],
                                ["", "ПК-1.2 Способен выдвигать гипотезы"]]])
        comps = _drop_indicators(comps, "")
        self.assertEqual([(c.code, c.kind) for c in comps], [("ML-2", "ПК"), ("SS-1", "УК"), ("ПК-1", "ПК")])
        from app.models import Competency
        kept = _drop_indicators([Competency("ПК-5", "ПК", "a"), Competency("ПК-5.7", "ПК", "b")], "З-ПК-5.7 Знать")
        self.assertEqual([c.code for c in kept], ["ПК-5", "ПК-5.7"])

    def test_spbu_composite_codes_and_ocr(self):
        from app.parser import _from_text
        text = ("OIIK-1 Способен применять фундаментальные знания.\n"
                "ПКП-З-ИИР-ОПК-З Способен использовать методы научных исследований в области ИИ.\n"
                "ПКА-SS-l Способен учитывать неопределенность.")
        codes = {c.code: c.kind for c in _from_text(text)}
        self.assertEqual(codes, {"ОПК-1": "ОПК", "ПКП-3": "ПК", "ПКА-SS-1": "ПК"})

    def test_range_is_not_composite_code(self):
        from app.parser import _codes_in
        self.assertEqual(_codes_in("УК-1–УК-3, ПК-2"), ["УК-1", "УК-3", "ПК-2"])


class TestAnalysis(unittest.TestCase):
    def test_k1_counts_only_pk(self):
        res = analyze(parse_files([SAMPLE]), load_reference(BMPK))
        pk = [r for r in res.competencies if r.code.startswith("ПК")]
        self.assertAlmostEqual(res.k1, round(100 * sum(r.is_ai for r in pk) / len(pk), 1))
        self.assertGreater(res.k1, 100 * sum(r.is_ai for r in res.competencies) / len(res.competencies))

    def test_control_reference_2021(self):
        res = analyze(parse_files([SAMPLE]), load_reference(MODEL_2021))
        self.assertEqual(res.conclusion, "соответствует")
        self.assertGreaterEqual(res.k2, 90)

    def test_sample_vs_bmpk(self):
        res = analyze(parse_files([SAMPLE]), load_reference(BMPK))
        pk6 = next(r for r in res.competencies if r.code == "ПК-6")
        self.assertTrue(pk6.is_ai)
        self.assertEqual(pk6.ref_code, "А-1")
        uk7 = next(r for r in res.competencies if r.code == "УК-7")
        self.assertFalse(uk7.is_ai)
        for value in (res.k1, res.k2, res.k):
            self.assertTrue(0 <= value <= 100)

    def test_program_without_ai(self):
        rows = [
            ("УК-1", "Способен осуществлять поиск, критический анализ и синтез информации", ["Философия"]),
            ("ОПК-1", "Способен применять естественнонаучные и общеинженерные знания", ["Физика", "Математический анализ"]),
            ("ОПК-2", "Способен разрабатывать алгоритмы и программы", ["Алгоритмизация и программирование"]),
            ("ПК-1", "Способен проектировать вычислительные сети", ["Сети и телекоммуникации"]),
            ("ПК-2", "Способен разрабатывать встраиваемые системы", ["Микропроцессорные системы"]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "opop_no_ai.docx"
            make_opop(rows, path)
            res = analyze(parse_files([path]), load_reference(BMPK))
        self.assertEqual(res.k1, 0)
        self.assertEqual(res.conclusion, "не соответствует")

    def test_manual_override(self):
        program = parse_files([SAMPLE])
        ref = load_reference(BMPK)
        base = analyze(program, ref)
        changed = analyze(program, ref, overrides={"ПК-1": True})
        self.assertGreater(changed.k1, base.k1)
        self.assertTrue(next(r for r in changed.competencies if r.code == "ПК-1").manual)

    def test_borderline_and_sensitivity(self):
        res = analyze(parse_files([SAMPLE]), load_reference(BMPK))
        self.assertFalse(res.borderline)
        near = analyze(parse_files([SAMPLE]), load_reference(BMPK), Settings(levels=(30, 70)))
        self.assertTrue(near.borderline)
        self.assertTrue(res.sensitivity[0]["current"])
        self.assertEqual(res.sensitivity[0]["k"], res.k)
        self.assertGreater(len(res.sensitivity), 3)

    def test_hybrid_uses_semantics_when_dictionary_silent(self):
        from unittest import mock
        program = parse_files([SAMPLE])
        ref = load_reference(BMPK)
        a1 = next(j for j, c in enumerate(ref.competencies) if c.code == "А-1")

        def fake_semantic(texts, reference, settings=None):
            scores = [[0.0] * len(reference.competencies) for _ in texts]
            if texts and texts[0] == program.competencies[0].text:
                scores[0][a1] = 0.9
            return scores, None

        with mock.patch("app.analysis.semantic_method", fake_semantic):
            res = analyze(program, ref, Settings(method="hybrid"))
        uk1 = res.competencies[0]
        self.assertTrue(uk1.is_ai)
        self.assertEqual(uk1.ref_code, "А-1")
        self.assertIn("смысловая близость", uk1.evidence[0])

    def test_disciplines_do_not_affect_score(self):
        with_disc = analyze(parse_files([SAMPLE]), load_reference(BMPK))
        program = parse_files([SAMPLE])
        for c in program.competencies:
            c.disciplines = []
        program.disciplines = []
        without = analyze(program, load_reference(BMPK))
        self.assertEqual((with_disc.k1, with_disc.k2, with_disc.k), (without.k1, without.k2, without.k))
        self.assertTrue(with_disc.ai_disciplines)
        self.assertEqual(without.ai_disciplines, [])
        self.assertAlmostEqual(without.k, 0.4 * without.k1 + 0.6 * without.k2, delta=0.1)

    def test_k2_by_areas(self):
        from app.analysis import area_coverage
        k2, rows = area_coverage({"МО": ["А-1", "А-15"], "ГО": ["А-7"], "Данные": ["Д-1", "Д-2"]}, {"А-15", "Д-2", "Д-1"})
        self.assertAlmostEqual(k2, 200 / 3)
        self.assertEqual([r["codes"] for r in rows], [["А-15"], [], ["Д-1", "Д-2"]])

    def test_k2_by_blocks(self):
        from app.analysis import block_coverage
        k2, rows = block_coverage({"А": [6, 12], "Д": [0, 5], "О": [5, 5]}, {"А": 0.5, "Д": 0.3, "О": 0.2})
        self.assertAlmostEqual(k2, 0.5 * 50 + 0.3 * 0 + 0.2 * 100)
        self.assertEqual([r["value"] for r in rows], [50.0, 0.0, 100.0])
        k2_equal, _ = block_coverage({"А": [6, 12], "Д": [0, 5]}, {})
        self.assertAlmostEqual(k2_equal, 25.0)

    def test_sample_block_profile(self):
        res = analyze(parse_files([SAMPLE]), load_reference(BMPK), Settings())
        self.assertEqual(res.k2_mode, "areas")
        areas = {b["block"]: b for b in res.k2_blocks}
        self.assertEqual(len(areas), 8)
        self.assertEqual(sum(b["total"] for b in areas.values()), 24)
        self.assertTrue(areas["Машинное обучение"]["covered"])
        self.assertAlmostEqual(res.k2, 100 * sum(1 for b in areas.values() if b["covered"]) / 8, delta=0.1)
        names = [p["profession"] for p in res.professions]
        self.assertEqual(set(names), {"Аналитик данных", "Инженер данных", "Технический аналитик в ИИ"})
        self.assertEqual(res.professions, sorted(res.professions, key=lambda p: (-p["similarity"], -p["value"])))

    def test_declared_only(self):
        from app.models import Competency, Program
        generic = [Competency("ПК-1", "ПК", "Способен проектировать программное обеспечение")]
        res = analyze(Program("ОПОП", generic, [], "Профиль: Искусственный интеллект и машинное обучение"),
                      load_reference(BMPK))
        self.assertEqual(res.k1, 0)
        self.assertTrue(res.declared_only)
        res = analyze(Program("ОПОП", generic, [], "Профиль: Программная инженерия"), load_reference(BMPK))
        self.assertFalse(res.declared_only)
        res = analyze(parse_files([SAMPLE]), load_reference(BMPK))
        self.assertFalse(res.declared_only)

    def test_profession_coverage(self):
        from app.analysis import profession_coverage
        rows = profession_coverage({"А-1", "Д-1"}, {"Аналитик": {"А-1": 2, "А-2": 2}, "Инженер": {"Д-1": 3, "А-1": 1}})
        self.assertEqual([(r["profession"], r["value"]) for r in rows], [("Инженер", 100.0), ("Аналитик", 50.0)])
        covered = {"А-1", "А-2", "А-3", "А-4"}
        rows = profession_coverage(covered, {"Узкая": {"А-1": 1}, "Широкая": {c: 2 for c in covered}})
        self.assertEqual(rows[0]["profession"], "Широкая")
        self.assertEqual(rows[1]["value"], 100.0)

    def test_weights(self):
        res = analyze(parse_files([SAMPLE]), load_reference(BMPK), Settings(weights=(1, 0)))
        self.assertEqual(res.k, res.k1)
        res = analyze(parse_files([SAMPLE]), load_reference(BMPK), Settings(weights=(0, 1)))
        self.assertEqual(res.k, res.k2)
        self.assertEqual(Settings().weights, (0.4, 0.6))


if __name__ == "__main__":
    unittest.main()
