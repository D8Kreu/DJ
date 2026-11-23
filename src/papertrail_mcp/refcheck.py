"""참고문헌 자체의 검증: 그 문헌이 실제로 있는가, 서지가 맞는가, 철회되지 않았는가.

Crossref와 OpenAlex의 공개 API에 DOI(없으면 제목)만 보낸다. 원고 내용은 보내지 않는다.
"""

from __future__ import annotations

import difflib
import re
import unicodedata

import httpx

UA = {"User-Agent": "papertrail-mcp"}
MONTHS = ["Jan.", "Feb.", "Mar.", "Apr.", "May", "Jun.", "Jul.", "Aug.", "Sep.", "Oct.", "Nov.", "Dec."]


class RefCheckError(RuntimeError):
    pass


def _get(url: str, params: dict | None = None) -> dict | None:
    try:
        r = httpx.get(url, params=params, headers=UA, timeout=20, follow_redirects=True)
    except httpx.HTTPError as e:
        raise RefCheckError(f"서지 데이터베이스에 연결하지 못했습니다({url.split('/')[2]}): {type(e).__name__}") from e
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise RefCheckError(f"{url.split('/')[2]} 응답 {r.status_code}")
    return r.json()


def clean_doi(s: str) -> str:
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", (s or "").strip(), flags=re.I).strip().lower()


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9가-힣]+", "", re.sub(r"<[^>]+>", "", s).lower())


def hangul(s: str) -> bool:
    return bool(re.search(r"[가-힣]", s or ""))


