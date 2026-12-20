"""여러 출처 검색 → 합치기 → 순위 → 원문 확보 → 후보 구절."""

from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import fulltext, sources as src
from .config import Config
from .sources import SourceError, Zotero, norm_title
from .text import expand_query, rank_passages, tokens


def _merge_into(a: dict, b: dict) -> None:
    for k in ("doi", "title", "venue", "abstract", "year", "zotero_key", "citekey", "s2_id", "openalex_id", "arxiv", "type"):
        if not a.get(k) and b.get(k):
            a[k] = b[k]
    if len(b.get("authors") or []) > len(a.get("authors") or []):
        a["authors"] = b["authors"]
    if a.get("citations") is None and b.get("citations") is not None:
        a["citations"] = b["citations"]
    a["pdf_urls"] = list(dict.fromkeys((a.get("pdf_urls") or []) + (b.get("pdf_urls") or [])))
    seen = {s["text"] for s in a.get("snippets") or []}
    a["snippets"] = (a.get("snippets") or []) + [s for s in b.get("snippets") or [] if s["text"] not in seen]


class Pool:
    """중복을 합쳐 가며 후보를 모은다. 출처별 순위로 RRF 점수를 매긴다."""

    def __init__(self):
        self.items: list[dict] = []
        self.by_doi: dict[str, dict] = {}
        self.by_title: dict[str, dict] = {}

    def add(self, p: dict, source: str, rank: int) -> dict:
        doi, tkey = p.get("doi") or "", norm_title(p.get("title", ""))
        hit = (self.by_doi.get(doi) if doi else None) or (self.by_title.get(tkey) if len(tkey) > 15 else None)
        if hit is None:
            hit = {**p, "hits": {}}
            self.items.append(hit)
        else:
            _merge_into(hit, p)
        prev = hit["hits"].get(source)
        hit["hits"][source] = min(prev, rank) if prev is not None else rank
        if hit.get("doi"):
            self.by_doi[hit["doi"]] = hit
        if len(norm_title(hit.get("title", ""))) > 15:
            self.by_title[norm_title(hit["title"])] = hit
        return hit


def score(p: dict, venues: list[str], year_from: int | None, year_to: int | None) -> float:
    s = sum(1.0 / (60 + r) for r in p["hits"].values())
    if p.get("snippets"):
        s += 0.004
    if p.get("zotero_key"):
        s += 0.006
    v = (p.get("venue") or "").lower()
    if any(x in v for x in venues):
        s += 0.004
    y = p.get("year")
    if y and ((year_from and y < year_from) or (year_to and y > year_to)):
        s -= 1.0
    return s


