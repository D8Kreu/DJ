"""주장 → 원고: 근거 장부의 주장이 원고(투고본)에 실제로 들어갔는지 판정한다.

원고 점검(manuscript.py)은 '원고의 숫자 → 주장'을 찾고, 여기서는 반대 방향을 본다.
주장마다 세 가지를 확인한다.
  값   : 주장에 적힌 값이 원고에 있는가
  문장 : 등록할 때 적은 원고 문장과 비슷한 문장이 원고에 있는가 (글자 유사도)
  인용 : 문헌 주장이면 그 문헌이 참고문헌 목록에 있고 본문에서 인용되는가
판정: reflected(반영됨) · changed(문장 바뀜 등 일부만 확인) · absent(반영 안 됨)
글자 유사도에 기대므로 많이 풀어 쓴 문장이나 다른 언어로 옮긴 문장은 찾지 못한다.
"""

from __future__ import annotations

import difflib
import re
import unicodedata

from . import manuscript as ms

STRONG, WEAK = 0.85, 0.6
KO = {"reflected": "반영됨", "changed": "문장 바뀜", "absent": "반영 안 됨"}
ICON = {"reflected": "✅", "changed": "⚠️", "absent": "❌"}

_HEADING = re.compile(
    rf"^(#{{1,6}}\s+\S|[{ms.ROMAN}]+\s*\.\s*\S|[IVX]+\.\s+\S|\d+(?:[.\-]\d+)*\.?\s+\S|\[?\s*(요\s*약|Abstract)\s*\]?\s*$|[A-Z][A-Z \-]{{3,40}}$)"
)


def is_heading(p: str) -> bool:
    s = p.strip()
    return len(s) <= 70 and bool(_HEADING.match(s)) and not s.endswith((".", "다", "다.", ",", ";"))


def squash(s: str) -> str:
    """인용 표시·공백·문장부호를 뺀 비교용 문자열."""
    s = re.sub(r"\[\d+(?:\s?[-–,]\s?\d+)*\](?:\s?[-–,]\s?\[\d+\])*", "", s)
    s = unicodedata.normalize("NFKC", s).lower().replace("−", "-")
    return re.sub(r"[\s\"'“”‘’.,;:()\[\]{}·]+", "", s)


def manuscript_sentences(body: list[str]) -> list[tuple[str, str, str]]:
    """[(문장, 비교용 문자열, 그 문장이 속한 제목)]"""
    out, section = [], ""
    for p in body:
        if is_heading(p):
            section = p.strip().lstrip("# ").strip()
            continue
        for s in ms.sentences(p):
            q = squash(s)
            if len(q) >= 8:
                out.append((s, q, section))
    return out


def numbers_in(text: str) -> set[str]:
    return {m.group(1).replace(",", "").replace("−", "-").lstrip("+") for m in ms.NUM.finditer(text)}


def best_sentence(statement: str, sents: list[tuple[str, str, str]]) -> tuple[float, str, str]:
    """(유사도, 원고 문장, 제목). 등록한 문장이 원고 문장 안에 통째로 들어 있으면 1.0."""
    a = squash(statement)
    if len(a) < 8:
        return 0.0, "", ""
    best = (0.0, "", "")
    for s, q, sec in sents:
        if a in q:
            return 1.0, s, sec
        if q in a and len(q) >= 0.6 * len(a):
            score = 0.9
        else:
            sm = difflib.SequenceMatcher(None, a, q)
            if sm.real_quick_ratio() < WEAK or sm.quick_ratio() < WEAK:
                continue
            score = sm.ratio()
        if score > best[0]:
            best = (score, s, sec)
    return best


def _key(s: str) -> str:
    return re.sub(r"[^a-z가-힣]", "", (s or "").lower())


def _year(s) -> int | None:
    m = re.search(r"(1[89]|20)\d{2}", str(s or ""))
    return int(m.group(0)) if m else None


