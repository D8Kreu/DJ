"""원고 읽기와 점검(수치 근거, 인용·참고문헌 대조, 학술지 규정: JANT · JPNT).

모두 정규식 기반의 어림 규칙이다. 결과는 '후보'이며 사람이 최종 확인한다.
"""

from __future__ import annotations

import re
from pathlib import Path

from .verify import parse_number

REF_HEAD = re.compile(r"^\s*(#+\s*)?(REFERENCES?|References?|참고\s*문헌)\s*$")
MONTH_WORDS = {
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
    "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
}
NOT_AUTHORS = MONTH_WORDS | {
    "fig", "figs", "figure", "table", "tables", "eq", "eqs", "equation", "section", "sec", "vol", "no", "doy",
    "in", "since", "during", "from", "until", "by", "of", "and", "the", "for", "on", "to", "version", "week",
    "copyright", "received", "revised", "accepted", "published", "year", "day", "issue", "volume",
}
UNITS = r"%|‰|mm|cm|km|m/s|m|ns|ms|μs|µs|s|min|h|Hz|kHz|MHz|GHz|dB|dBm|deg|°|rad|σ|sigma|개|편|회|일|주|분|초|시간|배"


class ManuscriptError(RuntimeError):
    pass


# ---------- 읽기 ----------
def read_paragraphs(path: str) -> list[str]:
    p = Path(path)
    if not p.is_file():
        raise ManuscriptError(f"원고 파일이 없습니다: {path}")
    ext = p.suffix.lower()
    if ext in (".md", ".txt"):
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        return [ln.strip() for ln in text.splitlines() if ln.strip()]
    if ext == ".docx":
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        doc = docx.Document(str(p))
        out: list[str] = []
        for child in doc.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                t = Paragraph(child, doc).text.strip()
                if t:
                    out.append(t)
            elif tag == "tbl":
                for row in Table(child, doc).rows:
                    cells = []
                    for c in row.cells:
                        t = c.text.strip()
                        if t and (not cells or cells[-1] != t):
                            cells.append(t)
                    if cells:
                        out.append(" | ".join(cells))
        return out
    if ext == ".pdf":
        import pymupdf as fitz

        out = []
        with fitz.open(p) as doc:
            for page in doc:
                for block in page.get_text("blocks"):
                    t = re.sub(r"\s*\n\s*", " ", block[4]).strip()
                    if t:
                        out.append(t)
        return out
    raise ManuscriptError(
        f"{ext} 형식은 직접 읽지 못합니다. 한글(.hwp)은 PDF나 docx로 내보낸 파일을 지정하세요. 지원: .docx .md .txt .pdf"
    )


