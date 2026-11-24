"""원고 읽기(docx · md · txt · pdf · hwp · hwpx)와 인용이 필요해 보이는 문장 찾기."""

from __future__ import annotations

import re
import struct
import zipfile
import zlib
from pathlib import Path

from .text import clean, split_sentences


class DocError(RuntimeError):
    pass


# ---------- 읽기 ----------
def _hwp_para_texts(data: bytes) -> list[str]:
    i, out = 0, []
    while i + 4 <= len(data):
        h = struct.unpack_from("<I", data, i)[0]
        i += 4
        tag, size = h & 0x3FF, (h >> 20) & 0xFFF
        if size == 0xFFF:
            size = struct.unpack_from("<I", data, i)[0]
            i += 4
        body = data[i : i + size]
        i += size
        if tag != 67:  # HWPTAG_PARA_TEXT
            continue
        chars, j = [], 0
        while j + 2 <= len(body):
            c = struct.unpack_from("<H", body, j)[0]
            if c in (1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23):
                j += 16
                continue
            if c in (4, 5, 6, 7, 8, 9, 19, 20):
                if c == 9:
                    chars.append("\t")
                j += 16
                continue
            if c in (10, 13):
                chars.append("\n")
                j += 2
                continue
            if c < 32:
                j += 2
                continue
            chars.append(chr(c))
            j += 2
        t = "".join(chars).strip()
        if t:
            out.append(t)
    return out


def read_hwp(path: Path) -> list[str]:
    import olefile

    ole = olefile.OleFileIO(str(path))
    try:
        compressed = bool(struct.unpack_from("<I", ole.openstream("FileHeader").read(), 36)[0] & 1)
        secs = sorted([s for s in ole.listdir() if s[0] == "BodyText"], key=lambda s: int(re.sub(r"\D", "", s[1]) or 0))
        out: list[str] = []
        for s in secs:
            raw = ole.openstream(s).read()
            data = zlib.decompress(raw, -15) if compressed else raw
            out += _hwp_para_texts(data)
        return out
    finally:
        ole.close()


def read_hwpx(path: Path) -> list[str]:
    out: list[str] = []
    with zipfile.ZipFile(path) as z:
        names = sorted([n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n)], key=lambda n: int(re.sub(r"\D", "", n)))
        for n in names:
            xml = z.read(n).decode("utf-8", errors="replace")
            for para in re.findall(r"<hp:p\b.*?</hp:p>", xml, re.S):
                t = "".join(re.findall(r"<hp:t\b[^>]*>(.*?)</hp:t>", para, re.S))
                t = re.sub(r"<[^>]+>", "", t)
                t = t.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").replace("&quot;", '"').strip()
                if t:
                    out.append(t)
    return out


def read_paragraphs(path: str) -> list[str]:
    p = Path(path)
    if not p.is_file():
        raise DocError(f"파일이 없습니다: {path}")
    ext = p.suffix.lower()
    if ext in (".md", ".txt"):
        return [ln.strip() for ln in p.read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip()]
    if ext == ".docx":
        import docx

        return [x.text.strip() for x in docx.Document(str(p)).paragraphs if x.text.strip()]
    if ext == ".pdf":
        import pymupdf as fitz

        out = []
        with fitz.open(p) as doc:
            for page in doc:
                for b in page.get_text("blocks"):
                    t = re.sub(r"\s*\n\s*", " ", b[4]).strip()
                    if t:
                        out.append(t)
        return out
    if ext == ".hwp":
        return read_hwp(p)
    if ext == ".hwpx":
        return read_hwpx(p)
    raise DocError(f"{ext}는 읽지 못합니다. 지원: .docx .md .txt .pdf .hwp .hwpx")


# ---------- 인용이 필요해 보이는 문장 ----------
CITED = re.compile(r"\[\s*\d+(?:\s*[-–,]\s*\d+)*\s*\]|\([A-Z][A-Za-z\-]+(?: et al\.)?(?:,| and [A-Z][a-z]+,)? (?:19|20)\d{2}[a-z]?\)|[A-Z][a-z]+ (?:et al\. )?\((?:19|20)\d{2}\)")
SELF = re.compile(
    r"본\s*(논문|연구|절|장)|이\s*논문|저자들은|우리는|그림\s*\d|표\s*\d|식\s*\(|[ⅠⅡⅢⅣⅤⅥ]\s*장|장에서는|\bwe\b|\bour\b|this (paper|study|work)|\bFig\.|\bTable\s*\d|\bEq\.",
    re.I,
)
CUES = re.compile(
    r"알려져|제안되|연구되|보고되|널리|일반적|기존|선행|최근|많은|주로|필요하|중요하|사용된다|사용되|활용|정의된다|정의되|방송하|이용하여|수행되어|의존|한계|할 수 있|될 수 있|영향을 준다|영향을 미친다|"
    r"has been|have been|is known|are known|widely|commonly|previous|recent|studies|proposed|reported|typically|generally",
    re.I,
)
HEAD = re.compile(r"^([ⅠⅡⅢⅣⅤⅥⅦ]+\.|\d+(-\d+)*\.?|[IVX]+\.)\s*\S{1,40}$")
START = re.compile(r"^(?:[ⅠⅠ]\.\s*)?(서\s*론|introduction)\s*$", re.I)
END = re.compile(r"^(참\s*고\s*문\s*헌|references)\s*$", re.I)


def merge_broken(paras: list[str]) -> list[str]:
    """PDF처럼 문장 중간에서 끊긴 문단을 잇는다. 제목으로 보이는 줄은 잇지 않는다."""
    out: list[str] = []
    for x in paras:
        s = x.strip()
        if out and not re.search(r"[.!?다]\s*$|[.!?]\]?\s*$", out[-1]) and not HEAD.match(s) and not HEAD.match(out[-1]) and not END.match(s):
            out[-1] = out[-1].rstrip() + " " + s
        else:
            out.append(s)
    return out


def scan(paras: list[str], limit: int = 40) -> list[dict]:
    """[{n, section, sentence, cue}]. 서론부터 참고문헌 앞까지만 본다(서론 제목이 없으면 처음부터)."""
    paras = merge_broken(paras)
    start = next((i for i, x in enumerate(paras) if START.match(re.sub(r"^[ⅠⅡⅢⅣⅤ\d]+\.?\s*", "", x.strip())) or START.match(x.strip())), 0)
    out, section = [], ""
    for x in paras[start:]:
        s = x.strip()
        if END.match(s):
            break
        if HEAD.match(s) or (len(s) < 40 and not s.endswith((".", "다"))):
            section = s
            continue
        for sent in split_sentences(s):
            if len(sent) < 25 or CITED.search(sent) or SELF.search(sent):
                continue
            m = CUES.search(sent)
            if not m:
                continue
            out.append({"n": len(out) + 1, "section": section, "sentence": clean(sent), "cue": m.group(0)})
            if len(out) >= limit:
                return out
    return out
