"""학술지 프로필과 규정 점검 엔진.

학술지마다 다른 것은 프로필(JSON)에 값으로 적고, 점검 로직은 하나만 둔다.
  - 내장 프로필: generic(공통 점검만), jant, jpnt
  - 사용자 프로필: <볼트>/<pt_dir>/Journals/<이름>.json  ("extends"로 다른 프로필을 물려받는다)
어느 프로필에서나 하는 공통 점검: 인용과 참고문헌의 양방향 대조, 번호 연속성, 그림·표 언급 여부.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import manuscript as ms
from .config import Config

GENERIC: dict = {
    "label": "일반 (학술지 지정 없음)",
    "source": "특정 학술지 규정 없이 공통 점검만 수행",
    # 본문 인용 방식: "numbered" | "author-year" | "auto"(참고문헌 목록 모양으로 판단)
    "citation": "auto",
    # 번호식에서 '[2], [4]' · '[2]-[5]' 외의 표기([1,2], [1-3])를 지적할지
    "strict_numbered_forms": False,
    # 참고문헌: formatter는 "csl"(Zotero가 CSL 스타일로 생성) | "jant" | "jpnt". order는 "citation" | "alphabetical" | "auto"
    "reference": {"formatter": "csl", "csl": "apa", "order": "auto"},
    "abstract": {"label": "Abstract", "pattern": r"^\[?\s*abstract\s*\]?\s*[:.—–-]?", "min_words": None, "max_words": None, "no_citations": True, "note": ""},
    # 본문 언어의 요약(국문 요약 등). 없으면 None
    "abstract_local": None,
    "keywords": {"label": "키워드", "pattern": r"^(key\s?words?|index terms|키워드|주제어|주요\s?색인어)\b", "min": None, "max": None,
                 "capitalize_first": False, "english_only": False, "note": ""},
    "required_sections": [],  # [{"label": "...", "pattern": "정규식"}]
    "structure_hint": "",
    "headings": {"chapter": "any", "section": "any"},  # chapter: "roman" | "arabic" | "any", section: "dash"(2-1) | "dot"(2.1) | "any"
    "captions": {"bilingual": False},
    "wording": [],  # [{"rule": "...", "pattern": "정규식", "message": "...", "level": "warn"}]
    "ref_rules": {
        "english_only": False, "forbid_et_al": False, "upper_vol_no": False, "hyphen_pages": False,
        "no_title_quotes": False, "need_doi_or_url": False,
        "doi_ok": None, "doi_bad": None, "doi_example": "",
    },
    "unit_space": False,
    "sentence_start": False,
    "abbreviations": False,
    # kind: "declaration-required" | "none-found" | "unknown"
    "ai_policy": {"kind": "unknown", "pattern": "", "note": "이 프로필에는 생성형 AI 규정이 적혀 있지 않습니다. 투고 규정을 직접 확인하세요."},
    "unchecked": "점검하지 못하는 것: 글꼴·여백·쪽수, 그림 해상도, 캡션 위치 등 서식. 학술지 양식과 직접 대조하세요.",
}

JANT: dict = {
    "extends": "generic",
    "label": "JANT (한국항행학회논문지)",
    "source": "koni.or.kr 논문작성요령, 2026년 10월호 게재 논문",
    "citation": "numbered",
    "strict_numbered_forms": True,
    "reference": {"formatter": "jant", "order": "citation"},
    "abstract": {"max_words": 200},
    "abstract_local": {"label": "국문 요약", "pattern": r"^\[?\s*요\s*약\s*\]?", "max_chars": 1000, "no_citations": True},
    "keywords": {"label": "Key words", "pattern": r"^key\s?words?\b", "min": 4, "max": 6, "capitalize_first": True, "english_only": True,
                 "note": "영문 5단어 내외가 원칙입니다."},
    "required_sections": [
        {"label": "국문 요약 ([요 약])", "pattern": r"^\[?\s*요\s*약\s*\]?"},
        {"label": "영문 요약 ([Abstract])", "pattern": r"^\[?\s*Abstract\s*\]?"},
        {"label": "Key words", "pattern": r"^Key\s?words?\b"},
        {"label": "서론", "pattern": r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX1-9]+\s*\.\s*(서\s*론|Introduction)"},
        {"label": "결론", "pattern": r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX1-9]+\s*\.\s*(결\s*론|Conclusions?)"},
        {"label": "References", "pattern": r"^(References|참고\s*문헌)\s*$"},
    ],
    "structure_hint": "순서: 국·영문 제목, 저자·소속, 국문 요약, Abstract, Key words, 본문, 감사의 글, 참고문헌, 저자 약력.",
    "headings": {"chapter": "roman", "section": "dash"},
    "captions": {"bilingual": True},
    "ref_rules": {
        "english_only": True, "forbid_et_al": True, "upper_vol_no": True, "hyphen_pages": True, "need_doi_or_url": True,
        "doi_ok": r"DOI:\s*https?://", "doi_example": "DOI: https://doi.org/10.xxxx",
    },
    "unit_space": True,
    "ai_policy": {"kind": "none-found", "note": "JANT 투고·윤리 규정에서 생성형 AI 조항은 찾지 못했습니다(2026-11 확인). 사용했다면 감사의 글에 밝히거나 편집위원회에 알리는 것이 안전합니다."},
    "unchecked": "점검하지 못하는 것: 2단 편집·여백·글꼴(바탕 9.1pt, 줄 간격 150%), 쪽수(기본 6면), 제목 15단어 이내, 캡션 위치(표는 위, 그림은 아래), 참고문헌 제목의 문장형 대소문자와 기울임체. 학회 투고양식(regular_2026)과 직접 대조하세요.",
}

JPNT: dict = {
    "extends": "generic",
    "label": "JPNT (Journal of Positioning, Navigation, and Timing)",
    "source": "jpnt.org 투고 규정(2025-07-02 개정), 2026년 3월호 게재 논문",
    "citation": "author-year",
    "reference": {"formatter": "jpnt", "order": "alphabetical"},
    "abstract": {"note": "규정에 상한은 없고, 2026년 3월호 게재 논문은 240~300단어 정도였습니다."},
    "keywords": {"label": "키워드", "pattern": r"^keywords?\b", "min": 3, "max": 5, "note": "최근 게재 논문은 3~5개입니다."},
    "required_sections": [
        {"label": "ABSTRACT", "pattern": r"^ABSTRACT\b|^\[?Abstract\]?$"},
        {"label": "KEYWORDS", "pattern": r"^KEYWORDS?\b|^Keywords?\s*:"},
        {"label": "1. INTRODUCTION (또는 1. 서론)", "pattern": r"^1\.?\s+(INTRODUCTION|서\s*론)"},
        {"label": "CONCLUSIONS (또는 결론)", "pattern": r"^\d+\.?\s+(CONCLUSIONS?|결\s*론)"},
        {"label": "AUTHOR CONTRIBUTIONS", "pattern": r"^AUTHOR CONTRIBUTIONS?"},
        {"label": "CONFLICTS OF INTEREST", "pattern": r"^CONFLICTS? OF INTEREST"},
        {"label": "REFERENCES", "pattern": r"^REFERENCES"},
    ],
    "structure_hint": "절 제목은 대문자로 씁니다(ABSTRACT, 1. INTRODUCTION, REFERENCES).",
    "wording": [
        {"rule": "인용의 연도 앞 쉼표", "pattern": r"[A-Z][A-Za-z'’\-]+(?:\set al\.)?,\s(?:19|20)\d{2}\)", "message": "연도 앞에 쉼표를 넣지 않습니다: (Hale 1929).", "level": "warn"},
        {"rule": "그림 인용 표기", "pattern": r"\bFigures?\s\d", "message": "Fig. 1 / Figs. 1 and 2 형식으로 씁니다.", "level": "warn"},
        {"rule": "식 인용 표기", "pattern": r"\bEquations?\s\(?\d", "message": "Eq. (1) / Eqs. (3-6) 형식으로 씁니다.", "level": "warn"},
        {"rule": "표 인용 표기", "pattern": r"\bTab\.\s?\d", "message": "Table 1 형식으로 씁니다.", "level": "warn"},
    ],
    "ref_rules": {"no_title_quotes": True, "doi_bad": r"\bdoi:\s*10\.|dx\.doi\.org", "doi_example": "https://doi.org/10.xxxx"},
    "sentence_start": True,
    "abbreviations": True,
    "ai_policy": {"kind": "declaration-required", "pattern": r"Declaration of Generative AI",
                  "note": "생성형 AI를 문장 다듬기 등에 썼다면 References 앞에 'Declaration of Generative AI and AI-assisted Technologies in the Writing Process' 절이 필요합니다(규정 7.13). AI로 데이터·분석·결과·결론을 생성하는 것은 금지입니다."},
    "unchecked": "점검하지 못하는 것: 글꼴 11pt, 그림 600 dpi, 표의 세로선, 캡션 위치, 제목 대소문자. 템플릿(JPNT_Manuscript_template)과 직접 대조하세요.",
}

IEEE: dict = {
    "extends": "generic",
    "label": "IEEE Transactions (공통 템플릿)",
    "source": "IEEE Transactions 논문 템플릿과 IEEE Author Center 안내(2026-11 확인). 학술지마다 세부 규정이 다르므로 투고할 학술지의 안내를 따로 확인",
    "citation": "numbered",
    "reference": {"formatter": "csl", "csl": "ieee", "order": "citation"},
    "abstract": {"min_words": 150, "max_words": 250, "note": "한 문단으로 쓰고 참고문헌 인용·각주·정의하지 않은 약어·수식을 넣지 않습니다."},
    "keywords": {"label": "Index Terms", "pattern": r"^(index terms|key\s?words?)\b", "note": "초록 다음에 별도 문단으로, 알파벳순으로 씁니다."},
    "headings": {"chapter": "roman", "section": "any"},
    "unchecked": "점검하지 못하는 것: 2단 편집, 글꼴, 그림 해상도, 저자 약력, 학술지별 쪽수 제한. 해당 학술지의 템플릿과 직접 대조하세요.",
}

BUILTIN = {"generic": GENERIC, "ieee": IEEE, "jant": JANT, "jpnt": JPNT}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,39}$")


# ---------- 프로필 읽기·쓰기 ----------
def deep_merge(base: dict, over: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def user_dir(cfg: Config) -> Path:
    return cfg.pt_path / "Journals"


def _raw(cfg: Config, name: str) -> dict | None:
    if name in BUILTIN:
        return BUILTIN[name]
    p = user_dir(cfg) / f"{name}.json"
    if cfg.raw.get("vault") and p.is_file():
        return json.loads(p.read_text(encoding="utf-8-sig"))
    return None


def available(cfg: Config) -> dict[str, str]:
    names = {k: v["label"] + " [내장]" for k, v in BUILTIN.items()}
    d = user_dir(cfg)
    if cfg.raw.get("vault") and d.is_dir():
        for p in sorted(d.glob("*.json")):
            try:
                names[p.stem] = json.loads(p.read_text(encoding="utf-8-sig")).get("label", p.stem) + " [사용자]"
            except (OSError, ValueError):
                names[p.stem] = "(읽기 실패) [사용자]"
    return names


def get_profile(cfg: Config, name: str = "") -> dict:
    name = (name or cfg.journal or "generic").strip().lower()
    raw = _raw(cfg, name)
    if raw is None:
        raise ValueError(f"학술지 프로필 '{name}'이 없습니다. 쓸 수 있는 프로필: {', '.join(available(cfg))}. 새로 만들려면 pt_journal_profile(action='save')를 쓰세요.")
    chain, cur, seen = [raw], raw, {name}
    while cur.get("extends"):
        parent = cur["extends"].lower()
        if parent in seen:
            break
        seen.add(parent)
        cur = _raw(cfg, parent)
        if cur is None:
            raise ValueError(f"프로필 '{name}'이 물려받는 '{parent}'가 없습니다.")
        chain.append(cur)
    prof = json.loads(json.dumps(GENERIC))
    for layer in reversed(chain):
        prof = deep_merge(prof, {k: v for k, v in layer.items() if k != "extends"})
    prof["name"] = name
    return prof


def save_profile(cfg: Config, name: str, settings: dict) -> Path:
    name = name.strip().lower()
    if not NAME_RE.match(name):
        raise ValueError("프로필 이름은 영문 소문자·숫자·하이픈·밑줄 2~40자로 짓습니다. 예: 'ieee-taes', 'kasas'")
    if name in BUILTIN:
        raise ValueError(f"'{name}'은 내장 프로필 이름입니다. 다른 이름으로 저장하고 \"extends\": \"{name}\"로 물려받으세요.")
    allowed = set(GENERIC) | {"extends"}
    unknown = set(settings) - allowed
    if unknown:
        raise ValueError(f"알 수 없는 설정 키: {', '.join(sorted(unknown))}. 쓸 수 있는 키: {', '.join(sorted(allowed))}")
    parent = str(settings.get("extends", "generic")).lower()
    if _raw(cfg, parent) is None:
        raise ValueError(f"extends에 적은 프로필 '{parent}'가 없습니다.")
    merged = deep_merge(get_profile(cfg, parent), {k: v for k, v in settings.items() if k != "extends"})
    if merged["citation"] not in ("numbered", "author-year", "auto"):
        raise ValueError("citation은 'numbered', 'author-year', 'auto' 중 하나입니다.")
    if merged["reference"].get("formatter") not in ("csl", "jant", "jpnt"):
        raise ValueError("reference.formatter는 'csl', 'jant', 'jpnt' 중 하나입니다.")
    pats = [merged["abstract"]["pattern"], merged["keywords"]["pattern"], (merged.get("abstract_local") or {}).get("pattern", ""),
            merged["ref_rules"].get("doi_ok") or "", merged["ref_rules"].get("doi_bad") or "", merged["ai_policy"].get("pattern", "")]
    pats += [s["pattern"] for s in merged["required_sections"]] + [w["pattern"] for w in merged["wording"]]
    for pat in pats:
        try:
            re.compile(pat or "")
        except re.error as e:
            raise ValueError(f"정규식 오류 '{pat}': {e}") from e
    path = user_dir(cfg) / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"extends": parent, **{k: v for k, v in settings.items() if k != "extends"}}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ---------- 점검 엔진 ----------
ROMAN = ms.ROMAN
HEAD_WORDS = r"(서\s*론|결\s*론|방\s*법|결\s*과|고\s*찰|Introduction|Conclusions?|Methods?|Results?|Discussion|Related Work)"
STOP_ABS = rf"^(key\s?words?\b|index terms\b|키워드|주제어)|^[{ROMAN}IVX]+\s*\.\s|^\d+\.\s+[A-Z가-힣]"


def _mentions(text: str, kind: str) -> set[int]:
    word = r"(?<![가-힣])그림|Figs?\.|Figures?" if kind == "fig" else r"(?<![가-힣])표|Tables?"
    found: set[int] = set()
    for m in re.finditer(rf"(?:{word})\s*(\d+)(?:\s*([-–~]|and|및|,|과|와)\s*(\d+))?", text):
        a = int(m.group(1))
        found.add(a)
        if m.group(3):
            b = int(m.group(3))
            found.update(range(a, b + 1) if m.group(2) in "-–~" and a < b <= a + 30 else [b])
    return found


def check(p: dict, paras: list[str]) -> list[dict]:
    """프로필 p에 따라 원고를 점검한다. [{level: error|warn|info, rule, detail}]"""
    body, refs = ms.split_refs(paras)
    text = "\n".join(body)
    parsed = ms.parse_references(refs)
    issues: list[dict] = []

    def add(level: str, rule: str, detail: str) -> None:
        issues.append({"level": level, "rule": rule, "detail": detail})

    def tag(rs: list[dict]) -> str:
        return ", ".join(f"[{r['num']}]" if r.get("num") is not None else r["text"][:28] + "…" for r in rs[:12]) + (" 외" if len(rs) > 12 else "")

    # 1) 구성
    for sec in p["required_sections"]:
        if not any(re.match(sec["pattern"], x.strip(), re.I) for x in paras):
            add("error", f"필수 구성 '{sec['label']}'", ("찾지 못했습니다. " + p.get("structure_hint", "")).strip())

    # 2) 요약
    ab, loc = p["abstract"], p.get("abstract_local")
    eng = ms._block_after(paras, ab["pattern"], STOP_ABS + (r"|.*[가-힣]" if loc else ""))
    if eng:
        n = len(re.findall(r"[A-Za-z0-9][A-Za-z0-9\-'.]*", eng))
        over = bool(ab.get("max_words")) and n > ab["max_words"]
        under = bool(ab.get("min_words")) and n < ab["min_words"]
        if ab.get("max_words"):
            limit = f" {ab['min_words']}~{ab['max_words']}단어여야 합니다." if ab.get("min_words") else f" {ab['max_words']}단어 이내여야 합니다."
            limit += (" " + ab["note"]) if ab.get("note") else ""
        else:
            limit = " " + (ab.get("note") or "이 프로필에는 상한이 없습니다.")
        add("error" if over else ("warn" if under else "info"), f"{ab['label']} 길이", f"{n}단어.{limit}")
    kor = ms._block_after(paras, loc["pattern"], ab["pattern"] + "|" + STOP_ABS) if loc else ""
    if kor:
        n = len(kor)
        over = bool(loc.get("max_chars")) and n > loc["max_chars"]
        add("error" if over else "info", f"{loc['label']} 길이", f"{n}자(공백 포함)." + (f" {loc['max_chars']:,}자 이내여야 합니다." if loc.get("max_chars") else ""))
    for label, block, on in ((ab["label"], eng, ab.get("no_citations")), ((loc or {}).get("label", ""), kor, (loc or {}).get("no_citations"))):
        if on and block and re.search(r"\[\d+\]", block):
            add("error", f"{label}의 인용 표시", "요약에는 참고문헌 인용 표시, 그림, 표를 넣지 않습니다.")

    # 3) 키워드
    kw = p["keywords"]
    for i, x in enumerate(paras):
        m = re.match(rf"(?:{kw['pattern']})\s*[:：—–-]?\s*(.*)$", x.strip(), re.I)
        if not m:
            continue
        content = m.groups()[-1] or (paras[i + 1] if i + 1 < len(paras) else "")
        kws = [k.strip() for k in re.split(r"[,;·]", content) if k.strip()]
        lo, hi = kw.get("min"), kw.get("max")
        bad = (lo is not None and len(kws) < lo) or (hi is not None and len(kws) > hi)
        add("warn" if bad else "info", f"{kw['label']} 개수", f"{len(kws)}개. " + (kw.get("note") or (f"{lo}~{hi}개가 기준입니다." if lo or hi else "")))
        low = [k for k in kws if k[:1].islower()]
        if kw.get("capitalize_first") and low:
            add("warn", f"{kw['label']} 대문자", f"'{low[0]}' 등 {len(low)}개. 각 색인어의 첫 글자는 대문자로 씁니다(예: Radar system).")
        if kw.get("english_only") and re.search(r"[가-힣]", content):
            add("error", f"{kw['label']} 언어", "색인어는 영문으로 씁니다.")
        break

    # 4) 제목 번호
    hd = p["headings"]
    if hd.get("chapter") == "roman":
        arabic = [x.strip() for x in body if re.match(rf"^\d+\.\s+{HEAD_WORDS}\s*$", x.strip(), re.I)]
        if arabic:
            add("error", "장 번호", f"'{arabic[0]}' → 장은 로마 숫자(Ⅰ, Ⅱ, Ⅲ)로 씁니다.")
    elif hd.get("chapter") == "arabic":
        roman = [x.strip() for x in body if re.match(rf"^[{ROMAN}]+\s*\.\s*\S", x.strip()) and len(x) < 60]
        if roman:
            add("error", "장 번호", f"'{roman[0]}' → 장은 아라비아 숫자(1., 2., 3.)로 씁니다.")
    if hd.get("section") == "dash":
        dotted = [x.strip() for x in body if re.match(r"^\d+\.\d+\.?\s+\S", x.strip()) and len(x) < 60]
        if dotted:
            add("warn", "절 번호", f"'{dotted[0]}' 등 {len(dotted)}곳 → 절 번호는 2.1이 아니라 2-1 형식입니다.")
    elif hd.get("section") == "dot":
        dashed = [x.strip() for x in body if re.match(r"^\d+-\d+\s+\S", x.strip()) and len(x) < 60]
        if dashed:
            add("warn", "절 번호", f"'{dashed[0]}' 등 {len(dashed)}곳 → 절 번호는 2-1이 아니라 2.1 형식입니다.")

    # 5) 인용과 참고문헌 (어느 학술지에서나 하는 공통 점검)
    numcit = ms.extract_numeric_citations(body)
    ay = ms.extract_citations(body)
    list_numbered = bool(parsed) and sum(r["num"] is not None for r in parsed) > len(parsed) / 2
    declared = p["citation"]
    mode = declared if declared in ("numbered", "author-year") else ("numbered" if list_numbered or (not parsed and len(numcit["cited"]) > len(ay)) else "author-year")
    order = p["reference"].get("order", "auto")
    if declared == "numbered":
        paren = re.findall(rf"\({ms.NAME}(?:\set al\.)?,?\s(?:19|20)\d{{2}}[a-z]?\)", text)
        if paren:
            add("error", "저자-연도 인용", f"'{paren[0]}' 등 {len(paren)}곳. 이 학술지는 번호를 매기는 [1] 방식입니다.")
    if declared == "author-year":
        nc = ms.NUMERIC_CITE.findall(text)
        if nc:
            add("error", "번호식 인용", f"'{nc[0]}' 등 {len(nc)}곳. 이 학술지는 저자-연도 방식입니다: (Wang et al. 2022), Wang et al. (2022).")
    if mode == "numbered":
        if not numcit["order"] and refs:
            add("error", "본문 인용 없음", "본문에서 [n] 인용을 찾지 못했습니다.")
        if p.get("strict_numbered_forms") and numcit["nonstandard"]:
            ex = ", ".join(dict.fromkeys(numcit["nonstandard"]))
            add("warn", "인용 표기", f"{ex[:80]} → 여러 건은 '[2], [4]', 연속은 '[2]-[5]'로 씁니다.")
        cmp = ms.compare_numeric(numcit, parsed)
        if cmp["order_violation"] and order != "alphabetical":
            add("error" if order == "citation" else "warn", "인용 순서", f"{cmp['order_violation']}. 참고문헌 번호는 본문에서 처음 인용된 순서와 같아야 합니다.")
        if cmp["missing_in_refs"]:
            add("error", "목록에 없는 인용", "본문에 인용했지만 참고문헌에 없는 번호: " + ", ".join(f"[{n}]" for n in cmp["missing_in_refs"]))
        if cmp["uncited_refs"]:
            add("error", "인용되지 않은 참고문헌", f"본문에서 인용하지 않은 번호: {tag(cmp['uncited_refs'])}. 인용한 문헌만 목록에 넣습니다.")
        nums = [r["num"] for r in parsed]
        if parsed and any(n is None for n in nums):
            add("error", "참고문헌 번호", f"번호 [n]이 없는 항목 {sum(1 for n in nums if n is None)}개.")
        elif parsed and nums != list(range(1, len(nums) + 1)):
            add("error", "참고문헌 번호", "번호가 1부터 차례로 이어지지 않습니다.")
    else:
        cmp = ms.compare_citations(ay, parsed)
        if parsed and cmp["missing_in_refs"]:
            add("error", "목록에 없는 인용", "본문에 인용했지만 참고문헌에 없는 것: " + ", ".join(f"{a} {y}" for a, y in cmp["missing_in_refs"][:12]))
        if parsed and cmp["uncited_refs"]:
            add("warn", "인용되지 않은 참고문헌", f"본문에서 인용을 찾지 못한 항목: {tag(cmp['uncited_refs'])}")
        if parsed and order == "alphabetical":
            names = [re.sub(r"[^a-z]", "", r["first"].lower()) for r in parsed]
            for a, b in zip(names, names[1:]):
                if a > b:
                    add("error", "참고문헌 순서", f"알파벳순이 아닙니다('{a}' 다음에 '{b}'). 제1저자 성 기준으로 정렬합니다.")
                    break
        numbered_entries = [r for r in parsed if r["num"] is not None]
        if numbered_entries:
            add("error", "참고문헌 번호", f"번호 [n]이 붙은 항목 {len(numbered_entries)}개. 저자-연도 방식에서는 목록에 번호를 붙이지 않습니다.")
    if not parsed:
        add("warn", "참고문헌", "참고문헌 제목(References) 아래에서 항목을 읽지 못했습니다.")

    # 6) 참고문헌 형식
    rr = p["ref_rules"]
    if parsed:
        if rr.get("english_only"):
            han = [r for r in parsed if re.search(r"[가-힣]", r["text"])]
            if han:
                add("error", "참고문헌 언어", f"한글이 들어간 항목: {tag(han)}. 국문 논문도 영문으로 옮겨 씁니다.")
        if rr.get("forbid_et_al"):
            etal = [r for r in parsed if re.search(r"et al\.?", r["text"])]
            if etal:
                add("warn", "참고문헌의 et al.", f"{tag(etal)}. 저자 7명까지는 모두 쓰고, 8명 이상은 앞 6명 + … + 마지막 저자입니다.")
        if rr.get("upper_vol_no"):
            low = [r for r in parsed if re.search(r"\b(vol|no)\.\s?\d", r["text"])]
            if low:
                add("warn", "Vol./No. 표기", f"{tag(low)}. 'Vol. 26, No. 1, pp. 1-13' 형식(V, N 대문자)입니다.")
        bad = []
        for r in parsed:
            if rr.get("doi_bad") and re.search(rr["doi_bad"], r["text"], re.I):
                bad.append(r)
            elif rr.get("doi_ok") and re.search(r"doi\.org|\bdoi:\s*10\.", r["text"], re.I) and not re.search(rr["doi_ok"], r["text"]):
                bad.append(r)
        if bad:
            add("warn", "DOI 표기", f"{tag(bad)}. '{rr.get('doi_example', '')}' 형식으로 씁니다.")
        if rr.get("need_doi_or_url"):
            none = [r for r in parsed if not re.search(r"DOI|doi\.org|Retrieved from|Available:|https?://", r["text"])]
            if none:
                add("info", "DOI·URL 없는 항목", f"{tag(none)}. DOI가 있는 논문은 DOI를, 없으면 URL을 붙입니다.")
        if rr.get("hyphen_pages"):
            dash = [r for r in parsed if re.search(r"pp\.\s?\d+\s?[–—]\s?\d+", r["text"])]
            if dash:
                add("info", "쪽 범위 기호", f"{tag(dash)}. 규정 예시는 하이픈(pp. 668-676)입니다.")
        if rr.get("no_title_quotes"):
            quoted = [r for r in parsed if re.search(r"[“\"].+[”\"],", r["text"])]
            if quoted:
                add("warn", "참고문헌 제목 따옴표", f"제목에 따옴표를 쓴 항목 {len(quoted)}개. 이 학술지는 제목에 따옴표를 쓰지 않습니다(pt_references로 생성 가능).")

    # 7) 그림·표: 캡션 짝, 본문 언급 (공통)
    caps: dict[str, dict[str, set[int]]] = {"fig": {"ko": set(), "en": set()}, "tab": {"ko": set(), "en": set()}}
    non_caption: list[str] = []
    for x in paras:
        s = x.strip()
        m = re.match(r"^(그림|표|Fig\.|Figure|Table)\s*(\d+)\s*[.:]", s)
        if m:
            kind = "fig" if m.group(1) in ("그림", "Fig.", "Figure") else "tab"
            caps[kind]["ko" if m.group(1) in ("그림", "표") else "en"].add(int(m.group(2)))
        else:
            non_caption.append(s)
    rest = "\n".join(non_caption)
    for kind, name in (("fig", "그림"), ("tab", "표")):
        ko, en = caps[kind]["ko"], caps[kind]["en"]
        if p["captions"].get("bilingual") and ko ^ en:
            add("warn", f"{name} 캡션", f"국문·영문 캡션의 짝이 맞지 않는 번호: {', '.join(map(str, sorted(ko ^ en)))}. 캡션은 국문과 영문을 함께 씁니다.")
        allcaps = ko | en
        if allcaps:
            unmentioned = sorted(allcaps - _mentions(rest, kind))
            if unmentioned:
                add("warn", f"본문에서 언급되지 않은 {name}", f"캡션은 있는데 본문에서 가리키지 않은 번호: {', '.join(map(str, unmentioned))}")
            orphan = sorted(_mentions(rest, kind) - allcaps)
            if orphan:
                add("warn", f"캡션이 없는 {name}", f"본문에서 가리키는데 캡션을 찾지 못한 번호: {', '.join(map(str, orphan))}")

    # 8) 표기 규칙
    for w in p["wording"]:
        hits = re.findall(w["pattern"], text)
        if hits:
            first = hits[0] if isinstance(hits[0], str) else "".join(hits[0])
            add(w.get("level", "warn"), w["rule"], f"'{first}' 등 {len(hits)}곳. {w['message']}")
    if p.get("unit_space"):
        glued = re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?:km|cm|mm|ns|ms|kHz|MHz|GHz|Hz|dB|kg|m|s)(?![A-Za-z0-9])", text)
        if glued:
            add("warn", "수치와 단위 사이 띄어쓰기", f"'{glued[0]}' 등 {len(glued)}곳. 숫자와 단위 사이는 띄웁니다(%와 ℃는 붙임).")
    if p.get("sentence_start"):
        starts = []
        for x in body:
            if len(x) < 40 or re.match(r"^\d+(\.\d+)*\.?\s+\S+(\s\S+){0,6}$", x):
                continue
            starts += [s[:50] for s in ms.sentences(x)[1:] if re.match(r"^[\d$\\σμαβΔ∆]", s)]
        if starts:
            add("warn", "숫자·기호로 시작하는 문장", f"{len(starts)}곳 (예: \"{starts[0]}…\"). 문장을 숫자나 기호로 시작하지 않습니다.")
    if p.get("abbreviations"):
        defined = set(re.findall(r"\(([A-Z][A-Za-z]*[A-Z][A-Za-z]*)s?[;,)]", text)) | set(re.findall(r"\b([A-Z]{2,})\s\(", text))
        common = {"GPS", "GNSS", "USA", "UTC", "SI", "RMS", "CDF", "PDF", "DOI", "ID", "II", "III", "IV", "ECEF", "UT"}
        used: dict[str, int] = {}
        for a in re.findall(r"\b[A-Z]{3,6}\b", text):
            used[a] = used.get(a, 0) + 1
        undefined = sorted(a for a, n in used.items() if a not in defined and a not in common and n >= 2)
        if undefined:
            add("info", "약어 정의", "첫 사용 때 풀어 쓴 흔적을 찾지 못한 약어: " + ", ".join(undefined[:15]) + ". 초록에서 정의했어도 본문에서 다시 정의합니다.")

    # 9) 생성형 AI
    ai = p["ai_policy"]
    if ai.get("kind") == "declaration-required":
        if not any(re.search(ai.get("pattern") or r"Generative AI", x, re.I) for x in paras):
            add("warn", "AI 사용 선언", ai.get("note", ""))
    else:
        add("info", "생성형 AI", ai.get("note", ""))
    return issues
