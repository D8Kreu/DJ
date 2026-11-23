"""JPNT(Journal of Positioning, Navigation, and Timing) 참고문헌·본문 인용 형식.

근거: jpnt.org 투고 규정(2025-07-02 개정) 9절과 2026년 3월호 게재 논문의 실제 표기.
  - 목록은 제1저자 성 알파벳순, 연도에 괄호 없음: `Sandage, A. & Tamman, G. A. 1993, Title, Journal, 41, 110-116`
  - 저자 2명 `A & B`, 3~5명 `A, B, & C`, 6명 이상은 5명 + `, et al.`
  - DOI는 `https://doi.org/...` 형태로 끝에 붙임
"""

from __future__ import annotations

import re

MONTHS = "January February March April May June July August September October November December".split()


def year_of(data: dict) -> str:
    m = re.search(r"(1[89]|20)\d{2}", data.get("date") or "")
    return m.group(0) if m else "n.d."


def _initials(first: str) -> str:
    """'Byung-Hoon' -> 'B.-H.', 'Gary A.' -> 'G. A.', 'Kan' -> 'K.'"""
    out = []
    for word in first.replace(".", ". ").split():
        parts = [p for p in word.split("-") if p.strip(".")]
        if parts:
            out.append("-".join(p[0].upper() + "." for p in parts))
    return " ".join(out)


def author_names(data: dict) -> list[str]:
    creators = [c for c in data.get("creators", []) if c.get("creatorType") in ("author", None)]
    if not creators:
        creators = data.get("creators", [])
    names = []
    for c in creators:
        if c.get("name"):
            names.append(c["name"])
        else:
            last = (c.get("lastName") or "").strip()
            ini = _initials(c.get("firstName") or "")
            names.append(f"{last}, {ini}" if ini else last)
    return names


def surnames(data: dict) -> list[str]:
    creators = [c for c in data.get("creators", []) if c.get("creatorType") in ("author", None)]
    if not creators:
        creators = data.get("creators", [])
    return [(c.get("lastName") or c.get("name") or "").strip() for c in creators]


def author_list(data: dict) -> str:
    names = author_names(data)
    if not names:
        return "Anonymous"
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} & {names[1]}"
    if len(names) <= 5:
        return ", ".join(names[:-1]) + f", & {names[-1]}"
    return ", ".join(names[:5]) + ", et al."


def intext_author(data: dict) -> str:
    s = surnames(data)
    if not s:
        return "Anonymous"
    if len(s) == 1:
        return s[0]
    if len(s) == 2:
        return f"{s[0]} & {s[1]}"
    return f"{s[0]} et al."


def _pages(p: str) -> str:
    return re.sub(r"\s*[–—−]\s*", "-", (p or "").strip())


def _doi(data: dict) -> str:
    doi = (data.get("DOI") or "").strip()
    if not doi:
        m = re.search(r"DOI:\s*(\S+)", data.get("extra") or "", re.I)
        doi = m.group(1) if m else ""
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    return f"https://doi.org/{doi}" if doi else ""


def _title(data: dict) -> str:
    return (data.get("title") or "").strip().rstrip(".")


def format_reference(data: dict, suffix: str = "", abbrev: dict | None = None) -> str:
    """Zotero 항목 data(dict)를 JPNT 참고문헌 한 줄로 바꾼다."""
    abbrev = abbrev or {}
    head = f"{author_list(data)} {year_of(data)}{suffix}, {_title(data)}"
    t = data.get("itemType", "")
    doi = _doi(data)
    url = (data.get("url") or "").strip()
    parts: list[str] = []

    if t == "journalArticle":
        j = (data.get("publicationTitle") or "").strip()
        parts.append(abbrev.get(j, j))
        if data.get("volume"):
            parts.append(str(data["volume"]).strip())
        if data.get("pages"):
            parts.append(_pages(data["pages"]))
    elif t == "conferencePaper":
        proc = (data.get("proceedingsTitle") or data.get("conferenceName") or "").strip()
        if proc:
            parts.append(proc if proc.lower().startswith("in ") else f"in {proc}")
        if data.get("place"):
            parts.append(data["place"].strip())
        if data.get("pages"):
            parts.append("pp." + _pages(data["pages"]))
    elif t in ("book", "bookSection"):
        pub = ": ".join(x for x in [(data.get("place") or "").strip(), (data.get("publisher") or "").strip()] if x)
        if t == "bookSection" and data.get("bookTitle"):
            head += f", in {data['bookTitle'].strip()}"
        if pub:
            head += f" ({pub})"
        if t == "bookSection" and data.get("pages"):
            parts.append("pp." + _pages(data["pages"]))
    elif t == "thesis":
        parts.append((data.get("thesisType") or "PhD Thesis").strip())
        if data.get("university"):
            parts.append(data["university"].strip())
    elif t == "report":
        if data.get("institution"):
            parts.append(data["institution"].strip())
        num = " ".join(x for x in [(data.get("reportType") or "").strip(), (data.get("reportNumber") or "").strip()] if x)
        if num:
            parts.append(num)
    elif t in ("webpage", "blogPost"):
        return f"{head}. Retrieved from {url}" if url else head
    else:
        for k in ("publicationTitle", "publisher", "institution"):
            if data.get(k):
                parts.append(data[k].strip())
                break

    ref = ", ".join([head] + [p for p in parts if p])
    if doi:
        return f"{ref}. {doi}"
    if url and t in ("report", "document", "standard"):
        return f"{ref}. Retrieved from {url}"
    return ref


def sort_key(data: dict):
    s = surnames(data) or ["anonymous"]
    return (s[0].lower(), len(s) > 1, [x.lower() for x in s[1:]], year_of(data), _title(data).lower())


def build_reference_list(items: list[dict], abbrev: dict | None = None) -> list[dict]:
    """항목들을 알파벳순으로 정렬하고, 본문 표기가 같은 것에는 a, b를 붙인다.

    반환: [{"key", "citekey", "reference", "narrative", "parenthetical"}]
    """
    datas = sorted(items, key=lambda it: sort_key(it["data"]))
    groups: dict[tuple, list[dict]] = {}
    for it in datas:
        d = it["data"]
        groups.setdefault((intext_author(d), year_of(d)), []).append(it)
    out = []
    for it in datas:
        d = it["data"]
        g = groups[(intext_author(d), year_of(d))]
        suffix = "abcdefghij"[g.index(it)] if len(g) > 1 else ""
        a, y = intext_author(d), year_of(d) + suffix
        out.append(
            {
                "key": it.get("key", ""),
                "citekey": d.get("citationKey", ""),
                "reference": format_reference(d, suffix, abbrev),
                "narrative": f"{a} ({y})",
                "parenthetical": f"({a} {y})",
            }
        )
    return out
