"""검색 출처: Zotero 로컬 API, Semantic Scholar, OpenAlex, Unpaywall.

모든 출처는 같은 모양의 논문 기록을 돌려준다.
{doi, title, authors[], year, venue, abstract, citations, type, pdf_urls[], zotero_key, citekey, s2_id, openalex_id, snippets[]}
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx

from .text import clean

UA = {"User-Agent": "SourceAnchor-MCP/0.1 (academic evidence finder)"}


class SourceError(RuntimeError):
    pass


class _Pacer:
    """출처별 최소 요청 간격."""

    def __init__(self):
        self.last: dict[str, float] = {}
        self.lock = threading.Lock()

    def wait(self, host: str, gap: float) -> None:
        with self.lock:
            t = self.last.get(host, 0.0) + gap - time.monotonic()
            if t > 0:
                time.sleep(t)
            self.last[host] = time.monotonic()


PACER = _Pacer()


def backoff(attempt: int, base: float = 1.0, cap: float = 16.0) -> float:
    """지수 백오프(1, 2, 4, 8 … 초)에 0~0.5초의 무작위 지연을 더한다."""
    import random

    return min(cap, base * (2 ** attempt)) + random.uniform(0, 0.5)


def get_json(url: str, params: dict | None = None, headers: dict | None = None, gap: float = 0.1, timeout: float = 25.0, retries: int = 3):
    host = urlparse(url).netloc
    for attempt in range(retries + 1):
        PACER.wait(host, gap)
        try:
            r = httpx.get(url, params=params, headers={**UA, **(headers or {})}, timeout=timeout, follow_redirects=True)
        except httpx.HTTPError as e:
            if attempt < retries:
                time.sleep(backoff(attempt))
                continue
            raise SourceError(f"{host}에 연결하지 못했습니다: {type(e).__name__}") from e
        if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
            wait = r.headers.get("Retry-After", "")
            time.sleep(float(wait) if wait.replace(".", "", 1).isdigit() else backoff(attempt))
            continue
        if r.status_code == 429:
            raise SourceError(f"{host}: 요청 한도 초과(429). {retries}번 다시 시도했지만 계속 막혔습니다. 잠시 뒤 다시 하거나 API 키를 확인하세요.")
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise SourceError(f"{host}: 응답 {r.status_code}")
        return r.json()
    return None


def norm_doi(s: str) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", s)
    return s


def norm_title(s: str) -> str:
    return re.sub(r"[^a-z0-9가-힣]", "", (s or "").lower())


# ======================================================================
# Zotero
# ======================================================================
class Zotero:
    def __init__(self, base: str = "http://localhost:23119", timeout: float = 10.0):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self._all: tuple[float, list[dict]] | None = None

    def _get(self, path: str, **params):
        try:
            r = httpx.get(f"{self.base}{path}", params=params, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise SourceError(
                f"Zotero에 연결할 수 없습니다({self.base}). Zotero를 켜고 설정 > 고급 > "
                "'이 컴퓨터의 다른 응용 프로그램이 Zotero와 통신하도록 허용'을 켜세요."
            ) from e
        if r.status_code != 200:
            raise SourceError(f"Zotero 로컬 API 응답 {r.status_code}: {path}")
        return r

    def ping(self) -> dict:
        try:
            r = self._get("/api/users/0/items/top", limit=1)
            return {"ok": True, "version": r.headers.get("X-Zotero-Version", ""), "items": int(r.headers.get("Total-Results", 0))}
        except SourceError as e:
            return {"ok": False, "error": str(e)}

    def all_items(self, max_age: float = 60.0) -> list[dict]:
        if self._all and time.time() - self._all[0] < max_age:
            return self._all[1]
        items, start = [], 0
        while True:
            r = self._get("/api/users/0/items/top", format="json", limit=100, start=start)
            batch = r.json()
            items.extend(batch)
            total = int(r.headers.get("Total-Results", len(items)))
            start += len(batch)
            if not batch or start >= total:
                break
        items = [i for i in items if i.get("data", {}).get("itemType") not in ("attachment", "note", "annotation")]
        self._all = (time.time(), items)
        return items

    def search(self, query: str, limit: int = 10) -> list[dict]:
        r = self._get("/api/users/0/items/top", q=query, qmode="everything", format="json", limit=limit)
        return [self.to_paper(i) for i in r.json() if i.get("data", {}).get("itemType") not in ("attachment", "note", "annotation")]

    @staticmethod
    def citekey_of(item: dict) -> str:
        d = item.get("data", {})
        if d.get("citationKey"):
            return d["citationKey"]
        m = re.search(r"Citation Key:\s*(\S+)", d.get("extra") or "")
        return m.group(1) if m else ""

    def find(self, ref: str) -> dict | None:
        ref = ref.strip().lstrip("@")
        low = ref.lower()
        doi = norm_doi(ref) if "10." in ref else ""
        for it in self.all_items():
            if it.get("key") == ref or self.citekey_of(it).lower() == low:
                return it
            if doi and norm_doi(it.get("data", {}).get("DOI", "")) == doi:
                return it
        return None

    def by_doi(self) -> dict[str, dict]:
        return {norm_doi(i["data"].get("DOI", "")): i for i in self.all_items() if i.get("data", {}).get("DOI")}

    def by_title(self) -> dict[str, dict]:
        return {norm_title(i["data"].get("title", "")): i for i in self.all_items() if i.get("data", {}).get("title")}

    def suggest(self, ref: str, n: int = 5) -> list[str]:
        import difflib

        keys = [self.citekey_of(i) for i in self.all_items() if self.citekey_of(i)]
        return difflib.get_close_matches(ref, keys, n=n, cutoff=0.4)

    def to_paper(self, item: dict) -> dict:
        d = item.get("data", {})
        names = [c.get("lastName") or c.get("name") or "" for c in d.get("creators", []) if c.get("creatorType") in ("author", None, "editor")]
        y = re.search(r"(19|20)\d{2}", d.get("date") or "")
        return {
            "doi": norm_doi(d.get("DOI", "")),
            "title": d.get("title", ""),
            "authors": [n for n in names if n],
            "year": int(y.group(0)) if y else None,
            "venue": d.get("publicationTitle") or d.get("proceedingsTitle") or d.get("conferenceName") or d.get("bookTitle") or "",
            "abstract": d.get("abstractNote", ""),
            "citations": None,
            "type": d.get("itemType", ""),
            "pdf_urls": [],
            "zotero_key": item.get("key"),
            "citekey": self.citekey_of(item),
            "snippets": [],
        }

    def _rpc(self, method: str, params: list):
        try:
            r = httpx.post(f"{self.base}/better-bibtex/json-rpc", json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1}, timeout=self.timeout)
            data = r.json()
        except Exception as e:
            raise SourceError("Better BibTeX JSON-RPC를 쓸 수 없습니다.") from e
        if "error" in data:
            raise SourceError(f"Better BibTeX 오류: {data['error']}")
        return data.get("result")

    def pdf_paths(self, zotero_key: str, citekey: str = "") -> list[Path]:
        paths: list[Path] = []
        if citekey:
            try:
                for att in self._rpc("item.attachments", [citekey]) or []:
                    p = att.get("path")
                    if p and p.lower().endswith(".pdf") and Path(p).is_file():
                        paths.append(Path(p))
            except SourceError:
                pass
        if paths:
            return paths
        try:
            children = self._get(f"/api/users/0/items/{zotero_key}/children", format="json").json()
        except SourceError:
            return paths
        for ch in children:
            d = ch.get("data", {})
            if d.get("itemType") == "attachment" and d.get("contentType") == "application/pdf":
                try:
                    url = self._get(f"/api/users/0/items/{ch['key']}/file/view/url").text.strip()
                    p = Path(unquote(urlparse(url).path).lstrip("/"))
                    if p.is_file():
                        paths.append(p)
                except SourceError:
                    continue
        return paths


def zotero_link(key: str) -> str:
    return f"zotero://select/library/items/{key}"


def zotero_pdf_link(attachment_key: str, page: int | None = None, annotation: str = "") -> str:
    """Zotero에서 PDF를 그 쪽(과 하이라이트)으로 바로 여는 링크."""
    q = []
    if page:
        q.append(f"page={page}")
    if annotation:
        q.append(f"annotation={annotation}")
    return f"zotero://open-pdf/library/items/{attachment_key}" + ("?" + "&".join(q) if q else "")


def zotero_attachment_keys(zot: "Zotero", zotero_key: str) -> set[str] | None:
    """Zotero 항목의 PDF 첨부 키들. 물어보지 못하면 None(그때는 판단하지 않는다)."""
    try:
        children = zot._get(f"/api/users/0/items/{zotero_key}/children", format="json").json()
    except (SourceError, ValueError, AttributeError):
        return None
    return {ch["key"] for ch in children
            if ch.get("data", {}).get("itemType") == "attachment" and ch.get("data", {}).get("contentType") == "application/pdf"}


def zotero_attachment_for(zot: "Zotero", zotero_key: str, path: Path) -> str:
    """Zotero 항목의 PDF 첨부 중 path와 같은 파일의 첨부 키. 못 찾으면 ''."""
    try:
        children = zot._get(f"/api/users/0/items/{zotero_key}/children", format="json").json()
    except (SourceError, ValueError, AttributeError):
        return ""
    pdfs = [ch for ch in children if ch.get("data", {}).get("itemType") == "attachment" and ch.get("data", {}).get("contentType") == "application/pdf"]
    for ch in pdfs:
        name = ch.get("data", {}).get("filename") or ""
        if name and name == path.name:
            return ch["key"]
    return pdfs[0]["key"] if len(pdfs) == 1 else ""


# ======================================================================
# Semantic Scholar
# ======================================================================
S2 = "https://api.semanticscholar.org/graph/v1"
S2_FIELDS = "title,year,authors,venue,externalIds,abstract,citationCount,openAccessPdf,publicationTypes"


def _s2_headers(key: str) -> dict:
    return {"x-api-key": key} if key else {}


def _s2_paper(p: dict) -> dict:
    ext = p.get("externalIds") or {}
    oa = (p.get("openAccessPdf") or {}).get("url") or ""
    return {
        "doi": norm_doi(ext.get("DOI", "")),
        "title": p.get("title") or "",
        "authors": [n.split()[-1] for n in (a.get("name", "") if isinstance(a, dict) else str(a) for a in (p.get("authors") or [])) if n.strip()],
        "year": p.get("year"),
        "venue": p.get("venue") or "",
        "abstract": p.get("abstract") or "",
        "citations": p.get("citationCount"),
        "type": ",".join(p.get("publicationTypes") or []),
        "pdf_urls": [oa] if oa else [],
        "s2_id": p.get("paperId") or (str(p.get("corpusId")) if p.get("corpusId") else ""),
        "arxiv": ext.get("ArXiv", ""),
        "snippets": [],
    }


def s2_search(query: str, key: str = "", limit: int = 10, years: str = "") -> list[dict]:
    params = {"query": query, "limit": limit, "fields": S2_FIELDS}
    if years:
        params["year"] = years
    j = get_json(f"{S2}/paper/search", params, _s2_headers(key), gap=1.1)
    return [_s2_paper(p) for p in (j or {}).get("data", []) or []]


def s2_snippets(query: str, key: str = "", limit: int = 10, years: str = "") -> list[dict]:
    """본문 발췌 검색. 결과마다 논문 하나와 발췌 하나."""
    params = {"query": query, "limit": limit}
    if years:
        params["year"] = years
    j = get_json(f"{S2}/snippet/search", params, _s2_headers(key), gap=1.1)
    out = []
    for row in (j or {}).get("data", []) or []:
        sn, p = row.get("snippet") or {}, row.get("paper") or {}
        paper = _s2_paper(p)
        if not paper["title"]:
            continue
        txt = clean(sn.get("text") or "")
        if txt:
            paper["snippets"] = [{"text": txt, "section": sn.get("section") or sn.get("snippetKind") or ""}]
        out.append(paper)
    return out


# ======================================================================
# OpenAlex
# ======================================================================
OA = "https://api.openalex.org"
OA_SELECT = "id,doi,title,publication_year,authorships,primary_location,cited_by_count,best_oa_location,open_access,type,abstract_inverted_index"


def _oa_params(key: str, **kw) -> dict:
    p = {k: v for k, v in kw.items() if v not in (None, "")}
    if key:
        p["api_key"] = key
    return p


def _abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    pos = []
    for w, idx in inv.items():
        for i in idx:
            pos.append((i, w))
    return " ".join(w for _, w in sorted(pos))


def _oa_work(w: dict) -> dict:
    pl = w.get("primary_location") or {}
    src = pl.get("source") or {}
    urls = []
    for loc in (w.get("best_oa_location") or {}, pl):
        if loc and loc.get("pdf_url"):
            urls.append(loc["pdf_url"])
    return {
        "doi": norm_doi(w.get("doi") or ""),
        "title": w.get("title") or "",
        "authors": [((a.get("author") or {}).get("display_name") or "").split()[-1] for a in (w.get("authorships") or []) if (a.get("author") or {}).get("display_name")],
        "year": w.get("publication_year"),
        "venue": src.get("display_name") or "",
        "abstract": _abstract(w.get("abstract_inverted_index")),
        "citations": w.get("cited_by_count"),
        "type": w.get("type") or "",
        "pdf_urls": list(dict.fromkeys(urls)),
        "openalex_id": (w.get("id") or "").rsplit("/", 1)[-1],
        "snippets": [],
    }


def oa_search(query: str, key: str = "", limit: int = 10, filters: list[str] | None = None, sort: str = "") -> list[dict]:
    params = _oa_params(key, search=query, per_page=limit, select=OA_SELECT, filter=",".join(filters or []), sort=sort)
    j = get_json(f"{OA}/works", params, gap=0.12)
    return [_oa_work(w) for w in (j or {}).get("results", []) or []]


def oa_filter(filters: list[str], key: str = "", limit: int = 50, sort: str = "", search: str = "") -> list[dict]:
    params = _oa_params(key, filter=",".join(filters), per_page=limit, select=OA_SELECT, sort=sort, search=search)
    j = get_json(f"{OA}/works", params, gap=0.12)
    return [_oa_work(w) for w in (j or {}).get("results", []) or []]


def oa_work(ref: str, key: str = "") -> dict | None:
    """DOI 또는 OpenAlex ID(W…)로 작품 하나. referenced_works 포함."""
    ref = ref.strip()
    path = f"https://doi.org/{norm_doi(ref)}" if "10." in ref else ref.rsplit("/", 1)[-1]
    j = get_json(f"{OA}/works/{path}", _oa_params(key, select=OA_SELECT + ",referenced_works"), gap=0.12)
    if not j:
        return None
    w = _oa_work(j)
    w["referenced_works"] = [r.rsplit("/", 1)[-1] for r in j.get("referenced_works") or []]
    return w


def oa_status(key: str = "") -> dict:
    try:
        j = httpx.get(f"{OA}/works", params=_oa_params(key, per_page=1, select="id"), headers=UA, timeout=15).json()
        notice = (j.get("meta") or {}).get("notice") or ""
        return {"ok": True, "shared": "No API key" in notice}
    except Exception as e:  # pragma: no cover - 네트워크
        return {"ok": False, "error": type(e).__name__}


def s2_status(key: str = "") -> dict:
    """키가 받아들여지는지(403이 아닌지)와 지금 응답하는지를 본다. 429면 백오프로 두 번 더 시도한다."""
    for attempt in range(3):
        try:
            PACER.wait("api.semanticscholar.org", 1.1)
            r = httpx.get(f"{S2}/paper/search", params={"query": "gnss", "limit": 1, "fields": "title"}, headers={**UA, **_s2_headers(key)}, timeout=15)
        except Exception as e:  # pragma: no cover
            return {"ok": False, "error": type(e).__name__}
        if r.status_code != 429:
            return {"ok": r.status_code == 200, "code": r.status_code}
        time.sleep(backoff(attempt))
    return {"ok": False, "code": 429}


# ======================================================================
# Unpaywall
# ======================================================================
def unpaywall_pdfs(doi: str, email: str) -> list[str]:
    if not (doi and email):
        return []
    try:
        j = get_json(f"https://api.unpaywall.org/v2/{doi}", {"email": email}, gap=0.1, retries=0)
    except SourceError:
        return []
    if not j:
        return []
    urls = []
    for loc in [j.get("best_oa_location") or {}] + (j.get("oa_locations") or []):
        if loc and loc.get("url_for_pdf"):
            urls.append(loc["url_for_pdf"])
    return list(dict.fromkeys(urls))
