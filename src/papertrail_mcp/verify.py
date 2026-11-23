"""검증 로직: 결과 CSV에서 값 읽기, PDF 본문에서 인용문·수치 찾기, 수치 일치 판정."""

from __future__ import annotations

import csv
import math
import re
import statistics
import unicodedata
from pathlib import Path

STATS = [
    "value", "mean", "median", "min", "max", "rms", "std", "count", "sum",
    "max_abs", "mean_abs", "p95", "p95_abs", "p99_abs",
]


class VerifyError(RuntimeError):
    pass


# ---------- 수치 ----------
def parse_number(s: str) -> float:
    t = str(s).strip().replace(",", "").replace("−", "-").replace("–", "-")
    m = re.fullmatch(r"([-+]?\d*\.?\d+)\s*[×x]\s*10\s*\^?\s*([-+]?\d+)", t)
    if m:
        return float(m.group(1)) * 10 ** int(m.group(2))
    return float(t)


def decimals(s: str) -> int:
    t = str(s).strip().replace(",", "")
    t = re.split(r"[×xeE]", t)[0]
    return len(t.split(".")[1]) if "." in t else 0


def number_matches(claimed: str, actual: float, scale: float = 1.0) -> tuple[bool, float]:
    """원고에 쓴 자릿수로 반올림했을 때 같은지 본다. (일치 여부, 비교에 쓴 실제값)"""
    c = parse_number(claimed)
    a = actual * scale
    if re.search(r"[×xeE]", str(claimed)) and c != 0:
        # 과학적 표기: 가수의 자릿수만큼만 비교한다 (예: 1.2×10^-5 는 가수 소수 1자리)
        exp = math.floor(math.log10(abs(c)))
        tol = 0.5 * 10 ** (exp - decimals(claimed))
        return abs(a - c) <= tol * (1 + 1e-9), a
    tol = 0.5 * 10 ** (-decimals(claimed))
    return abs(a - c) <= tol * (1 + 1e-9) + 1e-12, a


# ---------- CSV ----------
def _read_csv(path: Path) -> list[dict]:
    for enc in ("utf-8-sig", "cp949", "latin-1"):
        try:
            with open(path, newline="", encoding=enc) as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    raise VerifyError(f"CSV 인코딩을 읽지 못했습니다: {path}")


def _read_xlsx(path: Path, sheet: str) -> list[dict]:
    try:
        import openpyxl
    except ImportError as e:  # pragma: no cover
        raise VerifyError("엑셀 파일을 읽으려면 openpyxl이 필요합니다.") from e
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet and sheet not in wb.sheetnames:
            raise VerifyError(f"시트 '{sheet}'가 없습니다. 있는 시트: {', '.join(wb.sheetnames)}")
        ws = wb[sheet] if sheet else wb[wb.sheetnames[0]]
        rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if not rows:
        return []
    header = [str(h).strip() if h is not None else f"col{i + 1}" for i, h in enumerate(rows[0])]
    return [{h: ("" if v is None else str(v)) for h, v in zip(header, r)} for r in rows[1:] if any(v is not None for v in r)]


def _same(cell: str, want) -> bool:
    cell = (cell or "").strip()
    w = str(want).strip()
    if cell == w:
        return True
    try:
        return math.isclose(float(cell), float(w), rel_tol=1e-9, abs_tol=1e-12)
    except ValueError:
        return False


