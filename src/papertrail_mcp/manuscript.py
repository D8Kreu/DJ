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


# ---------- JPNT 규정 ----------
JPNT_REQUIRED = [
    ("ABSTRACT", r"^ABSTRACT\b|^\[?Abstract\]?$"),
    ("KEYWORDS", r"^KEYWORDS?\b|^Keywords?\s*:"),
    ("1. INTRODUCTION (또는 1. 서론)", r"^1\.?\s+(INTRODUCTION|서\s*론)"),
    ("CONCLUSIONS (또는 결론)", r"^\d+\.?\s+(CONCLUSIONS?|결\s*론)"),
    ("AUTHOR CONTRIBUTIONS", r"^AUTHOR CONTRIBUTIONS?"),
    ("CONFLICTS OF INTEREST", r"^CONFLICTS? OF INTEREST"),
    ("REFERENCES", r"^REFERENCES"),
]


def jpnt_check(paras: list[str]) -> list[dict]:
    """[{level: 'error'|'warn'|'info', rule, detail}]"""
    body, refs = split_refs(paras)
    issues: list[dict] = []
    text = "\n".join(body)

    for label, pat in JPNT_REQUIRED:
        if not any(re.search(pat, p.strip()) for p in paras):
            issues.append({"level": "error", "rule": f"필수 절 '{label}'", "detail": "제목을 찾지 못했습니다(대문자 표기 확인)."})
    if not any(re.search(r"Declaration of Generative AI", p, re.I) for p in paras):
        issues.append({"level": "warn", "rule": "AI 사용 선언", "detail": "생성형 AI를 문장 다듬기 등에 썼다면 References 앞에 'Declaration of Generative AI and AI-assisted Technologies in the Writing Process' 절이 필요합니다(규정 7.13)."})

    # 초록·키워드
    for i, p in enumerate(paras):
        if re.match(r"^(ABSTRACT|\[?Abstract\]?)\s*$", p.strip()) and i + 1 < len(paras):
            n = len(re.findall(r"[A-Za-z][A-Za-z\-']*", paras[i + 1]))
            issues.append({"level": "info", "rule": "초록 길이", "detail": f"영문 {n}단어. 규정에 상한은 없고, 2026년 3월호 게재 논문은 240~300단어 정도였습니다."})
        m = re.match(r"^KEYWORDS?\s*:?\s*(.*)$", p.strip(), re.I)
        if m:
            kw = m.group(1) or (paras[i + 1] if i + 1 < len(paras) else "")
            n = len([k for k in re.split(r"[,;]", kw) if k.strip()])
            issues.append({"level": "info" if 3 <= n <= 5 else "warn", "rule": "키워드 수", "detail": f"{n}개. 최근 게재 논문은 3~5개입니다."})

    nc = NUMERIC_CITE.findall(text)
    if nc:
        issues.append({"level": "error", "rule": "번호식 인용", "detail": f"'{nc[0]}' 등 {len(nc)}곳. JPNT는 저자-연도 방식입니다: (Wang et al. 2022), Wang et al. (2022). (규정 9.1)"})
    cy = re.findall(rf"{NAME}(?:\set al\.)?,\s(?:19|20)\d{{2}}\)", text)
    if cy:
        issues.append({"level": "warn", "rule": "인용의 연도 앞 쉼표", "detail": f"'{cy[0]}' 등 {len(cy)}곳. 연도 앞에 쉼표를 넣지 않습니다: (Hale 1929)."})
    for wrong, right, rule in [
        (r"\bFigures?\s\d", "Fig. 1 / Figs. 1 and 2", "그림 인용 표기"),
        (r"\bEquations?\s\(?\d", "Eq. (1) / Eqs. (3-6)", "식 인용 표기"),
        (r"\bTab\.\s?\d", "Table 1", "표 인용 표기"),
    ]:
        hits = re.findall(wrong, text)
        if hits:
            issues.append({"level": "warn", "rule": rule, "detail": f"'{hits[0]}' 등 {len(hits)}곳 → {right} 형식으로 씁니다."})

    starts = []
    for p in body:
        if len(p) < 40 or re.match(r"^\d+(\.\d+)*\.?\s+\S+(\s\S+){0,6}$", p):
            continue  # 제목·짧은 줄
        for s in sentences(p)[1:]:
            if re.match(r"^[\d$\\σμαβΔ∆]", s):
                starts.append(s[:50])
    if starts:
        issues.append({"level": "warn", "rule": "숫자·기호로 시작하는 문장", "detail": f"{len(starts)}곳 (예: \"{starts[0]}…\"). 문장을 숫자나 기호로 시작하지 않습니다(규정 13.4)."})

    # 약어 첫 정의
    defined = set(re.findall(r"\(([A-Z][A-Za-z]*[A-Z][A-Za-z]*)s?[;,)]", text))
    defined |= set(re.findall(r"\b([A-Z]{2,})\s\(", text))
    common = {"GPS", "GNSS", "USA", "UTC", "SI", "RMS", "CDF", "PDF", "DOI", "ID", "II", "III", "IV", "ECEF", "UT"}
    used: dict[str, int] = {}
    for a in re.findall(r"\b[A-Z]{3,6}\b", text):
        used[a] = used.get(a, 0) + 1
    undefined = sorted(a for a, n in used.items() if a not in defined and a not in common and n >= 2)
    if undefined:
        issues.append({"level": "info", "rule": "약어 정의", "detail": "첫 사용 때 풀어 쓴 흔적을 찾지 못한 약어: " + ", ".join(undefined[:15]) + ". 초록에서 정의했어도 본문에서 다시 정의합니다(규정 13.1)."})

    parsed = parse_references(refs)
    if parsed:
        names = [re.sub(r"[^a-z]", "", r["first"].lower()) for r in parsed]
        if names != sorted(names):
            for a, b in zip(names, names[1:]):
                if a > b:
                    issues.append({"level": "error", "rule": "참고문헌 순서", "detail": f"알파벳순이 아닙니다('{a}' 다음에 '{b}'). 제1저자 성 기준으로 정렬합니다(규정 9.5)."})
                    break
        numbered = [r for r in parsed if re.match(r"^\[\d+\]", r["text"])]
        if numbered:
            issues.append({"level": "error", "rule": "참고문헌 번호", "detail": f"번호 [n]이 붙은 항목 {len(numbered)}개. JPNT 목록에는 번호를 붙이지 않습니다."})
        quoted = [r for r in parsed if re.search(r"[“\"].+[”\"],", r["text"])]
        if quoted:
            issues.append({"level": "warn", "rule": "참고문헌 제목 따옴표", "detail": f"제목에 따옴표를 쓴 항목 {len(quoted)}개. JPNT는 'Author Year, Title, Journal, Vol, pages' 형식입니다(pt_references로 생성 가능)."})
        bad_doi = [r for r in parsed if re.search(r"\bdoi:\s*10\.|dx\.doi\.org", r["text"], re.I)]
        if bad_doi:
            issues.append({"level": "warn", "rule": "DOI 표기", "detail": f"{len(bad_doi)}개 항목. https://doi.org/10.xxxx 형태로 씁니다."})
    else:
        issues.append({"level": "warn", "rule": "참고문헌", "detail": "REFERENCES 아래에서 항목을 읽지 못했습니다."})
    return issues


