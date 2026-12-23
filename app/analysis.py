import re
from dataclasses import dataclass, field

from app.models import Program, Reference, RefCompetency
from app.text import found_keywords, normalize


@dataclass
class Settings:
    method: str = "dictionary"
    threshold: float = 0.6
    weights: tuple[float, float] = (0.4, 0.6)
    levels: tuple[float, float] = (30.0, 60.0)
    hybrid_threshold: float = 0.7
    margin: float = 5.0


@dataclass
class CompetencyResult:
    code: str
    text: str
    is_ai: bool
    score: float
    ref_code: str | None
    ref_name: str | None
    evidence: list[str] = field(default_factory=list)
    manual: bool = False


@dataclass
class AnalysisResult:
    program_title: str
    reference_title: str
    method: str
    competencies: list[CompetencyResult]
    k1: float
    k2: float
    k: float
    conclusion: str
    ai_disciplines: list[str]
    non_ai_profile_disciplines: list[str]
    uncovered_reference: list[str]
    borderline: bool = False
    sensitivity: list[dict] = field(default_factory=list)
    k2_blocks: list[dict] = field(default_factory=list)
    k2_mode: str = "blocks"
    professions: list[dict] = field(default_factory=list)
    declared_only: bool = False


def _dictionary_score(text_norm: str, ref: RefCompetency) -> tuple[float, list[str]]:
    hits = found_keywords(text_norm, ref.keywords)
    if not hits:
        return 0.0, []
    if ref.auto_keywords:
        return len(hits) / len(ref.keywords), hits
    return 1.0, hits


def dictionary_scores(texts: list[str], reference: Reference, settings=None):
    scores, evidence = [], []
    for t in texts:
        norm = normalize(t)
        row_s, row_e = [], []
        for ref in reference.competencies:
            s, hits = _dictionary_score(norm, ref)
            row_s.append(s)
            row_e.append(hits)
        scores.append(row_s)
        evidence.append(row_e)
    return scores, evidence


def semantic_method(texts: list[str], reference: Reference, settings=None):
    from app.semantic import semantic_scores
    return semantic_scores(texts, reference), None


def hybrid_method(texts: list[str], reference: Reference, settings):
    d_scores, d_evidence = dictionary_scores(texts, reference)
    s_scores, _ = semantic_method(texts, reference)
    scores, evidence = [], []
    for i in range(len(texts)):
        row_s, row_e = [], []
        for j in range(len(reference.competencies)):
            d, s = d_scores[i][j], s_scores[i][j]
            if d >= settings.threshold:
                row_s.append(d)
                row_e.append(d_evidence[i][j])
            elif s >= settings.hybrid_threshold:
                row_s.append(s)
                row_e.append([f"смысловая близость {s:.2f}"])
            else:
                row_s.append(d)
                row_e.append(d_evidence[i][j])
        scores.append(row_s)
        evidence.append(row_e)
    return scores, evidence


METHOD_NAMES = {"dictionary": "словарный", "semantic": "семантический", "hybrid": "гибридный (словарь + семантика)"}
METHODS = {
    "dictionary": dictionary_scores,
    "semantic": semantic_method,
    "hybrid": hybrid_method,
}


def score_matrix(texts: list[str], reference: Reference, settings: Settings):
    try:
        method = METHODS[settings.method]
    except KeyError:
        raise ValueError(f"Неизвестный метод сопоставления: {settings.method}") from None
    return method(texts, reference, settings)


AI_TITLE_RE = re.compile(r"искусственн\w*\s+интеллект|(?<![А-ЯЁA-Z])(ИИ|AI)(?![А-ЯЁA-Z])|машинн\w*\s+обучен|"
                         r"нейро|нейросет|интеллектуальн|machine\s+learning|data\s+science|artificial\s+intelligence",
                         re.IGNORECASE)


def declared_ai(program: Program) -> bool:
    return bool(AI_TITLE_RE.search(f"{program.title} {program.heading}"))

SENSITIVITY_WEIGHTS = [
    (0.5, 0.5),
    (0.3, 0.7),
    (0.2, 0.8),
    (0.6, 0.4),
]


def block_coverage(blocks: dict[str, list[int]], weights: dict[str, float]) -> tuple[float, list[dict]]:
    rows = []
    for name, (done, total) in blocks.items():
        rows.append({"block": name or "без блока", "covered": done, "total": total,
                     "weight": weights.get(name, 1.0), "value": round(100 * done / total, 1)})
    wsum = sum(r["weight"] for r in rows)
    k2 = sum(r["weight"] * 100 * r["covered"] / r["total"] for r in rows) / wsum if wsum else 0.0
    return k2, rows


def profession_coverage(covered: set[str], professions: dict[str, dict[str, int]]) -> list[dict]:
    rows = []
    for name, req in professions.items():
        total = sum(req.values())
        done = sum(lvl for code, lvl in req.items() if code in covered)
        norm = (sum(v * v for v in req.values()) * len(covered)) ** 0.5
        rows.append({"profession": name, "similarity": round(done / norm, 3) if norm else 0.0,
                     "value": round(100 * done / total, 1) if total else 0.0,
                     "covered": sum(code in covered for code in req), "total": len(req)})
    return sorted(rows, key=lambda r: (-r["similarity"], -r["value"]))


