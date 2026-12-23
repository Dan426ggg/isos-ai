import io
import json
import tempfile
import unittest
from pathlib import Path

from app.web import create_app

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data/samples/ОПОП_09.03.01_СИИ_бакалавриат.docx"


class WebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(instance_path=self.tmp.name, testing=True)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def register_login(self, login="admin", password="secret1", client=None):
        c = client or self.client
        c.post("/register", data={"login": login, "password": password})
        return c.post("/login", data={"login": login, "password": password})

    def upload_sample(self, client=None):
        c = client or self.client
        with open(SAMPLE, "rb") as f:
            r = c.post("/upload", data={"reference_id": 1, "title": "СИИ", "files": (f, "opop.docx")},
                       content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        return int(r.headers["Location"].split("/")[2])

    def test_upload_shows_result_at_once(self):
        self.register_login()
        with open(SAMPLE, "rb") as f:
            r = self.client.post("/upload", data={"reference_id": 1, "files": (f, "opop.docx")}, content_type="multipart/form-data")
        self.assertTrue(r.headers["Location"].rstrip("/").split("/")[-1].isdigit())
        page = self.client.get(r.headers["Location"]).get_data(as_text=True)
        self.assertIn("Программа <b class=\"yes\">соответствует</b>", page)
        self.assertIn("Исправить распознанные данные", page)

    def test_requires_login(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

    def test_first_user_is_admin(self):
        self.register_login()
        self.assertEqual(self.client.get("/admin/settings").status_code, 200)
        other = self.app.test_client()
        self.register_login("user1", "secret2", other)
        self.assertEqual(other.get("/admin/settings").status_code, 403)

    def test_full_scenario(self):
        self.register_login()
        aid = self.upload_sample()
        page = self.client.get(f"/analysis/{aid}/review").get_data(as_text=True)
        self.assertIn("Компетенции, 33", page)
        r = self.client.post(f"/analysis/{aid}/review", data={"action": "run", "reference_id": 1})
        self.assertEqual(r.status_code, 302)
        page = self.client.get(f"/analysis/{aid}").get_data(as_text=True)
        self.assertIn("Программа <b class=\"yes\">соответствует</b>", page)
        self.assertIn("K1</b> профильность", page)
        self.assertIn("K2</b> полнота", page)
        self.assertIn("Покрытие эталона по направлениям", page)
        result = self.client.get(f"/api/analyses/{aid}").get_json()["result"]
        for key in ("k1", "k2"):
            self.assertIn(f'<span class="kpi-val">{result[key]:.1f}%</span>', page)
        self.assertIn("Машинное обучение", page)
        before = self.client.get("/").get_data(as_text=True)
        self.client.post(f"/analysis/{aid}/toggle/ПК-1")
        page = self.client.get(f"/analysis/{aid}").get_data(as_text=True)
        self.assertIn("вручную", page)
        self.assertNotEqual(before, self.client.get("/").get_data(as_text=True))

    def test_pdf_report(self):
        self.register_login()
        aid = self.upload_sample()
        self.client.post(f"/analysis/{aid}/review", data={"action": "run", "reference_id": 1})
        r = self.client.get(f"/analysis/{aid}/report.pdf")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "application/pdf")
        self.assertTrue(r.data.startswith(b"%PDF"))

    def test_edit_discipline_links(self):
        self.register_login()
        aid = self.upload_sample()
        page = self.client.get(f"/analysis/{aid}/review").get_data(as_text=True)
        self.assertIn("Формирующие дисциплины", page)
        self.client.post(f"/analysis/{aid}/review", data={"action": "save", "reference_id": 1, "disc_form": "1", "disc_0": "Новая дисциплина"})
        with self.app.app_context():
            from app import db as dbm
            data = json.loads(dbm.get_db().execute("SELECT program_json FROM analyses WHERE id = ?", (aid,)).fetchone()[0])
        uk1 = data["competencies"][0]
        self.assertEqual(uk1["disciplines"], ["Новая дисциплина"])
        self.assertIn("Новая дисциплина", [d["name"] for d in data["disciplines"]])

    def test_api(self):
        self.assertEqual(self.client.get("/api/analyses").status_code, 401)
        self.register_login()
        aid = self.upload_sample()
        r = self.client.get(f"/api/analyses/{aid}").get_json()
        self.assertEqual(r["status"], "done")
        self.client.post(f"/analysis/{aid}/review", data={"action": "run", "reference_id": 1})
        lst = self.client.get("/api/analyses").get_json()
        self.assertEqual(lst[0]["id"], aid)
        self.assertEqual(lst[0]["conclusion"], "соответствует")
        r = self.client.get(f"/api/analyses/{aid}").get_json()
        self.assertEqual(r["status"], "done")
        self.assertEqual(len(r["result"]["competencies"]), 33)
        self.assertEqual(len(self.client.get("/api/references").get_json()), 1)
        other = self.app.test_client()
        self.register_login("user1", "secret2", other)
        self.assertEqual(other.get(f"/api/analyses/{aid}").status_code, 403)
        self.assertEqual(other.get("/api/analyses/999").status_code, 404)

    def test_wrong_file_format(self):
        self.register_login()
        r = self.client.post("/upload", data={"files": (io.BytesIO(b"text"), "opop.txt")},
                             content_type="multipart/form-data")
        self.assertIn("допустимы только форматы DOCX и PDF", r.get_data(as_text=True))

    def test_other_user_cannot_see_analysis(self):
        self.register_login()
        aid = self.upload_sample()
        other = self.app.test_client()
        self.register_login("user1", "secret2", other)
        self.assertEqual(other.get(f"/analysis/{aid}/review").status_code, 403)

    def test_settings_validation(self):
        self.register_login()
        r = self.client.post("/admin/settings", data={"method": "dictionary", "threshold": "0.6",
                                                     "w1": "0.5", "w2": "0.6", "l1": "30", "l2": "60"},
                             follow_redirects=True)
        self.assertIn("сумма равна 1", r.get_data(as_text=True))

    def test_delete_reference_keeps_results(self):
        self.register_login()
        aid = self.upload_sample()
        self.client.post(f"/analysis/{aid}/review", data={"action": "run", "reference_id": 1})
        self.client.post("/admin/references/1/delete")
        page = self.client.get(f"/analysis/{aid}").get_data(as_text=True)
        self.assertIn("K1", page)

    def test_terms_dictionary(self):
        self.register_login()
        self.client.post("/admin/terms", data={"term": "физическ подготовленност"})
        aid = self.upload_sample()
        self.client.post(f"/analysis/{aid}/review", data={"action": "run", "reference_id": 1})
        page = self.client.get(f"/analysis/{aid}").get_data(as_text=True)
        self.assertIn("словарь: физическ подготовленност", page)


    def test_require_existing_reference(self):
        self.register_login()
        for ref in (None, 9999):
            with open(SAMPLE, "rb") as f:
                form = {"files": (f, "opop.docx")}
                if ref is not None:
                    form["reference_id"] = ref
                response = self.client.post("/upload", data=form)
                self.assertIn("Выберите эталонную модель", response.get_data(as_text=True))
        self.assertEqual(self.client.get("/api/analyses").get_json(), [])

    def test_result_settings_preserved(self):
        from app import db
        self.register_login()
        aid = self.upload_sample()
        with self.app.app_context():
            db.save_settings("dictionary", 0.6, (1, 0), (10, 80))
        result = self.client.get(f"/api/analyses/{aid}").get_json()["result"]
        self.assertEqual(result["settings"]["weights"], [0.4, 0.6])
        self.assertEqual(result["settings"]["levels"], [30, 60])
        page = self.client.get(f"/analysis/{aid}").get_data(as_text=True)
        for c in result["competencies"]:
            self.assertIn(f"Близость {c['score']:.3f}", page)
        self.assertEqual(self.client.get(f"/analysis/{aid}/report.pdf").mimetype, "application/pdf")

    def test_review_changed_data_requires_new_result(self):
        self.register_login()
        aid = self.upload_sample()
        self.client.post(f"/analysis/{aid}/review", data={"action": "save", "reference_id": 1,
                                                        "text_0": "Исправленная формулировка"})
        self.assertEqual(self.client.get(f"/api/analyses/{aid}").get_json()["status"], "not_run")
        self.assertIsNone(self.client.get("/api/analyses").get_json()[0]["k"])
        self.assertEqual(self.client.get(f"/analysis/{aid}/report.pdf").status_code, 302)
        self.client.post(f"/analysis/{aid}/review", data={"action": "run", "reference_id": 1})
        self.assertEqual(self.client.get(f"/api/analyses/{aid}").get_json()["result"]["competencies"][0]["text"],
                         "Исправленная формулировка")

    def test_invalid_changes_leave_result_intact(self):
        self.register_login()
        aid = self.upload_sample()
        uri = f"/api/analyses/{aid}"
        original = self.client.get(uri).get_json()
        for form in ({"new_code": "ПК-X", "new_text": "Текст"}, {"reference_id": 9999},
                     {f"del_{i}": 1 for i in range(33)}):
            self.client.post(f"/analysis/{aid}/review", data={"reference_id": 1, "action": "run", **form})
            self.assertEqual(original, self.client.get(uri).get_json())

    def test_report_range_control(self):
        from app import db
        self.register_login()
        aid = self.upload_sample()
        with self.app.app_context():
            con = db.get_db()
            row = con.execute("SELECT result_json FROM analyses WHERE id=?", (aid,)).fetchone()
            result = json.loads(row[0])
            result["k1"] = 101
            con.execute("UPDATE analyses SET result_json=? WHERE id=?", (db.dumps(result), aid))
            con.commit()
        response = self.client.get(f"/analysis/{aid}/report.pdf", follow_redirects=True)
        self.assertIn("Отчет не сформирован", response.get_data(as_text=True))

    def test_model_unavailable(self):
        from app.semantic import ModelUnavailable
        from unittest.mock import patch
        self.register_login()
        with patch("app.semantic._model", side_effect=ModelUnavailable()):
            aid = self.upload_sample()
        result = self.client.get(f"/api/analyses/{aid}").get_json()["result"]
        self.assertEqual(result["method"], "dictionary")

    def test_custom_reference_title_and_selection(self):
        self.register_login()
        data = "код;наименование\nA1;Анализ данных\n".encode("utf-8")
        self.client.post("/admin/references", data={"file": (io.BytesIO(data), "a.csv"),
                                                   "title": "Проверка названия", "source": "Кафедра"})
        aid = self.upload_sample()
        self.client.post(f"/analysis/{aid}/review", data={"action": "run", "reference_id": 2})
        result = self.client.get(f"/api/analyses/{aid}").get_json()["result"]
        self.assertEqual(result["reference_title"], "Проверка названия")
        self.assertIn('value="2" selected', self.client.get(f"/analysis/{aid}/review").get_data(as_text=True))

    def test_invalid_reference_levels_and_duplicates(self):
        self.register_login()
        for tail in ("A;Данные;3.5", "A;Данные;-1", "A;Данные;4", "A;Данные;1\nA;Текст;2"):
            data = ("код;наименование;уровень: аналитик\n" + tail + "\n").encode("utf-8")
            self.client.post("/admin/references", data={"file": (io.BytesIO(data), "a.csv"),
                                                       "title": "Тест", "source": "Кафедра"})
            self.assertEqual(len(self.client.get("/api/references").get_json()), 1)