def percentile(xs: list[float], q: float) -> float:
    s = sorted(xs)
    if not s:
        raise VerifyError("값이 없습니다.")
    k = (len(s) - 1) * q / 100.0
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def data_lookup(file: str, column: str, stat: str = "value", flt: dict | None = None) -> dict:
    file, _, sheet = str(file).partition("#") if re.search(r"\.xls[xm]#", str(file), re.I) else (str(file), "", "")
    path = Path(file)
    if not path.is_file():
        raise VerifyError(f"파일이 없습니다: {file}")
    ext = path.suffix.lower()
    if ext not in (".csv", ".txt", ".tsv", ".xlsx", ".xlsm"):
        raise VerifyError(f"CSV와 엑셀(.xlsx)만 읽을 수 있습니다({path.suffix}). MAT 등은 CSV로 내보낸 뒤 쓰세요.")
    if stat not in STATS:
        raise VerifyError(f"stat은 {', '.join(STATS)} 중 하나여야 합니다.")
    rows = _read_xlsx(path, sheet) if ext in (".xlsx", ".xlsm") else _read_csv(path)
    if not rows:
        raise VerifyError(f"빈 파일입니다: {file}")
    cols = list(rows[0].keys())
    for c in [column, *(flt or {}).keys()]:
        if c not in cols:
            raise VerifyError(f"열 '{c}'이 없습니다. 있는 열: {', '.join(cols)}")
    sel = [r for r in rows if all(_same(r.get(k, ""), v) for k, v in (flt or {}).items())]
    if not sel:
        raise VerifyError(f"조건 {flt}에 맞는 행이 없습니다(전체 {len(rows)}행).")
    if stat == "value":
        if len(sel) != 1:
            raise VerifyError(
                f"stat='value'는 행이 정확히 1개여야 하는데 {len(sel)}행이 선택됐습니다. filter를 좁히거나 다른 stat을 쓰세요."
            )
        raw = sel[0][column].strip()
        try:
            return {"value": float(raw), "text": raw, "rows": 1, "total_rows": len(rows), "file": str(path), "row": sel[0]}
        except ValueError:
            return {"value": None, "text": raw, "rows": 1, "total_rows": len(rows), "file": str(path), "row": sel[0]}
    xs = []
    for r in sel:
        try:
            v = float(r[column])
            if not math.isnan(v):
                xs.append(v)
        except (ValueError, TypeError):
            continue
    if not xs:
        raise VerifyError(f"열 '{column}'에 숫자가 없습니다.")
    absx = [abs(v) for v in xs]
    val = {
        "mean": lambda: statistics.fmean(xs),
        "median": lambda: statistics.median(xs),
        "min": lambda: min(xs),
        "max": lambda: max(xs),
        "rms": lambda: math.sqrt(statistics.fmean(v * v for v in xs)),
        "std": lambda: statistics.stdev(xs) if len(xs) > 1 else 0.0,
        "count": lambda: float(len(xs)),
        "sum": lambda: math.fsum(xs),
        "max_abs": lambda: max(absx),
        "mean_abs": lambda: statistics.fmean(absx),
        "p95": lambda: percentile(xs, 95),
        "p95_abs": lambda: percentile(absx, 95),
        "p99_abs": lambda: percentile(absx, 99),
    }[stat]()
    return {"value": val, "text": repr(val), "rows": len(xs), "total_rows": len(rows), "file": str(path)}


# ---------- PDF ----------
def squash(s: str) -> str:
    """공백·하이픈·따옴표 차이를 없앤 비교용 문자열."""
    s = unicodedata.normalize("NFKC", s).replace("­", "")
    s = re.sub(r"[‐‑‒–—−\-]", "", s)
    s = re.sub(r"[‘’“”\"'`]", "", s)
    return re.sub(r"\s+", "", s).lower()


def pdf_pages(path: Path) -> list[tuple[str, str]]:
    """[(쪽 표시, 본문)]"""
    import pymupdf as fitz

    out = []
    with fitz.open(path) as doc:
        for i, page in enumerate(doc):
            label = ""
            try:
                label = page.get_label()
            except Exception:
                pass
            out.append((label or str(i + 1), page.get_text()))
    return out


def find_in_pdf(path: Path, quote: str = "", value: str = "") -> dict:
    pages = pdf_pages(path)
    res = {"quote_pages": [], "value_pages": [], "n_pages": len(pages), "text_chars": sum(len(t) for _, t in pages)}
    if quote:
        q = squash(quote)
        for label, text in pages:
            if q and q in squash(text):
                res["quote_pages"].append(label)
        if not res["quote_pages"]:
            # 쪽 경계에 걸친 문장
            joined = squash(" ".join(t for _, t in pages))
            res["quote_spans_pages"] = bool(q) and q in joined
    if value:
        v = unicodedata.normalize("NFKC", str(value)).replace("−", "-").strip()
        pat = re.compile(r"(?<![\d.])" + re.escape(v) + r"(?!\d)")
        for label, text in pages:
            t = unicodedata.normalize("NFKC", text).replace("−", "-")
            if pat.search(t):
                res["value_pages"].append(label)
    return res
