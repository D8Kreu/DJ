"""원문 처리: 구절 나누기, 구절 순위(BM25), 인용문 실재 확인, 분야 프로필."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from importlib import resources
from pathlib import Path

STOP = set(
    """a an the of and or in on at to for from by with as is are was were be been being this that these those it its
    which who whom whose what when where how than then there their they them we our us you your he she his her
    can could may might must shall should will would do does did not no nor but if so such into over under
    between among about above below after before during through per via also both each other more most less
    using use used based et al i e g eg ie fig figure table eq""".split()
)

ELLIPSIS = re.compile(r"\s*(?:…|\.\.\.|\[\s*\.\.\.\s*\]|\[…\])\s*")


# ---------- 분야 프로필 ----------
def load_profile(name: str) -> dict:
    """내장 프로필(profiles/<name>.json) 또는 ~/.sourceanchor/profiles/<name>.json. 이름이 비면 빈 프로필."""
    empty = {"label": "없음", "venues": [], "synonyms": {}}
    if not name:
        return empty
    user = Path.home() / ".sourceanchor" / "profiles" / f"{name}.json"
    if user.is_file():
        return {**empty, **json.loads(user.read_text(encoding="utf-8-sig"))}
    try:
        data = resources.files("sourceanchor").joinpath("profiles", f"{name}.json").read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError):
        raise ValueError(f"분야 프로필 '{name}'이 없습니다. 내장: navigation. 직접 만들려면 ~/.sourceanchor/profiles/{name}.json")
    return {**empty, **json.loads(data)}


# ---------- 정규화 ----------
def nfkc(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    return s.replace("­", "").replace("​", "")


def dehyphen(s: str) -> str:
    """줄 끝에서 끊긴 단어를 잇는다(PDF 추출 텍스트)."""
    return re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", dehyphen(nfkc(s))).strip()


def skeleton(s: str) -> str:
    """대소문자·공백·문장부호·하이픈을 모두 지운 글자열. 인용문 대조에 쓴다."""
    return "".join(ch for ch in nfkc(s).lower() if ch.isalnum())


def tokens(s: str) -> list[str]:
    """영어는 단어(하이픈 단어는 조각도), 한국어는 어절과 두 글자씩 끊은 조각.
    한국어 조각은 '방송궤도력으로'와 '방송궤도력'처럼 조사가 붙은 말을 서로 맞추기 위한 것이다."""
    s = nfkc(s).lower()
    out = []
    for t in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*|[가-힣]+", s):
        if "가" <= t[0] <= "힣":
            if len(t) > 1:
                out.append(t)
            if len(t) > 2:
                out += ["ko:" + t[i : i + 2] for i in range(len(t) - 1)]
            continue
        parts = [t] + (t.split("-") if "-" in t else [])
        for p in parts:
            if p and p not in STOP and (len(p) > 1 or p.isdigit()):
                out.append(p)
    return out


def expand_query(words: list[str], synonyms: dict) -> list[str]:
    """약어 ↔ 풀어 쓴 말을 서로 더한다."""
    out = list(words)
    joined = " " + " ".join(words) + " "
    for abbr, longs in (synonyms or {}).items():
        if abbr in words:
            for lg in longs:
                out += tokens(lg)
        for lg in longs:
            lt = tokens(lg)
            if lt and (" " + " ".join(lt) + " ") in joined:
                out.append(abbr)
    return out


# ---------- 구절 ----------
def split_sentences(s: str) -> list[str]:
    s = clean(s)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\[“\"'가-힣])", s)
    return [p.strip() for p in parts if p.strip()]


def windows(pages: list[dict], target: int = 700, cap: int = 1100) -> list[dict]:
    """페이지를 문단 단위 구절로 나눈다. [{page, label, text}]"""
    out: list[dict] = []
    for pg in pages:
        paras = [clean(x) for x in re.split(r"\n\s*\n", pg.get("text") or "") if clean(x)]
        buf = ""
        for para in paras:
            if len(para) > cap:
                if buf:
                    out.append({"page": pg.get("page"), "label": pg.get("label"), "text": buf})
                    buf = ""
                cur = ""
                for sent in split_sentences(para):
                    if len(cur) + len(sent) > target and cur:
                        out.append({"page": pg.get("page"), "label": pg.get("label"), "text": cur})
                        cur = ""
                    cur = (cur + " " + sent).strip()
                if cur:
                    out.append({"page": pg.get("page"), "label": pg.get("label"), "text": cur})
                continue
            buf = (buf + " " + para).strip()
            if len(buf) >= target * 0.5:
                out.append({"page": pg.get("page"), "label": pg.get("label"), "text": buf})
                buf = ""
        if buf:
            out.append({"page": pg.get("page"), "label": pg.get("label"), "text": buf})
    return [w for w in out if len(w["text"]) >= 60 and not looks_like_references(w["text"])]


def looks_like_references(s: str) -> bool:
    """참고문헌 목록 조각인지(연도 표기와 저자 머리글자가 촘촘하면)."""
    years = len(re.findall(r"\(\s*(?:19|20)\d{2}[a-z]?\s*\)|\b(?:19|20)\d{2}[a-z]?[.,;]", s))
    initials = len(re.findall(r"\b[A-Z]\.\s?(?:[A-Z]\.\s?)?,", s))
    doi = len(re.findall(r"doi\.org|\bdoi:", s, re.I))
    per_100 = 100 * (years + initials + doi) / max(len(s), 1)
    return years >= 4 and per_100 > 1.2


def rank_passages(pages: list[dict], query_words: list[str], k: int = 3) -> list[dict]:
    """BM25로 상위 k개 구절. query_words는 이미 tokens()+expand_query()를 거친 단어."""
    ws = windows(pages)
    if not ws or not query_words:
        return []
    docs = [tokens(w["text"]) for w in ws]
    n = len(docs)
    avg = sum(len(d) for d in docs) / n or 1
    df: dict[str, int] = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    q = list(dict.fromkeys(query_words))
    k1, b = 1.4, 0.75
    scored = []
    for w, d in zip(ws, docs):
        tf: dict[str, int] = {}
        for t in d:
            tf[t] = tf.get(t, 0) + 1
        s = 0.0
        for t in q:
            if t not in tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / avg))
        if s > 0:
            scored.append({**w, "score": round(s, 2)})
    scored.sort(key=lambda x: -x["score"])
    return scored[:k]


# ---------- 인용문 실재 확인 ----------
def find_quote(quote: str, pages: list[dict]) -> dict:
    """인용문이 원문에 글자 그대로 있는지. 공백·문장부호·대소문자·줄 끝 하이픈은 무시한다.
    말줄임(…, ...)으로 나눈 조각은 순서대로 모두 있어야 한다."""
    parts = [skeleton(p) for p in ELLIPSIS.split(quote or "")]
    parts = [p for p in parts if p]
    total = sum(len(p) for p in parts)
    if total < 20:
        return {"found": False, "reason": "인용문이 너무 짧습니다(문장부호를 뺀 글자 20자 이상)."}
    if any(len(p) < 8 for p in parts):
        return {"found": False, "reason": "말줄임으로 나눈 조각이 너무 짧습니다(조각마다 8자 이상)."}
    sk, starts = "", []
    for pg in pages:
        starts.append((len(sk), pg))
        sk += skeleton(dehyphen(pg.get("text") or ""))
    pos, first = 0, None
    for p in parts:
        i = sk.find(p, pos)
        if i < 0:
            return {"found": False, "reason": "원문에 없는 문장입니다. 구절에서 글자 그대로 옮겼는지 확인하세요."}
        if first is None:
            first = i
        pos = i + len(p)
    page = None
    for off, pg in starts:
        if off <= first:
            page = pg
    return {"found": True, "page": page.get("page") if page else None, "label": page.get("label") if page else None}


def _skeleton_map(text: str) -> tuple[str, list[int]]:
    """skeleton()과 같은 글자열과, 그 글자마다 원문에서의 위치."""
    out, idx = [], []
    for i, ch in enumerate(text):
        for c in nfkc(ch).lower():
            if c.isalnum():
                out.append(c)
                idx.append(i)
    return "".join(out), idx


def _clean_span(s: str) -> str:
    """원문 조각을 사람이 읽고 PDF에서 검색할 수 있게: 줄 끝 하이픈을 잇고 공백을 하나로."""
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    return " ".join(s.split())


SENT_END = re.compile(r"(?<=[.!?。])\s+|(?<=다\.)\s*")


def locate_quote(quote: str, pages: list[dict], context_sentences: int = 1) -> dict | None:
    """인용문이 원문 어디에 있는지 사람이 확인할 수 있게 돌려준다.

    {segments: [{page, label, text}], context: '앞 문장 ==인용== 뒷 문장'}
    segments의 text는 원문 그대로(줄바꿈·하이픈만 정리)라 PDF 하이라이트 검색에 쓸 수 있다.
    """
    parts = [skeleton(p) for p in ELLIPSIS.split(quote or "")]
    parts = [p for p in parts if p]
    if not parts:
        return None
    sk, owner = "", []  # owner[i] = (page index, 원문 위치)
    for pi, pg in enumerate(pages):
        s, idx = _skeleton_map(pg.get("text") or "")
        sk += s
        owner += [(pi, j) for j in idx]
    pos, hits = 0, []
    for p in parts:
        i = sk.find(p, pos)
        if i < 0:
            return None
        hits.append((i, i + len(p) - 1))
        pos = i + len(p)
    segments = []
    for a, b in hits:
        pa, sa = owner[a]
        pb, eb = owner[b]
        if pa == pb:
            segments.append((pa, sa, eb + 1))
        else:  # 쪽을 넘어가는 조각은 쪽마다 나눈다
            segments.append((pa, sa, len(pages[pa].get("text") or "")))
            segments.append((pb, 0, eb + 1))
    out = [{"page": pages[pi].get("page"), "label": pages[pi].get("label"), "text": _clean_span((pages[pi].get("text") or "")[s:e])}
           for pi, s, e in segments]
    # 문맥: 첫 조각이 있는 쪽에서 앞뒤 문장을 붙이고 인용 부분을 ==…==로 표시한다
    pi = segments[0][0]
    raw = pages[pi].get("text") or ""
    same = [(s, e) for p2, s, e in segments if p2 == pi]
    start, end = same[0][0], same[-1][1]
    bounds = [0] + [m.end() for m in SENT_END.finditer(raw)] + [len(raw)]
    before = [x for x in bounds if x <= start]
    after = [x for x in bounds if x >= end]
    c0 = before[-1 - context_sentences] if len(before) > context_sentences else 0
    c1 = after[min(context_sentences, len(after) - 1)] if after else len(raw)
    c0, c1 = max(c0, start - 350), min(c1, end + 350)
    pieces, cur = [], c0
    for s, e in same:
        pieces += [_clean_span(raw[cur:s]), "==" + _clean_span(raw[s:e]) + "=="]
        cur = e
    pieces.append(_clean_span(raw[cur:c1]))
    context = re.sub(r"\s+([,.;:)])", r"\1", " ".join(x for x in pieces if x))
    if c0 > 0:
        context = "… " + context
    if c1 < len(raw):
        context += " …"
    return {"segments": out, "context": context}