def split_refs(paras: list[str]) -> tuple[list[str], list[str]]:
    idx = None
    for i, t in enumerate(paras):
        if REF_HEAD.match(t):
            idx = i
    if idx is None:
        return paras, []
    return paras[:idx], paras[idx + 1 :]


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。])\s+(?=[A-Z가-힣(\[\"'])|(?<=다\.)\s+", text)
    return [s.strip() for s in parts if s.strip()]


# ---------- 수치 ----------
NUM = re.compile(
    r"(?<![\w.\-/])([-−+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-−+]?\d+\.\d+|[-−+]?\d+)"
    r"(\s?[×x]\s?10\s?\^?\s?[-−+]?\d+)?"
    rf"(\s?(?:{UNITS})(?![A-Za-z]))?"
)
SKIP_BEFORE = re.compile(
    r"(Figs?\.?|Figures?|Tables?|Eqs?\.?|Equations?|Sections?|Sec\.|Chapter|Vol\.|No\.|pp?\.|그림|표|식|수식|절|장|\[|et al\.|&)\s*\(?$",
    re.I,
)


def extract_numbers(body: list[str]) -> list[dict]:
    """검증 대상 수치 후보: 소수, 단위 붙은 수, 천 단위 쉼표 수."""
    found = []
    for para in body:
        clean = re.sub(r"https?://\S+|10\.\d{4,}/\S+", " ", para)
        clean = re.sub(r"\b(19|20)\d{2}[-./]\d{1,2}[-./]\d{1,2}\b", " ", clean)  # 날짜
        clean = re.sub(r"(19|20)\d{2}\s?년|\d{1,2}\s?월(\s?\d{1,2}\s?일)?", " ", clean)  # 한글 날짜
        for sent in sentences(clean):
            for m in NUM.finditer(sent):
                num, sci, unit = m.group(1), m.group(2) or "", (m.group(3) or "").strip()
                before = sent[: m.start()]
                if SKIP_BEFORE.search(before[-14:]):
                    continue
                is_decimal = "." in num
                is_grouped = "," in num
                if not (is_decimal or is_grouped or unit or sci):
                    continue
                digits = num.lstrip("+-−")
                if not is_decimal and not unit and re.fullmatch(r"(19|20)\d{2}", digits):
                    continue
                if re.match(r"^\s*\d+(\.\d+)*\.?\s", sent) and m.start() < 6 and not unit:
                    continue  # 절 번호
                try:
                    val = parse_number(num + sci.replace(" ", ""))
                except ValueError:
                    continue
                found.append({"text": (num + sci).strip(), "unit": unit, "value": val, "sentence": sent[:220]})
    return found


def match_claims(numbers: list[dict], claims: list[dict]) -> tuple[list[dict], list[dict]]:
    """수치를 등록된 주장과 대조한다. (근거 있음, 근거 없음)"""
    index: dict[str, list[dict]] = {}
    for c in claims:
        vals = set()
        if c.get("value"):
            vals.add(str(c["value"]).replace(",", "").replace("−", "-").strip())
        for m in NUM.finditer(c.get("statement", "")):
            vals.add(m.group(1).replace(",", "").replace("−", "-"))
        for v in vals:
            index.setdefault(v, []).append(c)
    backed, unbacked, seen = [], [], set()
    for n in numbers:
        key = n["text"].replace(",", "").replace("−", "-")
        key = re.sub(r"\s?[×x]\s?10\s?\^?\s?", "x10^", key) if re.search(r"[×x]", key) else key
        sig = (key, n["unit"])
        if sig in seen:
            continue
        seen.add(sig)
        hit = index.get(key) or index.get(key.lstrip("+"))
        if hit:
            backed.append({**n, "claims": hit})
        else:
            unbacked.append(n)
    return backed, unbacked


# ---------- 인용 ----------
NAME = r"[A-Z][A-Za-z'’\-]+(?:\s(?:van|von|de|der|El|Al)\s[A-Z][A-Za-z'’\-]+)?"
CITE = re.compile(
    rf"({NAME})"
    rf"(?:,\s{NAME})*"
    rf"(?:,?\s&\s{NAME}|\set\.?\sal\.?,?)?"
    r"\s\(?((?:19|20)\d{2}[a-z]?)((?:,\s?(?:(?:19|20)\d{2})?[a-z]?(?=[,)\s]))*)"
)
NUMERIC_CITE = re.compile(r"\[\d+(?:\s?[-–,]\s?\d+)*\]")


def extract_citations(body: list[str]) -> set[tuple[str, str]]:
    cites = set()
    for para in body:
        for m in CITE.finditer(para):
            name = m.group(1)
            first = name.split()[-1] if " " in name and name.split()[0] in ("van", "von", "de", "der") else name
            if first.lower().strip(".") in NOT_AUTHORS:
                continue
            years = [m.group(2)]
            for extra in re.findall(r"(?:19|20)\d{2}[a-z]?|(?<=,)\s?[a-z]\b", m.group(3) or ""):
                e = extra.strip()
                years.append(e if len(e) > 1 else m.group(2)[:4] + e)
            for y in years:
                cites.add((first, y))
    return cites


def parse_references(refs: list[str]) -> list[dict]:
    """참고문헌 항목에서 번호(있으면), 제1저자 성, 연도를 읽는다. 번호식(IEEE)과 저자-연도식을 모두 처리한다."""
    out = []
    stop = re.compile(r"^\s*(APPENDIX|Appendix|부록|Fig\.|Table|저자\s*(소개|약력))")
    if any(re.match(r"^\[\d+\]", r) for r in refs):
        # 번호식 목록: 번호 없이 이어지는 줄(PDF의 줄바꿈)은 앞 항목에 붙인다
        merged: list[str] = []
        for r in refs:
            if stop.match(r):
                break
            if re.match(r"^\[\d+\]", r) or not merged:
                merged.append(r)
            else:
                merged[-1] += " " + r
        refs = merged
    for r in refs:
        if stop.match(r):
            break
        m = re.match(r"^\[(\d+)\]\s*(.*)$", r)
        num = int(m.group(1)) if m else None
        head = m.group(2) if m else r
        cut = re.split(r"\bDOI\b|Retrieved from|Available:|https?://", head)[0]
        years = re.findall(r"\b((?:19|20)\d{2}[a-z]?)\b", cut)
        if not years and num is None:
            continue
        year = (years[-1] if num is not None else years[0]) if years else ""
        first = re.split(r",|&|\sand\s", head, maxsplit=1)[0].strip()
        if " " in first and re.fullmatch(r"(?:[A-Z]\.-?)+", first.split()[0]):
            first = first.split()[-1]  # 'K. Wang' 형태(IEEE식)
        else:
            first = re.split(r"\.\s(?=[A-Z])", first, maxsplit=1)[0].strip()  # 'Organization. Title [Internet]' 형태
        out.append({"num": num, "first": first, "year": year, "text": r})
    return out


# ---------- 번호식 인용 ----------
_NUM_CITE = re.compile(r"\[(\d+)\]\s?[-–~]\s?\[(\d+)\]|\[(\d+(?:\s?[,\-–]\s?\d+)*)\]")


def extract_numeric_citations(body: list[str]) -> dict:
    """본문의 [n] 인용을 읽는다. {'order': 처음 나온 순서, 'cited': 집합, 'nonstandard': 규정과 다른 표기}"""
    order: list[int] = []
    nonstandard: list[str] = []
    for para in body:
        if re.match(r"^\[\d+\]\s", para):  # 참고문헌 항목처럼 생긴 줄
            continue
        for m in _NUM_CITE.finditer(para):
            if m.group(1):
                nums = list(range(int(m.group(1)), int(m.group(2)) + 1))
            else:
                inner = m.group(3)
                nums = []
                for part in re.split(r"\s?,\s?", inner):
                    r2 = re.split(r"\s?[-–]\s?", part)
                    if len(r2) == 2 and r2[0].isdigit() and r2[1].isdigit():
                        nums.extend(range(int(r2[0]), int(r2[1]) + 1))
                    elif part.strip().isdigit():
                        nums.append(int(part))
                if not inner.strip().isdigit():
                    nonstandard.append(m.group(0))
            for n in nums:
                if n not in order and 0 < n < 1000:
                    order.append(n)
        for m in re.finditer(r"\[\d+\],\[\d+\]", para):
            nonstandard.append(m.group(0) + " (쉼표 뒤 띄어쓰기)")
    return {"order": order, "cited": set(order), "nonstandard": nonstandard}


def compare_numeric(cit: dict, refs: list[dict]) -> dict:
    nums = {r["num"] for r in refs if r["num"] is not None}
    first_violation = ""
    seen_max = 0
    for n in cit["order"]:
        if n > seen_max + 1:
            first_violation = f"[{n}]이 [{seen_max + 1}]보다 먼저 인용됨"
            break
        seen_max = max(seen_max, n)
    return {
        "missing_in_refs": sorted(cit["cited"] - nums),
        "uncited_refs": [r for r in refs if r["num"] is not None and r["num"] not in cit["cited"]],
        "order_violation": first_violation,
    }


def compare_citations(cites: set[tuple[str, str]], refs: list[dict]) -> dict:
    def norm(s: str) -> str:
        return re.sub(r"[^a-z]", "", s.lower())

    refs = [r for r in refs if r.get("year")]
    ref_keys = {(norm(r["first"]), r["year"]) for r in refs}
    ref_loose = {(norm(r["first"]), r["year"][:4]) for r in refs}
    cite_keys = {(norm(a), y) for a, y in cites}
    cite_loose = {(norm(a), y[:4]) for a, y in cites}
    missing = sorted({(a, y) for a, y in cites if (norm(a), y) not in ref_keys and (norm(a), y[:4]) not in ref_loose})
    uncited = [r for r in refs if (norm(r["first"]), r["year"]) not in cite_keys and (norm(r["first"]), r["year"][:4]) not in cite_loose]
    names = [norm(r["first"]) for r in refs]
    return {"missing_in_refs": missing, "uncited_refs": uncited, "alphabetical": names == sorted(names)}


# ---------- 규정 점검용 도우미 (점검 엔진은 profiles.py) ----------
ROMAN = "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ"


def _block_after(paras: list[str], start_pat: str, stop_pat: str) -> str:
    """start_pat 줄 다음부터 stop_pat 줄 전까지의 본문."""
    for i, p in enumerate(paras):
        m = re.match(start_pat, p.strip(), re.I)
        if m:
            buf = [p.strip()[m.end():].strip()]
            for q in paras[i + 1 :]:
                if re.match(stop_pat, q.strip(), re.I):
                    break
                buf.append(q.strip())
            return " ".join(b for b in buf if b)
    return ""
