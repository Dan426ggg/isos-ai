import functools
import json
import math
import os
import re
import secrets
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file, session,
                   url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from app import db as dbm
from app.analysis import Settings, analyze, METHOD_NAMES as METHODS
from app.models import program_from_dict, program_to_dict
from app.parser import ParseError, parse_files
from app.references import ReferenceError_, load_reference, LOADERS
from app.report import build_report
from app.semantic import ModelUnavailable

ROOT = Path(__file__).resolve().parent.parent
MAX_FILES = 10
MAX_FILE_MB = 20


def semantic_available() -> bool:
    try:
        import sentence_transformers
        return True
    except Exception:
        return False


def gauge(k: float, levels: tuple[float, float], r: float = 90, cx: float = 110, cy: float = 104) -> dict:
    def point(v, radius=r):
        a = math.pi - math.pi * max(0.0, min(100.0, v)) / 100
        return cx + radius * math.cos(a), cy - radius * math.sin(a)

    def arc(v1, v2):
        x1, y1 = point(v1)
        x2, y2 = point(v2)
        return f"M {x1:.1f} {y1:.1f} A {r} {r} 0 0 1 {x2:.1f} {y2:.1f}"

    nx, ny = point(k, r - 18)
    ticks = []
    for v in (0, levels[0], levels[1], 100):
        tx, ty = point(v, r + 16)
        ticks.append({"x": round(tx, 1), "y": round(ty + 4, 1), "label": int(v)})
    return {"no": arc(0, levels[0]), "part": arc(levels[0], levels[1]), "yes": arc(levels[1], 100),
            "value": arc(0, k) if k > 0 else "", "nx": round(nx, 1), "ny": round(ny, 1),
            "cx": cx, "cy": cy, "ticks": ticks}


def create_app(instance_path: str | None = None, testing: bool = False) -> Flask:
    app = Flask(__name__, instance_path=instance_path or str(ROOT / "instance"))
    os.makedirs(app.instance_path, exist_ok=True)
    key_file = Path(app.instance_path) / "secret.key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
    app.config.update(
        SECRET_KEY=key_file.read_text().strip(),
        DATABASE=str(Path(app.instance_path) / "isos_ai.db"),
        REF_DIR=str(Path(app.instance_path) / "references"),
        MAX_CONTENT_LENGTH=(MAX_FILES * MAX_FILE_MB + 1) * 1024 * 1024,
        TESTING=testing,
    )
    os.makedirs(app.config["REF_DIR"], exist_ok=True)
    app.json.ensure_ascii = False
    app.teardown_appcontext(dbm.close_db)

    with app.app_context():
        defaults = []
        for name, source in (("bmpk_2024.xlsx", "Альянс в сфере ИИ"),):
            src = ROOT / "data" / "references" / name
            dst = Path(app.config["REF_DIR"]) / name
            if src.exists() and (not dst.exists() or src.read_bytes() != dst.read_bytes()):
                shutil.copy(src, dst)
            if dst.exists():
                ref = load_reference(dst)
                defaults.append((ref.title, source, dst, len(ref.competencies)))
        dbm.init_db(defaults)

    register_routes(app)
    return app


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @functools.wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def api_login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return jsonify(error="Требуется вход в систему"), 401
        return view(*args, **kwargs)
    return wrapped