def gather(cfg: Config, zot: Zotero | None, queries: list[str], year_from: int | None = None, year_to: int | None = None) -> tuple[Pool, list[tuple]]:
    """출처마다 검색한다. 두 번째 값은 [(출처, 건수, 오류)]."""
    pool, report = Pool(), []
    n = int(cfg.papers_per_query)
    years = f"{year_from or ''}-{year_to or ''}" if (year_from or year_to) else ""
    oa_filters = []
    if year_from:
        oa_filters.append(f"from_publication_date:{year_from}-01-01")
    if year_to:
        oa_filters.append(f"to_publication_date:{year_to}-12-31")
    use = set(cfg.sources or [])
    if "zotero" in use and zot:
        cnt, err = 0, ""
        for q in queries:
            try:
                for i, p in enumerate(zot.search(q, limit=n)):
                    pool.add(p, "zotero", i)
                    cnt += 1
            except (SourceError, ValueError, KeyError, TypeError, AttributeError) as e:  # 응답 형식이 달라도 다른 출처는 계속
                err = str(e)
                break
        report.append(("Zotero", cnt, err))
    if "semantic_scholar" in use:
        cnt, err = 0, ""
        for q in queries:
            try:
                for i, p in enumerate(src.s2_search(q, cfg.s2_api_key, n, years)):
                    pool.add(p, "s2", i)
                    cnt += 1
                for i, p in enumerate(src.s2_snippets(q, cfg.s2_api_key, n, years)):
                    pool.add(p, "s2_snippet", i)
                    cnt += 1
            except (SourceError, ValueError, KeyError, TypeError, AttributeError) as e:  # 응답 형식이 달라도 다른 출처는 계속
                err = str(e)  # 한 검색어가 막혀도 나머지 검색어는 계속 찾는다
                continue
        report.append(("Semantic Scholar", cnt, err))
    if "openalex" in use:
        cnt, err = 0, ""
        for q in queries:
            try:
                for i, p in enumerate(src.oa_search(q, cfg.openalex_api_key, n, oa_filters)):
                    pool.add(p, "openalex", i)
                    cnt += 1
            except (SourceError, ValueError, KeyError, TypeError, AttributeError) as e:  # 응답 형식이 달라도 다른 출처는 계속
                err = str(e)
                break
        report.append(("OpenAlex", cnt, err))
    # 다른 출처에서 찾은 논문이 Zotero에 이미 있으면 연결한다(PDF를 쓰기 위해)
    if zot:
        try:
            dmap, tmap = zot.by_doi(), zot.by_title()
            for p in pool.items:
                if p.get("zotero_key"):
                    continue
                it = (dmap.get(p.get("doi")) if p.get("doi") else None) or tmap.get(norm_title(p.get("title", "")))
                if it:
                    p["zotero_key"], p["citekey"] = it["key"], Zotero.citekey_of(it)
        except SourceError:
            pass
    return pool, report


def query_words(cfg: Config, sentence_en: str, queries: list[str], synonyms: dict) -> list[str]:
    words = tokens(" ".join(queries) + " " + (sentence_en or ""))
    return expand_query(words, synonyms)


def acquire_all(cfg: Config, zot: Zotero | None, papers: list[dict], qwords: list[str], k: int = 2) -> None:
    """원문을 확보하고 후보 구절을 붙인다(제자리 수정)."""
    cache = cfg.data_path

    def one(p: dict) -> None:
        t = fulltext.acquire(p, cache, zot, cfg.unpaywall_email, int(cfg.max_pdf_mb))
        p["key"] = fulltext.paper_key(p)
        p["level"], p["origin"] = t["level"], t["origin"]
        p["passages"] = rank_passages(t["pages"], qwords, k) if t["pages"] else []
        if not p["passages"] and t["level"] == "abstract" and p.get("abstract"):
            p["passages"] = [{"page": None, "label": "초록", "text": p["abstract"][:900], "score": 0}]

    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(one, papers))


def strip_for_ledger(p: dict) -> dict:
    keep = ("doi", "title", "authors", "year", "venue", "citations", "type", "zotero_key", "citekey", "s2_id", "openalex_id", "key", "level", "origin", "hits", "concept", "layer")
    out = {k: p.get(k) for k in keep if p.get(k) not in (None, "", [], {})}
    if p.get("abstract"):
        out["abstract"] = p["abstract"][:1200]
    return out


def this_year() -> int:
    return dt.date.today().year


def cache_path(cfg: Config) -> Path:
    return cfg.data_path


def report_short(report: list[tuple]) -> str:
    """검색 기록용 요약: 'OpenAlex 20건 · Semantic Scholar 6건 (Semantic Scholar 일부 건너뜀)'"""
    ok = [f"{n} {c}건" for n, c, e in report if not e or c]
    skipped = [n + (" 일부" if c else "") for n, c, e in report if e]
    return " · ".join(ok) + (f" ({', '.join(skipped)} 건너뜀)" if skipped else "")


def report_long(report: list[tuple]) -> str:
    return " · ".join(f"{n} {c}건" + (f" (일부 건너뜀: {e})" if e and c else f" (건너뜀: {e})" if e else "") for n, c, e in report)