def citation_state(src: dict, parsed: list[dict], numcit: dict, aycites: set[tuple[str, str]]) -> tuple[bool | None, str]:
    """문헌 주장의 인용 상태. (True 인용됨 | False 안 됨 | None 판단 불가, 설명)"""
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", (src.get("doi") or "").lower())
    first = _key(src.get("first") or re.split(r"\s(?:et al|&|and)\b|\s\d", src.get("label") or "")[0])
    year = _year(src.get("year")) or _year(src.get("label"))
    if not parsed:
        return None, "참고문헌 목록을 읽지 못해 인용 여부를 확인하지 못함"
    ref = None
    if doi:
        ref = next((r for r in parsed if doi in r["text"].lower()), None)
    if ref is None and first:
        for r in parsed:  # 온라인 공개 연도와 인쇄본 연도가 다를 수 있어 ±1년을 허용한다
            ry = _year(r["year"])
            if _key(r["first"]) == first and (year is None or ry is None or abs(ry - year) <= 1):
                ref = r
                break
    if ref is None:
        return False, "이 문헌이 참고문헌 목록에 없음"
    if ref["num"] is not None:
        ok = ref["num"] in numcit["cited"]
        return ok, f"참고문헌 [{ref['num']}]" + ("" if ok else "로 목록에는 있으나 본문에서 인용되지 않음")
    ry = _year(ref["year"])
    ok = any(_key(a) == _key(ref["first"]) and (ry is None or _year(y) is None or abs(_year(y) - ry) <= 1) for a, y in aycites)
    return ok, f"참고문헌 '{ref['first']} {ref['year']}'" + ("" if ok else "로 목록에는 있으나 본문에서 인용되지 않음")


def reflect(paras: list[str], claims: list[dict]) -> list[dict]:
    """주장마다 {id, status, score, sentence, section, value_found, cited, notes}를 돌려준다."""
    body, refs = ms.split_refs(paras)
    text = "\n".join(body)
    sents = manuscript_sentences(body)
    nums = numbers_in(text)
    parsed = ms.parse_references(refs)
    numcit = ms.extract_numeric_citations(body)
    aycites = ms.extract_citations(body)
    out = []
    for c in sorted(claims, key=lambda c: c["id"]):
        score, sentence, section = best_sentence(c.get("statement", ""), sents)
        value = (c.get("value") or "").strip()
        value_found: bool | None = None
        if value:
            v = value.replace(",", "").replace("−", "-").lstrip("+")
            value_found = v in nums if re.fullmatch(r"-?\d+(\.\d+)?", v) else value in text
        cited, cite_note = (None, "")
        if c["source"]["kind"] == "literature":
            cited, cite_note = citation_state(c["source"], parsed, numcit, aycites)
        notes = []
        if value_found is False:
            notes.append(f"값 {value}가 원고에 없음")
        if cited is False or cited is None:
            if cite_note:
                notes.append(cite_note)
        elif cite_note:
            notes.append(cite_note)
        if score >= STRONG and value_found is not False and cited is not False:
            status = "reflected"
        elif score >= WEAK or value_found or cited:
            status = "changed"
            if score >= STRONG:
                pass  # 문장은 그대로인데 값이나 인용이 빠진 경우: 이유는 notes에 있다
            elif score >= WEAK:
                notes.insert(0, f"비슷한 문장은 있으나 등록 당시와 다름(유사도 {score:.2f})")
            else:
                notes.insert(0, "등록한 문장을 찾지 못함(많이 고쳤거나 다른 언어로 옮겼을 수 있음)")
                sentence, section = "", ""
        else:
            status, sentence, section = "absent", "", ""
            notes = ["값도 문장도 인용도 원고에서 찾지 못함"] if not notes else notes
        out.append({"id": c["id"], "status": status, "score": round(score, 2), "sentence": sentence[:200], "section": section,
                    "value_found": value_found, "cited": cited, "notes": notes})
    return out