def own_analysis(analysis_id: int):
    row = dbm.get_db().execute("SELECT * FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
    if row is None:
        abort(404)
    if row["user_id"] != g.user["id"]:
        abort(403)
    return row


def run_analysis(analysis_id: int):
    db = dbm.get_db()
    row = db.execute("SELECT * FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
    if not row["ref_path"] or not Path(row["ref_path"]).exists():
        raise ReferenceError_("Эталонная модель, использованная в анализе, удалена. Выберите другую модель.")
    program = program_from_dict(json.loads(row["program_json"]))
    if not program.competencies:
        raise ParseError("Перечень компетенций пуст – анализ невозможен.")
    reference = load_reference(row["ref_path"])
    reference.title = row["ref_title"]
    s = dbm.get_settings()
    requested = s["method"]
    if s["method"] in ("semantic", "hybrid") and not semantic_available():
        s["method"] = "dictionary"
    settings = Settings(method=s["method"], threshold=s["threshold"], weights=s["weights"], levels=s["levels"],
                        hybrid_threshold=s["hybrid_threshold"])
    try:
        res = analyze(program, reference, settings, overrides=json.loads(row["overrides"]),
                      extra_terms=dbm.get_terms())
    except ModelUnavailable:
        settings.method = s["method"] = "dictionary"
        res = analyze(program, reference, settings, overrides=json.loads(row["overrides"]),
                      extra_terms=dbm.get_terms())
    if requested != settings.method:
        flash("Языковая модель недоступна. Анализ выполнен словарным методом.", "error")
    stored = asdict(res)
    stored["settings"] = s
    stored["basis"] = "ПК" if any(c.kind == "ПК" for c in program.competencies) else "все компетенции"
    for v in (res.k1, res.k2, res.k):
        if not 0 <= v <= 100:
            raise ValueError("Показатели вне допустимого диапазона 0–100 %.")
    db.execute("UPDATE analyses SET result_json = ?, k = ?, conclusion = ? WHERE id = ?",
               (dbm.dumps(stored), res.k, res.conclusion, analysis_id))
    db.commit()


def apply_review_form(data: dict, form) -> None:
    old = {d["name"]: d for d in data["disciplines"]}
    removed = set()
    if form.get("disc_form"):
        for i, d in enumerate(data["disciplines"]):
            if form.get(f"ddel_{i}"):
                removed.add(d["name"])
            d["is_profile"] = bool(form.get(f"prof_{i}"))
            try:
                credits = float(str(form.get(f"cr_{i}", d["credits"])).replace(",", "."))
                d["credits"] = credits if 0 < credits <= 60 else d["credits"]
            except ValueError:
                pass

    comps = []
    for i, c in enumerate(data["competencies"]):
        if form.get(f"del_{i}"):
            continue
        c["text"] = form.get(f"text_{i}", c["text"]).strip() or c["text"]
        if f"disc_{i}" in form:
            names = []
            for line in form.get(f"disc_{i}", "").splitlines():
                name = " ".join(line.split())
                if name and name not in names:
                    names.append(name)
            c["disciplines"] = names
        c["disciplines"] = [n for n in c["disciplines"] if n not in removed]
        comps.append(c)
    new_code = form.get("new_code", "").strip().upper().replace(" ", "")
    new_text = form.get("new_text", "").strip()
    if bool(new_code) != bool(new_text):
        raise ParseError("Заполните код и формулировку новой компетенции.")
    if new_code and new_text:
        kind = new_code.split("-")[0]
        if not re.fullmatch(r"(УК|ОПК|ПК)-[1-9][0-9]*", new_code) or any(c["code"] == new_code for c in comps):
            raise ParseError("Код новой компетенции должен иметь вид УК-N, ОПК-N или ПК-N и не повторяться.")
        else:
            comps.append({"code": new_code, "kind": kind, "text": new_text, "disciplines": []})
    data["competencies"] = comps

    disciplines = [d for name, d in old.items() if name not in removed]
    for c in comps:
        for name in c["disciplines"]:
            if any(d["name"] == name for d in disciplines):
                continue
            d = old.get(name) or {"name": name, "credits": 1.0, "is_profile": False}
            disciplines.append(d)
    for d in disciplines:
        if d["name"] not in old:
            d["is_profile"] = any(d["name"] in c["disciplines"] for c in comps if c["kind"] in ("ОПК", "ПК"))
    data["disciplines"] = disciplines


def register_routes(app: Flask):

    @app.before_request
    def load_user():
        uid = session.get("user_id")
        g.user = None
        if uid is not None:
            g.user = dbm.get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

    @app.errorhandler(413)
    def too_large(_e):
        flash(f"Слишком большой объем файлов (не более {MAX_FILE_MB} МБ на файл).", "error")
        return redirect(url_for("upload"))


    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            login_ = request.form.get("login", "").strip()
            password = request.form.get("password", "")
            if not 3 <= len(login_) <= 30:
                flash("Логин должен содержать от 3 до 30 символов.", "error")
            elif len(password) < 6:
                flash("Пароль должен содержать не менее 6 символов.", "error")
            else:
                db = dbm.get_db()
                if db.execute("SELECT 1 FROM users WHERE login = ?", (login_,)).fetchone():
                    flash("Пользователь с таким логином уже существует.", "error")
                else:
                    role = "admin" if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0 else "user"
                    db.execute("INSERT INTO users(login, password_hash, role) VALUES (?, ?, ?)",
                               (login_, generate_password_hash(password), role))
                    db.commit()
                    flash("Регистрация выполнена. Войдите в систему.", "ok")
                    return redirect(url_for("login"))
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = dbm.get_db().execute("SELECT * FROM users WHERE login = ?",
                                        (request.form.get("login", "").strip(),)).fetchone()
            if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
                session.clear()
                session["user_id"] = user["id"]
                nxt = request.args.get("next", "")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("index"))
            flash("Неверный логин или пароль.", "error")
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))


    @app.route("/")
    @login_required
    def index():
        rows = dbm.get_db().execute(
            "SELECT id, title, created_at, ref_title, k, conclusion FROM analyses "
            "WHERE user_id = ? ORDER BY id DESC", (g.user["id"],)).fetchall()
        return render_template("index.html", analyses=rows)

    @app.route("/upload", methods=["GET", "POST"])
    @login_required
    def upload():
        db = dbm.get_db()
        refs = db.execute("SELECT * FROM ref_models ORDER BY is_default DESC, id").fetchall()
        if request.method == "POST":
            files = [f for f in request.files.getlist("files") if f and f.filename]
            title = request.form.get("title", "").strip()
            error = None
            if not files:
                error = "Выберите хотя бы один файл ОПОП."
            elif len(files) > MAX_FILES:
                error = f"Можно загрузить не более {MAX_FILES} файлов."
            if error is None:
                with tempfile.TemporaryDirectory() as tmp:
                    paths = []
                    for i, f in enumerate(files):
                        ext = Path(f.filename).suffix.lower()
                        if ext not in (".docx", ".pdf"):
                            error = f"Файл «{f.filename}»: допустимы только форматы DOCX и PDF."
                            break
                        p = Path(tmp) / f"file_{i}{ext}"
                        f.save(p)
                        if p.stat().st_size > MAX_FILE_MB * 1024 * 1024:
                            error = f"Файл «{f.filename}» больше {MAX_FILE_MB} МБ."
                            break
                        paths.append(p)
                    if error is None:
                        try:
                            program = parse_files(paths, title or Path(files[0].filename).stem)
                        except ParseError as e:
                            error = str(e)
                        except Exception:
                            error = "Не удалось разобрать документ. Проверьте, что файл не поврежден."
            ref = db.execute("SELECT * FROM ref_models WHERE id = ?",
                             (request.form.get("reference_id", type=int),)).fetchone()
            if error is None and ref is None:
                error = "Выберите эталонную модель компетенций." if refs else "Нет ни одной эталонной модели. Обратитесь к администратору."
            if error:
                flash(error, "error")
                return render_template("upload.html", refs=refs)
            cur = db.execute("INSERT INTO analyses(user_id, title, created_at, program_json, ref_title, ref_path) "
                             "VALUES (?, ?, ?, ?, ?, ?)",
                             (g.user["id"], program.title, dbm.now(), dbm.dumps(program_to_dict(program)),
                              ref["title"], ref["path"]))
            db.commit()
            try:
                run_analysis(cur.lastrowid)
            except (ParseError, ReferenceError_, ValueError) as e:
                flash(str(e), "error")
                return redirect(url_for("review", analysis_id=cur.lastrowid))
            return redirect(url_for("result", analysis_id=cur.lastrowid))
        return render_template("upload.html", refs=refs)

    @app.route("/analysis/<int:analysis_id>/review", methods=["GET", "POST"])
    @login_required
    def review(analysis_id):
        row = own_analysis(analysis_id)
        db = dbm.get_db()
        data = json.loads(row["program_json"])
        refs = db.execute("SELECT * FROM ref_models ORDER BY is_default DESC, id").fetchall()
        if request.method == "POST":
            try:
                apply_review_form(data, request.form)
                if not data["competencies"]:
                    raise ParseError("Перечень компетенций пуст – анализ невозможен.")
                ref = db.execute("SELECT * FROM ref_models WHERE id = ?",
                                 (request.form.get("reference_id", type=int),)).fetchone()
                if not ref:
                    raise ReferenceError_("Выберите эталонную модель компетенций.")
                rerun = request.form.get("action") == "run"
                changed = data != json.loads(row["program_json"]) or row["ref_path"] != ref["path"]
                if changed or rerun:
                    db.execute("UPDATE analyses SET program_json = ?, ref_title = ?, ref_path = ?, "
                               "overrides = '{}', result_json = NULL, k = NULL, conclusion = NULL WHERE id = ?",
                               (dbm.dumps(data), ref["title"], ref["path"], analysis_id))
                if rerun:
                    run_analysis(analysis_id)
                    return redirect(url_for("result", analysis_id=analysis_id))
                db.commit()
            except (ParseError, ReferenceError_, ValueError) as e:
                db.rollback()
                flash(str(e), "error")
                return redirect(url_for("review", analysis_id=analysis_id))
            flash("Изменения сохранены. Для получения новых результатов запустите анализ." if changed
                  else "Изменения сохранены.", "ok")
            return redirect(url_for("review", analysis_id=analysis_id))
        return render_template("review.html", a=row, data=data, refs=refs)

    @app.route("/analysis/<int:analysis_id>")
    @login_required
    def result(analysis_id):
        row = own_analysis(analysis_id)
        if not row["result_json"]:
            return redirect(url_for("review", analysis_id=analysis_id))
        res = json.loads(row["result_json"])
        if "k2_blocks" not in res:
            run_analysis(analysis_id)
            res = json.loads(own_analysis(analysis_id)["result_json"])
        settings = res.get("settings") or dbm.get_settings()
        return render_template("result.html", a=row, r=res, methods=METHODS, settings=settings,
                               gauge=gauge(res["k"], settings["levels"]))

    @app.route("/analysis/<int:analysis_id>/report.pdf")
    @login_required
    def report(analysis_id):
        row = own_analysis(analysis_id)
        if not row["result_json"]:
            flash("Сначала запустите анализ.", "error")
            return redirect(url_for("review", analysis_id=analysis_id))
        if "k2_blocks" not in json.loads(row["result_json"]):
            run_analysis(analysis_id)
            row = own_analysis(analysis_id)
        res = json.loads(row["result_json"])
        if any(not isinstance(res.get(k), (int, float)) or not 0 <= res[k] <= 100 for k in ("k1", "k2", "k")):
            flash("Показатели вне допустимого диапазона 0–100 %. Отчет не сформирован.", "error")
            return redirect(url_for("review", analysis_id=analysis_id))
        pdf = build_report(dict(row), res, res.get("settings") or dbm.get_settings(), g.user["login"])
        import io
        return send_file(io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True,
                         download_name=f"ISOS-AI_otchet_{analysis_id}.pdf")

    @app.route("/analysis/<int:analysis_id>/toggle/<code>", methods=["POST"])
    @login_required
    def toggle(analysis_id, code):
        row = own_analysis(analysis_id)
        if not row["result_json"]:
            return redirect(url_for("review", analysis_id=analysis_id))
        res = json.loads(row["result_json"])
        current = next((c["is_ai"] for c in res["competencies"] if c["code"] == code), None)
        if current is None:
            abort(404)
        overrides = json.loads(row["overrides"])
        overrides[code] = not current
        db = dbm.get_db()
        db.execute("UPDATE analyses SET overrides = ? WHERE id = ?", (dbm.dumps(overrides), analysis_id))
        try:
            run_analysis(analysis_id)
        except (ParseError, ReferenceError_, ValueError) as e:
            db.rollback()
            flash(str(e), "error")
        return redirect(url_for("result", analysis_id=analysis_id) + f"#c-{code}")

    @app.route("/analysis/<int:analysis_id>/delete", methods=["POST"])
    @login_required
    def delete_analysis(analysis_id):
        own_analysis(analysis_id)
        db = dbm.get_db()
        db.execute("DELETE FROM analyses WHERE id = ?", (analysis_id,))
        db.commit()
        flash("Анализ удален.", "ok")
        return redirect(url_for("index"))

    @app.route("/help")
    def help_page():
        return render_template("help.html")


    @app.route("/api/analyses")
    @api_login_required
    def api_analyses():
        rows = dbm.get_db().execute(
            "SELECT id, title, created_at, ref_title, k, conclusion FROM analyses "
            "WHERE user_id = ? ORDER BY id DESC", (g.user["id"],)).fetchall()
        return jsonify([{"id": r["id"], "title": r["title"], "created_at": r["created_at"],
                         "reference": r["ref_title"], "k": r["k"], "conclusion": r["conclusion"],
                         "url": url_for("api_analysis", analysis_id=r["id"])} for r in rows])

    @app.route("/api/analyses/<int:analysis_id>")
    @api_login_required
    def api_analysis(analysis_id):
        row = dbm.get_db().execute("SELECT * FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
        if row is None:
            return jsonify(error="Анализ не найден"), 404
        if row["user_id"] != g.user["id"]:
            return jsonify(error="Нет доступа к анализу другого пользователя"), 403
        result = json.loads(row["result_json"]) if row["result_json"] else None
        return jsonify({"id": row["id"], "title": row["title"], "created_at": row["created_at"],
                        "status": "done" if result else "not_run", "result": result})

    @app.route("/api/references")
    @api_login_required
    def api_references():
        rows = dbm.get_db().execute("SELECT * FROM ref_models ORDER BY id").fetchall()
        return jsonify([{"id": r["id"], "title": r["title"], "source": r["source"],
                         "competencies": r["n_comp"], "default": bool(r["is_default"])} for r in rows])


    @app.route("/admin/references", methods=["GET", "POST"])
    @admin_required
    def admin_references():
        db = dbm.get_db()
        if request.method == "POST":
            f = request.files.get("file")
            title = request.form.get("title", "").strip()
            source = request.form.get("source", "").strip()
            if not f or not f.filename:
                flash("Выберите файл эталона.", "error")
            elif Path(f.filename).suffix.lower() not in LOADERS:
                flash("Эталон загружается в формате XLSX или CSV.", "error")
            elif not title or not source:
                flash("Укажите наименование модели и организацию-источник.", "error")
            else:
                ext = Path(f.filename).suffix.lower()
                path = Path(app.config["REF_DIR"]) / f"ref_{secrets.token_hex(6)}{ext}"
                f.save(path)
                try:
                    ref = load_reference(path)
                except Exception as e:
                    path.unlink(missing_ok=True)
                    flash(f"Файл эталона не принят: {e}", "error")
                else:
                    db.execute("INSERT INTO ref_models(title, source, path, n_comp, created_at) "
                               "VALUES (?, ?, ?, ?, ?)", (title, source, str(path), len(ref.competencies), dbm.now()))
                    db.commit()
                    flash(f"Эталон загружен: {len(ref.competencies)} компетенций.", "ok")
            return redirect(url_for("admin_references"))
        refs = db.execute("SELECT * FROM ref_models ORDER BY id").fetchall()
        return render_template("admin_references.html", refs=refs, formats=", ".join(LOADERS))

    @app.route("/admin/references/<int:ref_id>")
    @admin_required
    def admin_reference_view(ref_id):
        row = dbm.get_db().execute("SELECT * FROM ref_models WHERE id = ?", (ref_id,)).fetchone()
        if row is None:
            abort(404)
        ref = load_reference(row["path"])
        return render_template("admin_reference_view.html", row=row, ref=ref)

    @app.route("/admin/references/<int:ref_id>/delete", methods=["POST"])
    @admin_required
    def admin_reference_delete(ref_id):
        db = dbm.get_db()
        row = db.execute("SELECT * FROM ref_models WHERE id = ?", (ref_id,)).fetchone()
        if row is None:
            abort(404)
        if db.execute("SELECT COUNT(*) FROM ref_models").fetchone()[0] <= 1:
            flash("Нельзя удалить единственную эталонную модель.", "error")
            return redirect(url_for("admin_references"))
        db.execute("DELETE FROM ref_models WHERE id = ?", (ref_id,))
        db.commit()
        Path(row["path"]).unlink(missing_ok=True)
        flash("Эталон удален. Результаты выполненных анализов сохранены.", "ok")
        return redirect(url_for("admin_references"))

    @app.route("/admin/terms", methods=["GET", "POST"])
    @admin_required
    def admin_terms():
        db = dbm.get_db()
        if request.method == "POST":
            term = " ".join(request.form.get("term", "").lower().replace("ё", "е").split())
            if len(term) < 2:
                flash("Термин должен содержать не менее 2 символов.", "error")
            elif db.execute("SELECT 1 FROM terms WHERE term = ?", (term,)).fetchone():
                flash("Такой термин уже есть в словаре.", "error")
            else:
                db.execute("INSERT INTO terms(term) VALUES (?)", (term,))
                db.commit()
                flash("Термин добавлен.", "ok")
            return redirect(url_for("admin_terms"))
        rows = db.execute("SELECT * FROM terms ORDER BY term").fetchall()
        return render_template("admin_terms.html", terms=rows)

    @app.route("/admin/terms/<int:term_id>/edit", methods=["POST"])
    @admin_required
    def admin_term_edit(term_id):
        term = " ".join(request.form.get("term", "").lower().replace("ё", "е").split())
        db = dbm.get_db()
        if len(term) < 2:
            flash("Термин должен содержать не менее 2 символов.", "error")
        elif db.execute("SELECT 1 FROM terms WHERE term = ? AND id <> ?", (term, term_id)).fetchone():
            flash("Такой термин уже есть в словаре.", "error")
        else:
            db.execute("UPDATE terms SET term = ? WHERE id = ?", (term, term_id))
            db.commit()
            flash("Термин изменен.", "ok")
        return redirect(url_for("admin_terms"))

    @app.route("/admin/terms/<int:term_id>/delete", methods=["POST"])
    @admin_required
    def admin_term_delete(term_id):
        db = dbm.get_db()
        db.execute("DELETE FROM terms WHERE id = ?", (term_id,))
        db.commit()
        flash("Термин удален.", "ok")
        return redirect(url_for("admin_terms"))

    @app.route("/admin/settings", methods=["GET", "POST"])
    @admin_required
    def admin_settings():
        if request.method == "POST":
            f = request.form
            try:
                method = f.get("method", "dictionary")
                if method not in METHODS:
                    raise ValueError("Неизвестный метод сопоставления.")
                if method in ("semantic", "hybrid") and not semantic_available():
                    raise ValueError("Метод недоступен: не установлен пакет sentence-transformers.")
                threshold = float(f.get("threshold", "").replace(",", "."))
                hybrid_threshold = float(f.get("hybrid_threshold", "0.7").replace(",", "."))
                weights = tuple(float(f.get(k, "").replace(",", ".")) for k in ("w1", "w2"))
                levels = tuple(float(f.get(k, "").replace(",", ".")) for k in ("l1", "l2"))
                if not 0 < threshold <= 1 or not 0 < hybrid_threshold <= 1:
                    raise ValueError("Порог близости должен быть в диапазоне от 0 до 1.")
                if any(not math.isfinite(w) or w < 0 for w in weights) or abs(sum(weights) - 1) > 1e-6:
                    raise ValueError("Весовые коэффициенты должны быть неотрицательными, их сумма равна 1.")
                if not 0 <= levels[0] < levels[1] <= 100:
                    raise ValueError("Пороги уровней: 0 ≤ нижний < верхний ≤ 100.")
            except ValueError as e:
                msg = str(e)
                flash(msg if msg and not msg.startswith("could not convert") else "Введите числовые значения.",
                      "error")
            else:
                dbm.save_settings(method, threshold, weights, levels, hybrid_threshold)
                flash("Параметры анализа сохранены. Они применяются к новым анализам и пересчетам.", "ok")
            return redirect(url_for("admin_settings"))
        return render_template("admin_settings.html", s=dbm.get_settings(), methods=METHODS,
                               semantic_ok=semantic_available())