def area_coverage(areas: dict[str, list[str]], covered: set[str]) -> tuple[float, list[dict]]:
    rows = []
    for name, codes in areas.items():
        done = [c for c in codes if c in covered]
        rows.append({"block": name, "covered": len(done), "total": len(codes), "weight": 1.0,
                     "value": 100.0 if done else 0.0, "codes": done})
    k2 = 100 * sum(1 for r in rows if r["covered"]) / len(rows) if rows else 0.0
    return k2, rows


def integral(k1: float, k2: float, w) -> float:
    return w[0] * k1 + w[1] * k2


def sensitivity(k1: float, k2: float, settings: Settings) -> list[dict]:
    rows = []
    current = tuple(settings.weights)
    for w in [current] + [w for w in SENSITIVITY_WEIGHTS if w != current]:
        k = integral(k1, k2, w)
        rows.append({"weights": [round(x, 2) for x in w], "k": round(k, 1),
                     "conclusion": _conclusion(k, settings.levels), "current": w == current})
    return rows


def _conclusion(k: float, levels: tuple[float, float]) -> str:
    if k < levels[0]:
        return "не соответствует"
    if k < levels[1]:
        return "частично соответствует"
    return "соответствует"


def analyze(program: Program, reference: Reference, settings: Settings | None = None,
            overrides: dict[str, bool] | None = None, extra_terms: list[str] | None = None) -> AnalysisResult:
    settings = settings or Settings()
    overrides = overrides or {}
    extra_terms = extra_terms or []
    refs = reference.competencies
    thr = settings.threshold

    comp_texts = [c.text for c in program.competencies]
    scores, evidence = score_matrix(comp_texts, reference, settings)

    results = []
    for i, comp in enumerate(program.competencies):
        best_j = max(range(len(refs)), key=lambda j: (refs[j].ai_core, scores[i][j]))
        best_any = max(range(len(refs)), key=lambda j: scores[i][j])
        j = best_j if scores[i][best_j] >= thr and refs[best_j].ai_core else best_any
        is_ai = refs[j].ai_core and scores[i][j] >= thr
        ev = list(evidence[i][j]) if evidence else []
        if not is_ai and extra_terms:
            term_hits = found_keywords(normalize(comp.text), extra_terms)
            if term_hits:
                is_ai = True
                ev = [f"словарь: {t}" for t in term_hits]
        if comp.code in overrides:
            is_ai = overrides[comp.code]
        results.append(CompetencyResult(
            code=comp.code, text=comp.text, is_ai=is_ai, score=round(scores[i][j], 3),
            ref_code=refs[j].code if scores[i][j] > 0 else None,
            ref_name=refs[j].name if scores[i][j] > 0 else None,
            evidence=ev, manual=comp.code in overrides))

    kind_of = {c.code: c.kind for c in program.competencies}
    base = [r for r in results if kind_of.get(r.code) == "ПК"] or results
    k1 = 100 * sum(r.is_ai for r in base) / len(base)

    ai_codes = {r.code for r in results if r.is_ai}
    ai_disc = set()
    for comp in program.competencies:
        if comp.code in ai_codes:
            ai_disc.update(comp.disciplines)
    profile = [d for d in program.disciplines if d.is_profile]

    uncovered, covered = [], set()
    blocks: dict[str, list[int]] = {}
    areas: dict[str, list[str]] = {}
    for j, ref in enumerate(refs):
        best = max([scores[i][j] for i in range(len(results))] + [0.0])
        if best >= thr:
            covered.add(ref.code)
        if not ref.required:
            continue
        if ref.area:
            areas.setdefault(ref.area, []).append(ref.code)
        b = blocks.setdefault(ref.block, [0, 0])
        b[1] += 1
        if best >= thr:
            b[0] += 1
        else:
            uncovered.append(f"{ref.code} {ref.name}")
    if areas and sum(map(len, areas.values())) == sum(b[1] for b in blocks.values()):
        k2, k2_blocks = area_coverage(areas, covered)
    else:
        areas.clear()
        k2, k2_blocks = block_coverage(blocks, reference.block_weights)

    k = integral(k1, k2, settings.weights)
    borderline = any(abs(k - level) < settings.margin for level in settings.levels)
    return AnalysisResult(
        program_title=program.title, reference_title=reference.title, method=settings.method,
        competencies=results, k1=round(k1, 1), k2=round(k2, 1), k=round(k, 1),
        conclusion=_conclusion(k, settings.levels),
        ai_disciplines=sorted(d.name for d in profile if d.name in ai_disc),
        non_ai_profile_disciplines=sorted(d.name for d in profile if d.name not in ai_disc),
        uncovered_reference=uncovered, borderline=borderline,
        sensitivity=sensitivity(k1, k2, settings), k2_blocks=k2_blocks, k2_mode="areas" if areas else "blocks",
        professions=profession_coverage(covered, reference.professions) if covered else [],
        declared_only=k1 == 0 and declared_ai(program))