def similar(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def _year(dp) -> tuple[int | None, int | None]:
    try:
        parts = dp["date-parts"][0]
        return parts[0], (parts[1] if len(parts) > 1 else None)
    except (KeyError, IndexError, TypeError):
        return None, None


def crossref(doi: str, title: str, first_author: str) -> dict | None:
    """Crossref 레코드를 공통 형태로 돌려준다. DOI가 없으면 제목으로 찾는다."""
    msg = None
    if doi:
        d = _get(f"https://api.crossref.org/works/{doi}")
        msg = d["message"] if d else None
    elif title:
        d = _get("https://api.crossref.org/works", {"query.bibliographic": f"{title} {first_author}".strip(), "rows": 3})
        for cand in (d or {}).get("message", {}).get("items", []):
            if similar(title, (cand.get("title") or [""])[0]) >= 0.9:
                msg = cand
                break
    if not msg:
        return None
    py, pm = _year(msg.get("published-print"))
    oy, _ = _year(msg.get("published-online"))
    iy, im = _year(msg.get("issued"))
    retracted = any((u.get("type") or "").lower() == "retraction" for u in msg.get("update-to") or [])
    retracted = retracted or "is-retracted-by" in (msg.get("relation") or {})
    return {
        "source": "Crossref",
        "doi": (msg.get("DOI") or "").lower(),
        "title": (msg.get("title") or [""])[0],
        "authors": [a.get("family") or a.get("name") or "" for a in msg.get("author") or []],
        "container": (msg.get("container-title") or [""])[0],
        "volume": msg.get("volume") or "",
        "issue": msg.get("issue") or "",
        "pages": msg.get("page") or msg.get("article-number") or "",
        "article_number": msg.get("article-number") or "",
        "year_print": py,
        "month_print": pm,
        "year_online": oy,
        "year_issued": iy,
        "month_issued": im,
        "retracted": retracted,
    }


def openalex(doi: str, title: str) -> dict | None:
    sel = "id,doi,title,publication_year,is_retracted,biblio,authorships,primary_location"
    w = None
    if doi:
        w = _get(f"https://api.openalex.org/works/doi:{doi}", {"select": sel})
    elif title:
        d = _get("https://api.openalex.org/works", {"search": title, "per-page": 3, "select": sel})
        for cand in (d or {}).get("results", []):
            if similar(title, cand.get("title") or "") >= 0.9:
                w = cand
                break
    if not w:
        return None
    b = w.get("biblio") or {}
    fp, lp = b.get("first_page") or "", b.get("last_page") or ""
    return {
        "source": "OpenAlex",
        "doi": clean_doi(w.get("doi") or ""),
        "title": w.get("title") or "",
        "authors": [(a.get("author") or {}).get("display_name", "") for a in w.get("authorships") or [] if (a.get("author") or {}).get("display_name")],
        "container": ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or "",
        "volume": b.get("volume") or "",
        "issue": b.get("issue") or "",
        "pages": f"{fp}-{lp}" if fp and lp and fp != lp else fp,
        "year_issued": w.get("publication_year"),
        "retracted": bool(w.get("is_retracted")),
    }


def _pages(s: str) -> str:
    return re.sub(r"\s*[–—−]\s*", "-", (s or "").strip())


def check_item(data: dict) -> dict:
    """Zotero 항목 data를 Crossref·OpenAlex와 대조한다.

    반환: {"status": ok|warn|fail|unknown, "sources": [...], "issues": [(level, text)], "suggest": {필드: 값}, "retracted": bool}
    """
    title = (data.get("title") or "").strip()
    doi = clean_doi(data.get("DOI") or "")
    creators = [c for c in data.get("creators", []) if c.get("creatorType") in ("author", None)] or data.get("creators", [])
    first = (creators[0].get("lastName") or creators[0].get("name") or "") if creators else ""
    zy = re.search(r"(1[89]|20)\d{2}", data.get("date") or "")
    zyear = int(zy.group(0)) if zy else None
    issues: list[tuple[str, str]] = []
    suggest: dict[str, str] = {}

    cr = crossref(doi, title, first)
    oa = openalex(doi or (cr or {}).get("doi", ""), title)
    if doi and not cr:
        if oa:
            issues.append(("info", f"DOI {doi}는 Crossref가 아닌 다른 기관에 등록된 DOI입니다(OpenAlex에서 확인)."))
        else:
            issues.append(("warn", f"DOI {doi}를 Crossref와 OpenAlex에서 찾지 못했습니다. DOI 오타일 수 있습니다."))
    rec = cr or oa
    sources = [r["source"] for r in (cr, oa) if r]
    if not rec:
        kind = data.get("itemType", "")
        if hangul(title) and not doi:
            issues.append(("info", "한글 제목으로는 Crossref·OpenAlex에서 찾지 못했습니다. 국내 문헌은 영문 제목으로만 등록된 경우가 많습니다. Zotero에 DOI를 넣으면 확인할 수 있습니다."))
            return {"status": "unknown", "sources": [], "issues": issues, "suggest": {}, "retracted": False}
        if kind == "journalArticle":
            issues.append(("fail", "Crossref와 OpenAlex 어디에서도 찾지 못했습니다. 제목·DOI를 확인하세요. 실제로 없는 문헌일 수 있습니다."))
            return {"status": "fail", "sources": [], "issues": issues, "suggest": {}, "retracted": False}
        issues.append(("info", "Crossref와 OpenAlex에 등록되지 않은 문헌입니다(학술대회·보고서·단행본은 흔한 일). 원문으로 직접 확인하세요."))
        return {"status": "unknown", "sources": [], "issues": issues, "suggest": {}, "retracted": False}

    # 제목·저자
    # 한쪽은 한글, 한쪽은 로마자로 적힌 경우는 글자를 비교할 수 없으므로 판정하지 않는다
    ts = similar(title, rec["title"])
    if hangul(title) != hangul(rec["title"]):
        issues.append(("info", f"제목의 표기 언어가 달라(한글 ↔ 영문) 비교하지 않았습니다. 등록된 제목: \"{rec['title'][:110]}\""))
    elif ts < 0.85:
        issues.append(("fail", f"제목이 다릅니다(유사도 {ts:.2f}). 등록된 제목: \"{rec['title'][:110]}\""))
    if first and rec["authors"]:
        if hangul(first) != hangul(rec["authors"][0]):
            issues.append(("info", f"저자 이름의 표기 언어가 달라(한글 ↔ 로마자) 비교하지 않았습니다. Zotero '{first}' ↔ {rec['source']} '{rec['authors'][0]}'"))
        elif norm(first) != norm(rec["authors"][0]) and norm(first) not in norm(rec["authors"][0]):
            issues.append(("fail", f"제1저자가 다릅니다. Zotero '{first}' ↔ {rec['source']} '{rec['authors'][0]}'"))
    if creators and rec["authors"] and len(creators) != len(rec["authors"]):
        issues.append(("warn", f"저자 수가 다릅니다. Zotero {len(creators)}명 ↔ {rec['source']} {len(rec['authors'])}명"))

    # 연도: 온라인 공개 연도와 인쇄본 연도가 다른 경우가 많다
    years = {y for y in (rec.get("year_print"), rec.get("year_online"), rec.get("year_issued"), (oa or {}).get("year_issued")) if y}
    yp, yo = rec.get("year_print"), rec.get("year_online")
    if zyear and years and zyear not in years:
        issues.append(("fail", f"연도가 다릅니다. Zotero {zyear} ↔ 등록된 연도 {sorted(years)}"))
    elif zyear and yp and yo and yp != yo:
        which = "온라인 공개" if zyear == yo else "인쇄본"
        mon = f" ({MONTHS[rec['month_print'] - 1]} {yp})" if rec.get("month_print") else ""
        issues.append(("info", f"Zotero의 {zyear}은 {which} 연도입니다. 온라인 공개 {yo}, 인쇄본 {yp}{mon}. 권·호로 인용하는 학술지는 보통 인쇄본 연도를 씁니다."))
    elif not zyear and years:
        suggest["date"] = str(yp or min(years))

    # 게재지·권·호·쪽
    zj = data.get("publicationTitle") or data.get("proceedingsTitle") or ""
    if cr and zj and rec["container"] and similar(zj, rec["container"]) < 0.75 and norm(rec["container"]) not in norm(zj) and norm(zj) not in norm(rec["container"]):
        issues.append(("warn", f"게재지 이름이 다릅니다. Zotero \"{zj[:60]}\" ↔ {rec['source']} \"{rec['container'][:60]}\""))
    for field, zkey, label in (("volume", "volume", "권"), ("issue", "issue", "호"), ("pages", "pages", "쪽")):
        zv, rv = _pages(str(data.get(zkey) or "")), _pages(str(rec.get(field) or "") or str((oa or {}).get(field) or ""))
        if zv and rv and zv != rv and not (field == "pages" and zv.split("-")[0] == rv.split("-")[0]):
            issues.append(("warn", f"{label}이(가) 다릅니다. Zotero {zv} ↔ 등록 {rv}"))
        elif not zv and rv:
            suggest[zkey] = rv + (" (논문 번호)" if field == "pages" and rec.get("article_number") == rv else "")
    if not doi and rec.get("doi"):
        suggest["DOI"] = rec["doi"]
    mon = rec.get("month_print") or rec.get("month_issued")
    if mon and not re.search(r"\d{4}[-/.]\d{1,2}|[A-Za-z]{3}", data.get("date") or ""):
        suggest["발행 월"] = MONTHS[mon - 1]

    retracted = bool((cr or {}).get("retracted") or (oa or {}).get("retracted"))
    if retracted:
        issues.append(("fail", "철회(retracted)된 논문으로 표시되어 있습니다. 인용 여부를 다시 판단하세요."))
    levels = {lv for lv, _ in issues}
    status = "fail" if "fail" in levels else ("warn" if "warn" in levels else "ok")
    return {"status": status, "sources": sources, "issues": issues, "suggest": suggest, "retracted": retracted}