# ---------- JANT 규정 ----------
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


def jant_check(paras: list[str]) -> list[dict]:
    """JANT(한국항행학회논문지) 논문작성요령 점검. [{level, rule, detail}]"""
    body, refs = split_refs(paras)
    issues: list[dict] = []
    text = "\n".join(body)

    def add(level: str, rule: str, detail: str) -> None:
        issues.append({"level": level, "rule": rule, "detail": detail})

    # 구성
    for label, pat in [
        ("국문 요약 ([요 약])", r"^\[?\s*요\s*약\s*\]?"),
        ("영문 요약 ([Abstract])", r"^\[?\s*Abstract\s*\]?"),
        ("Key words", r"^Key\s?words?\b"),
        ("서론", rf"^[{ROMAN}IVX1-9]+\s*\.\s*(서\s*론|Introduction)"),
        ("결론", rf"^[{ROMAN}IVX1-9]+\s*\.\s*(결\s*론|Conclusions?)"),
        ("References", r"^(References|참고\s*문헌)\s*$"),
    ]:
        if not any(re.match(pat, p.strip(), re.I) for p in paras):
            add("error", f"필수 구성 '{label}'", "찾지 못했습니다. 순서: 국·영문 제목, 저자·소속, 국문 요약, Abstract, Key words, 본문, 감사의 글, 참고문헌, 저자 약력.")
    arabic = [p.strip() for p in body if re.match(r"^\d+\.\s+(서\s*론|결\s*론|Introduction|Conclusions?)\s*$", p.strip(), re.I)]
    if arabic:
        add("error", "장 번호", f"'{arabic[0]}' → 장은 로마 숫자(Ⅰ, Ⅱ, Ⅲ), 절은 1-1, 1-2, 그 아래는 1), 2)로 씁니다.")
    dotted = [p.strip() for p in body if re.match(r"^\d+\.\d+\.?\s+\S", p.strip()) and len(p) < 60]
    if dotted:
        add("warn", "절 번호", f"'{dotted[0]}' 등 {len(dotted)}곳 → 절 번호는 2.1이 아니라 2-1 형식입니다.")

    # 요약
    kor = _block_after(paras, r"^\[?\s*요\s*약\s*\]?", r"^\[?\s*Abstract\s*\]?")
    eng = _block_after(paras, r"^\[?\s*Abstract\s*\]?", rf"^(Key\s?words?\b|[{ROMAN}IVX]+\s*\.)|.*[가-힣]")
    if kor:
        n = len(kor)
        add("error" if n > 1000 else "info", "국문 요약 길이", f"{n}자(공백 포함). 1,000자 이내여야 합니다.")
    if eng:
        n = len(re.findall(r"[A-Za-z0-9][A-Za-z0-9\-'.]*", eng))
        add("error" if n > 200 else "info", "Abstract 길이", f"{n}단어. 200단어 이내여야 합니다.")
    for label, block in (("국문 요약", kor), ("Abstract", eng)):
        if block and re.search(r"\[\d+\]", block):
            add("error", f"{label}의 인용 표시", "요약에는 참고문헌 인용 표시, 그림, 표를 넣지 않습니다.")
    for p in paras:
        m = re.match(r"^Key\s?words?\s*[:：]?\s*(.*)$", p.strip(), re.I)
        if m and m.group(1):
            kws = [k.strip() for k in re.split(r"[,;]", m.group(1)) if k.strip()]
            add("info" if 4 <= len(kws) <= 6 else "warn", "Key words 개수", f"{len(kws)}개. 영문 5단어 내외가 원칙입니다.")
            low = [k for k in kws if k[0].islower()]
            if low:
                add("warn", "Key words 대문자", f"'{low[0]}' 등 {len(low)}개. 각 색인어의 첫 글자는 대문자로 씁니다(예: Radar system).")
            if re.search(r"[가-힣]", m.group(1)):
                add("error", "Key words 언어", "주요 색인어는 영문으로 씁니다.")
            break

    # 인용
    cit = extract_numeric_citations(body)
    paren = re.findall(rf"\({NAME}(?:\set al\.)?,?\s(?:19|20)\d{{2}}[a-z]?\)", text)
    if paren:
        add("error", "저자-연도 인용", f"'{paren[0]}' 등 {len(paren)}곳. JANT는 인용 순서대로 번호를 매기는 [1] 방식입니다.")
    if not cit["order"] and refs:
        add("error", "본문 인용 없음", "본문에서 [n] 인용을 찾지 못했습니다. 인용한 문헌만 목록에 넣습니다.")
    if cit["nonstandard"]:
        ex = ", ".join(dict.fromkeys(cit["nonstandard"]))
        add("warn", "인용 표기", f"{ex[:80]} → 여러 건은 '[2], [4]', 연속은 '[2]-[5]'로 씁니다.")
    parsed = parse_references(refs)
    cmp = compare_numeric(cit, parsed)
    if cmp["order_violation"]:
        add("error", "인용 순서", f"{cmp['order_violation']}. 참고문헌 번호는 본문에서 처음 인용된 순서와 같아야 합니다.")
    if cmp["missing_in_refs"]:
        add("error", "목록에 없는 인용", "본문에 인용했지만 참고문헌에 없는 번호: " + ", ".join(f"[{n}]" for n in cmp["missing_in_refs"]))
    if cmp["uncited_refs"]:
        add("error", "인용되지 않은 참고문헌", "본문에서 인용하지 않은 번호: " + ", ".join(f"[{r['num']}]" for r in cmp["uncited_refs"]) + ". 인용한 문헌만 목록에 넣습니다.")

    # 참고문헌 형식
    if parsed:
        nums = [r["num"] for r in parsed]

        def tag(rs: list[dict]) -> str:
            return ", ".join(f"[{r['num']}]" if r["num"] is not None else r["text"][:25] + "…" for r in rs)

        if any(n is None for n in nums):
            add("error", "참고문헌 번호", f"번호 [n]이 없는 항목 {sum(1 for n in nums if n is None)}개.")
        elif nums != list(range(1, len(nums) + 1)):
            add("error", "참고문헌 번호", "번호가 1부터 차례로 이어지지 않습니다.")
        han = [r for r in parsed if re.search(r"[가-힣]", r["text"])]
        if han:
            add("error", "참고문헌 언어", f"한글이 들어간 항목: {tag(han)}. 국문 논문도 영문으로 옮겨 씁니다.")
        etal = [r for r in parsed if re.search(r"et al\.?", r["text"])]
        if etal:
            add("warn", "참고문헌의 et al.", f"{tag(etal)}. 저자 7명까지는 모두 쓰고, 8명 이상은 앞 6명 + … + 마지막 저자입니다.")
        low = [r for r in parsed if re.search(r"\b(vol|no)\.\s?\d", r["text"])]
        if low:
            add("warn", "Vol./No. 표기", f"{tag(low)}. 'Vol. 26, No. 1, pp. 1-13' 형식(V, N 대문자)입니다.")
        doi_bad = [r for r in parsed if re.search(r"doi\.org|\bdoi:\s*10\.", r["text"], re.I) and not re.search(r"DOI:\s*https?://", r["text"])]
        if doi_bad:
            add("warn", "DOI 표기", f"{tag(doi_bad)}. 'DOI: https://doi.org/10.xxxx' 형식으로 씁니다.")
        no_doi = [r for r in parsed if not re.search(r"DOI|doi\.org|Retrieved from|Available:", r["text"])]
        if no_doi:
            add("info", "DOI·URL 없는 항목", f"{tag(no_doi)}. DOI가 있는 논문은 DOI를, 없으면 'Retrieved from URL'을 붙입니다.")
        dash = [r for r in parsed if re.search(r"pp\.\s?\d+\s?[–—]\s?\d+", r["text"])]
        if dash:
            add("info", "쪽 범위 기호", f"{tag(dash)}. 규정 예시는 하이픈(pp. 668-676)입니다.")
    else:
        add("warn", "참고문헌", "References 아래에서 항목을 읽지 못했습니다.")

    # 캡션·단위
    for kor_pat, eng_pat, name in (
        (r"^그림\s*(\d+)\s*\.", r"^Fig\.\s*(\d+)\s*\.", "그림"),
        (r"^표\s*(\d+)\s*\.", r"^Table\s*(\d+)\s*\.", "표"),
    ):
        k = {m.group(1) for p in paras if (m := re.match(kor_pat, p.strip()))}
        e = {m.group(1) for p in paras if (m := re.match(eng_pat, p.strip()))}
        if k ^ e:
            add("warn", f"{name} 캡션", f"국문·영문 캡션의 짝이 맞지 않는 번호: {', '.join(sorted(k ^ e, key=int))}. 캡션은 국문과 영문을 함께 씁니다(표는 위, 그림은 아래).")
    glued = re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?:km|cm|mm|ns|ms|kHz|MHz|GHz|Hz|dB|kg|m|s)(?![A-Za-z0-9])", text)
    if glued:
        add("warn", "수치와 단위 사이 띄어쓰기", f"'{glued[0]}' 등 {len(glued)}곳. 숫자와 단위 사이는 띄웁니다(%와 ℃는 붙임).")
    add("info", "생성형 AI", "JANT 투고·윤리 규정에서 생성형 AI 조항은 찾지 못했습니다(2026-11 확인). 사용했다면 감사의 글에 밝히거나 편집위원회에 알리는 것이 안전합니다.")
    return issues


def journal_check(style: str, paras: list[str]) -> list[dict]:
    return jant_check(paras) if style == "jant" else jpnt_check(paras)
