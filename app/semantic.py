from functools import lru_cache

from app.models import Reference

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class ModelUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _model():
    try:
        return _load_model()
    except Exception as exc:
        raise ModelUnavailable("Языковая модель недоступна.") from exc


def _load_model():
    from sentence_transformers import SentenceTransformer
    from huggingface_hub import try_to_load_from_cache
    from pathlib import Path
    cached = try_to_load_from_cache(MODEL_NAME, "modules.json")
    if isinstance(cached, str):
        return SentenceTransformer(str(Path(cached).parent), local_files_only=True)
    return SentenceTransformer(MODEL_NAME)


@lru_cache(maxsize=16)
def _ref_vectors(texts: tuple[str, ...]):
    return _model().encode(list(texts), normalize_embeddings=True, convert_to_numpy=True)


def semantic_scores(texts: list[str], reference: Reference) -> list[list[float]]:
    if not texts:
        return []
    ref_texts = tuple(r.name for r in reference.competencies)
    ref_vec = _ref_vectors(ref_texts)
    vec = _model().encode(texts, normalize_embeddings=True, convert_to_numpy=True)
    sims = vec @ ref_vec.T
    return [[min(1.0, max(0.0, float(x))) for x in row] for row in sims]
