"""JANT(Journal of Advanced Navigation Technology, 한국항행학회논문지) 참고문헌 형식.

근거: koni.or.kr 논문작성요령 11~12항과 2026년 10월호(30권 5호) 게재 논문의 실제 표기.
  - 본문은 번호식 `[1]`, `[2], [4]`, `[2]-[5]`. 목록은 인용 순서대로, 인용한 것만.
  - 모두 영문. 저자는 IEEE식(이름 머리글자 + 성). 2명 `A and B`, 3~7명 `A, B, and C`, 8명 이상은 앞 6명 + `…` + 마지막 저자.
  - 학술지: `K. Wang, A. El-Mowafy, and C. Rizos, “Title,” Journal, Vol. 26, No. 1, pp. 1-13, Jan. 2022. DOI: https://doi.org/...`
  - 쪽 대신 논문 번호만 있으면 `Article No: 32`, DOI가 없으면 `Retrieved from URL`.
  - 제목은 문장형(첫 글자만 대문자, 약어는 대문자), 학술지·도서명은 기울임체.
"""

from __future__ import annotations

import re

from .jpnt import _doi, _pages, _title, year_of

MONTH_ABBR = ["Jan.", "Feb.", "Mar.", "Apr.", "May", "Jun.", "Jul.", "Aug.", "Sep.", "Oct.", "Nov.", "Dec."]
_MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def month_of(data: dict) -> str:
    date = (data.get("date") or "").strip()
    m = re.match(r"^\d{4}[-/.](\d{1,2})", date)
    if m and 1 <= int(m.group(1)) <= 12:
        return MONTH_ABBR[int(m.group(1)) - 1]
    low = date.lower()
    for i, name in enumerate(_MONTH_NAMES):
        if re.search(rf"\b{name}", low):
            return MONTH_ABBR[i]
    return ""


def when(data: dict) -> str:
    mon = month_of(data)
    return f"{mon} {year_of(data)}" if mon else year_of(data)


def _initials(first: str) -> str:
    out = []
    for word in first.replace(".", ". ").split():
        parts = [p for p in word.split("-") if p.strip(".")]
        if parts:
            out.append("-".join(p[0].upper() + "." for p in parts))
    return " ".join(out)


def author_names(data: dict) -> list[str]:
    creators = [c for c in data.get("creators", []) if c.get("creatorType") in ("author", None)] or data.get("creators", [])
    names = []
    for c in creators:
        if c.get("name"):
            names.append(c["name"])
        else:
            ini = _initials(c.get("firstName") or "")
            last = (c.get("lastName") or "").strip()
            names.append(f"{ini} {last}".strip())
    return names


def author_list(data: dict) -> str:
    n = author_names(data)
    if not n:
        return ""
    if len(n) == 1:
        return n[0]
    if len(n) == 2:
        return f"{n[0]} and {n[1]}"
    if len(n) <= 7:
        return ", ".join(n[:-1]) + f", and {n[-1]}"
    return ", ".join(n[:6]) + f", …, {n[-1]}"


