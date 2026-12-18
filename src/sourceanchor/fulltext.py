"""원문 확보: Zotero PDF → 공개(OA) PDF → 검색 서비스의 본문 발췌 → 초록.

합법적인 원문만 연다: 사용자의 Zotero 첨부 파일, 그리고 검색 API가 공개 원문이라고 알려 준 주소.
결과는 페이지 목록으로 캐시한다. [{page, label, text}]
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import httpx

from .sources import UA, SourceError, Zotero, unpaywall_pdfs

LEVEL_KO = {"fulltext": "전문", "snippet": "본문 발췌", "abstract": "초록만", "none": "원문 없음"}


def paper_key(p: dict) -> str:
    base = p.get("doi") or p.get("openalex_id") or p.get("s2_id") or p.get("zotero_key") or p.get("title", "")
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def pdf_pages(path: Path) -> list[dict]:
    import pymupdf as fitz

    pages = []
    with fitz.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            blocks = [b[4] for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
            try:
                label = page.get_label() or ""
            except Exception:  # pragma: no cover
                label = ""
            pages.append({"page": i, "label": label, "text": "\n\n".join(blocks)})
    return cut_references(pages)


REF_WORDS = {"references", "bibliography", "참고문헌", "workscited", "literaturecited", "referencesandnotes", "referencelist"}


def _ref_heading_pos(text: str) -> int:
    """'References', 'R E F E R E N C E S', '7. REFERENCES', '참 고 문 헌' 같은 제목 줄의 시작 위치. 없으면 -1."""
    pos, found = 0, -1
    for line in text.splitlines(keepends=True):
        key = re.sub(r"^[\dⅠⅡⅢⅣⅤⅥⅦⅧIVX]+[.)]?\s*", "", line.strip())
        key = re.sub(r"\s+", "", key).lower()
        if key in REF_WORDS:
            found = pos
        pos += len(line)
    return found


def cut_references(pages: list[dict]) -> list[dict]:
    """문서 뒤쪽 60% 안의 마지막 '참고문헌' 제목부터 잘라 낸다."""
    if len(pages) < 3:
        return pages
    start = int(len(pages) * 0.4)
    for idx in range(len(pages) - 1, start - 1, -1):
        cut = _ref_heading_pos(pages[idx]["text"])
        if cut >= 0:
            pages = pages[: idx + 1]
            pages[idx] = {**pages[idx], "text": pages[idx]["text"][:cut]}
            break
    return pages


def _download(url: str, dest: Path, max_mb: int) -> bool:
    try:
        with httpx.stream("GET", url, headers={**UA, "Accept": "application/pdf"}, timeout=30, follow_redirects=True) as r:
            if r.status_code != 200:
                return False
            size, chunks = 0, []
            for chunk in r.iter_bytes():
                size += len(chunk)
                if size > max_mb * 1024 * 1024:
                    return False
                chunks.append(chunk)
        data = b"".join(chunks)
        if not data.startswith(b"%PDF"):
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return True
    except httpx.HTTPError:
        return False


def _usable(pages: list[dict]) -> bool:
    return sum(len(p["text"]) for p in pages) > 1500


def _looks_scanned(pages: list[dict]) -> bool:
    """쪽은 있는데 글자가 거의 없으면 스캔(이미지) PDF로 본다."""
    return bool(pages) and sum(len(p["text"]) for p in pages) < 80 * len(pages)


# ---------- OCR (선택) ----------
OCR = {"mode": "auto", "langs": "eng+kor"}  # 서버가 설정에서 채운다


def ocr_available() -> str:
    """OCRmyPDF 실행 파일 경로. 없으면 ''."""
    import shutil

    return shutil.which("ocrmypdf") or ""


def ocr_pdf(path: Path, cache_dir: Path) -> Path | None:
    """스캔 PDF에 글자층을 입힌 사본을 만든다(OCRmyPDF). 원본은 건드리지 않는다. 실패하거나 설치돼 있지 않으면 None."""
    import subprocess

    exe = ocr_available()
    if OCR["mode"] == "off" or not exe:
        return None
    out = cache_dir / "ocr" / f"{hashlib.sha1(str(path).encode()).hexdigest()[:16]}.pdf"
    if out.is_file():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    for langs in dict.fromkeys([OCR["langs"], "eng"]):
        try:
            r = subprocess.run([exe, "--skip-text", "-l", langs, "--output-type", "pdf", str(path), str(out)],
                               capture_output=True, timeout=900)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode == 0 and out.is_file():
            return out
    return None


def _read_pdf(path: Path, cache_dir: Path) -> tuple[list[dict], dict]:
    """PDF 쪽 목록과 부가 정보. 글자층이 없으면 OCR을 시도한다."""
    pages = pdf_pages(path)
    if _usable(pages) or not _looks_scanned(pages):
        return pages, {}
    done = ocr_pdf(path, cache_dir)
    if done:
        return pdf_pages(done), {"ocr_pdf": str(done)}
    return pages, {"scanned": str(path)}


def acquire(p: dict, cache_dir: Path, zot: Zotero | None, email: str = "", max_mb: int = 40, refresh: bool = False) -> dict:
    """{level, origin, pages, (attachment|pdf_url|ocr_pdf|scanned)}. cache_dir/<key>.json에 저장한다."""
    key = paper_key(p)
    cpath = cache_dir / "texts" / f"{key}.json"
    if cpath.is_file() and not refresh:
        cached = json.loads(cpath.read_text(encoding="utf-8"))
        # 발췌·초록만 있던 논문은 그 뒤 Zotero에 PDF가 생겼을 수 있으므로 다시 본다
        # 같은 DOI의 예전 Zotero 항목(지운 항목 포함)에서 읽어 둔 캐시면 첨부 키가 지금 항목의 것이 아니다 → 다시 읽는다
        stale = False
        if cached.get("attachment") and zot and p.get("zotero_key"):
            from .sources import zotero_attachment_keys

            keys = zotero_attachment_keys(zot, p["zotero_key"])
            stale = keys is not None and cached["attachment"] not in keys
        if not stale and (cached.get("level") == "fulltext" or not p.get("zotero_key")):
            return cached
    result = {"level": "none", "origin": "", "pages": []}
    scanned = ""
    # 1) Zotero PDF
    if zot and p.get("zotero_key"):
        try:
            for path in zot.pdf_paths(p["zotero_key"], p.get("citekey", "")):
                pages, extra = _read_pdf(path, cache_dir)
                if _usable(pages):
                    from .sources import zotero_attachment_for

                    ocr = " · OCR" if extra.get("ocr_pdf") else ""
                    result = {"level": "fulltext", "origin": f"Zotero PDF ({path.name}){ocr}", "pages": pages,
                              "attachment": zotero_attachment_for(zot, p["zotero_key"], path), **extra}
                    break
                scanned = scanned or extra.get("scanned", "")
        except (SourceError, RuntimeError, ValueError):
            pass
    # 2) 공개 PDF
    if result["level"] == "none":
        urls = list(p.get("pdf_urls") or [])
        if p.get("arxiv"):
            urls.append(f"https://arxiv.org/pdf/{p['arxiv']}")
        if p.get("doi") and email:
            urls += unpaywall_pdfs(p["doi"], email)
        for url in dict.fromkeys(urls):
            dest = cache_dir / "pdf" / f"{hashlib.sha1(url.encode()).hexdigest()[:16]}.pdf"
            if dest.is_file() or _download(url, dest, max_mb):
                try:
                    pages, extra = _read_pdf(dest, cache_dir)
                except Exception:
                    continue
                if _usable(pages):
                    ocr = " · OCR" if extra.get("ocr_pdf") else ""
                    result = {"level": "fulltext", "origin": f"공개 원문 {url}{ocr}", "pages": pages, "pdf_url": url, "pdf_path": str(dest), **extra}
                    break
                scanned = scanned or extra.get("scanned", "")
    # 3) 본문 발췌
    if result["level"] == "none" and p.get("snippets"):
        result = {
            "level": "snippet",
            "origin": "Semantic Scholar 본문 발췌",
            "pages": [{"page": None, "label": s.get("section", ""), "text": s["text"]} for s in p["snippets"]],
        }
    # 4) 초록 (발췌가 있어도 초록은 덧붙인다)
    if p.get("abstract"):
        if result["level"] == "none":
            result = {"level": "abstract", "origin": "초록", "pages": []}
        if result["level"] in ("abstract", "snippet"):
            result["pages"] = [{"page": None, "label": "초록", "text": p["abstract"]}] + result["pages"]
    if scanned and result["level"] != "fulltext":
        # 스캔 PDF인데 OCR을 못 했다: 사용자가 직접 확인해야 한다는 표시를 남긴다
        result["scanned"] = scanned
    cpath.parent.mkdir(parents=True, exist_ok=True)
    cpath.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def load(cache_dir: Path, key: str) -> dict | None:
    cpath = cache_dir / "texts" / f"{key}.json"
    return json.loads(cpath.read_text(encoding="utf-8")) if cpath.is_file() else None


def page_ref(page: int | None, label: str | None) -> str:
    if page is None:
        return label or "쪽 없음"
    if label and label != str(page):
        return f"p. {label} (PDF {page}쪽)"
    return f"p. {page}"
