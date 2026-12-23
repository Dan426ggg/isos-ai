import re
import unicodedata

WORD_RE = re.compile(r"[a-zа-я0-9+#]+(?:-[a-zа-я0-9]+)*")

STOP_STEMS = {
    "спосо", "основ", "решен", "задач", "профе", "деяте", "испол", "приме", "осуще", "разра",
    "участ", "обесп", "облас", "реали", "налич", "числе", "котор", "также", "смежн", "основн",
    "вклю", "своей", "своих",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower().replace("ё", "е").replace("̆", "")
    return " ".join(WORD_RE.findall(text))


def auto_keywords(text: str, stem_len: int = 5) -> list[str]:
    stems = []
    for w in normalize(text).split():
        if len(w) < 4:
            continue
        s = w[:stem_len]
        if s not in STOP_STEMS and s not in stems:
            stems.append(s)
    return stems


def _pattern(keyword: str) -> re.Pattern:
    parts = keyword.lower().replace("ё", "е").split()
    regs = []
    for p in parts:
        p = re.escape(p)
        whole = len(parts) == 1 and len(p) <= 3
        regs.append(p if whole else p + r"[a-zа-я0-9+#-]*")
    return re.compile(r"(?<![a-zа-я0-9])" + r"\s+".join(regs) + r"(?![a-zа-я0-9])")


_cache: dict[str, re.Pattern] = {}


def found_keywords(text_norm: str, keywords: list[str]) -> list[str]:
    hits = []
    for k in keywords:
        pat = _cache.get(k)
        if pat is None:
            pat = _cache[k] = _pattern(k)
        if pat.search(text_norm):
            hits.append(k)
    return hits