def title_case_warning(data: dict) -> str:
    """제목이 Title Case로 보이면 알려 준다(고유명사 때문에 자동 변환은 하지 않는다)."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z\-']*", _title(data))[1:] if len(w) > 3]
    if len(words) >= 3 and sum(1 for w in words if w[0].isupper() and not w.isupper() and not re.search(r"[A-Z]", w[1:])) / len(words) > 0.6:
        return "제목이 Title Case로 보입니다. JANT는 문장형(첫 글자와 고유명사·약어만 대문자)입니다."
    return ""


def format_reference(data: dict) -> str:
    """Zotero 항목 data(dict)를 JANT 참고문헌 한 줄로 바꾼다(번호 제외)."""
    t = data.get("itemType", "")
    authors = author_list(data)
    title = _title(data)
    doi = _doi(data)
    url = (data.get("url") or "").strip()
    tail = f" DOI: {doi}" if doi else (f" Retrieved from {url}" if url else "")
    lead = f"{authors}, " if authors else ""

    if t == "journalArticle":
        parts = [(data.get("publicationTitle") or "").strip()]
        if data.get("volume"):
            parts.append(f"Vol. {str(data['volume']).strip()}")
        if data.get("issue"):
            parts.append(f"No. {str(data['issue']).strip()}")
        pages = _pages(data.get("pages") or "")
        if pages:
            parts.append(f"pp. {pages}" if "-" in pages else f"Article No: {pages}")
        parts.append(when(data))
        return f"{lead}“{title},” " + ", ".join(p for p in parts if p) + "." + tail
    if t == "conferencePaper":
        proc = (data.get("proceedingsTitle") or data.get("conferenceName") or "").strip()
        parts = [f"in {proc}" if proc else ""]
        if data.get("place"):
            parts.append(data["place"].strip())
        pages = _pages(data.get("pages") or "")
        if pages:
            parts.append(f"pp. {pages}")
        parts.append(when(data))
        return f"{lead}“{title},” " + ", ".join(p for p in parts if p) + "." + tail
    if t == "book":
        ed = (data.get("edition") or "").strip()
        ed = f", {ed} ed." if ed and not ed.lower().endswith("ed.") else (f", {ed}" if ed else "")
        pub = ": ".join(x for x in [(data.get("place") or "").strip(), (data.get("publisher") or "").strip()] if x)
        sep = " " if ed else ", "
        return f"{lead}{title}{ed}{sep}{pub + ', ' if pub else ''}{year_of(data)}."
    if t == "bookSection":
        pub = ": ".join(x for x in [(data.get("place") or "").strip(), (data.get("publisher") or "").strip()] if x)
        parts = [f"in {(data.get('bookTitle') or '').strip()}", pub]
        pages = _pages(data.get("pages") or "")
        if pages:
            parts.append(f"pp. {pages}")
        parts.append(year_of(data))
        return f"{lead}“{title},” " + ", ".join(p for p in parts if p) + "." + tail
    if t == "thesis":
        kind = (data.get("thesisType") or "Ph.D. dissertation").strip()
        parts = [title, kind, (data.get("university") or "").strip(), (data.get("place") or "").strip(), year_of(data)]
        return lead + ", ".join(p for p in parts if p) + "." + (f" Retrieved from {url}" if url else "")
    if t == "report":
        org = authors or (data.get("institution") or "").strip()
        num = " ".join(x for x in [(data.get("reportType") or "").strip(), (data.get("reportNumber") or "").strip()] if x)
        parts = [f"{title} ({num})" if num else title]
        if authors and data.get("institution"):
            parts.append(data["institution"].strip())
        if data.get("place"):
            parts.append(data["place"].strip())
        parts.append(year_of(data))
        return (f"{org}, " if org else "") + ", ".join(p for p in parts if p) + "." + (f" Retrieved from {url}" if url else tail)
    if t in ("webpage", "blogPost"):
        who = authors or (data.get("websiteTitle") or "").strip()
        return (f"{who}. " if who else "") + f"{title} [Internet]. Available: {url}"
    venue = next((data[k].strip() for k in ("publicationTitle", "publisher", "institution") if data.get(k)), "")
    return f"{lead}“{title},” " + ", ".join(p for p in [venue, when(data)] if p) + "." + tail


def build_reference_list(items: list[dict]) -> list[dict]:
    """주어진 순서(= 본문 인용 순서)대로 번호를 붙인다."""
    out = []
    for n, it in enumerate(items, start=1):
        d = it["data"]
        out.append(
            {
                "key": it.get("key", ""),
                "citekey": d.get("citationKey", ""),
                "reference": f"[{n}] {format_reference(d)}",
                "narrative": f"[{n}]",
                "parenthetical": f"[{n}]",
                "note": title_case_warning(d),
            }
        )
    return out
