"""참고문헌 형식 선택.

  - "jant", "jpnt": 내장 형식기 (CSL 스타일이 없는 국내 학술지)
  - 그 밖의 이름: CSL 스타일 ID로 보고 Zotero에 맡긴다 (ieee, apa, nature, elsevier-harvard … zotero.org/styles의 1만여 개)
style을 비우면 학술지 프로필의 reference 설정을 따른다.
"""

from __future__ import annotations

import re

from . import jant, jpnt, profiles
from .config import Config
from .zotero import Zotero, ZoteroError

BUILTIN = {"jant": "JANT (한국항행학회논문지)", "jpnt": "JPNT"}


def resolve(cfg: Config, style: str = "") -> tuple[str, str]:
    """(종류, ID). 종류는 'jant' | 'jpnt' | 'csl'."""
    s = (style or "").strip()
    if not s:
        ref = profiles.get_profile(cfg)["reference"]
        fm = ref.get("formatter", "csl")
        return (fm, fm) if fm in BUILTIN else ("csl", ref.get("csl") or "apa")
    if s.lower() in BUILTIN:
        return s.lower(), s.lower()
    return "csl", s


def label(kind: str, sid: str) -> str:
    return BUILTIN[kind] if kind in BUILTIN else f"CSL '{sid}' (Zotero)"


_NUM_PREFIX = re.compile(r"^\s*(\[\d+\]|\(\d+\)|\d+\.)\s*")


def format_one(cfg: Config, zot: Zotero | None, item: dict, style: str = "") -> str:
    """항목 하나를 번호 없이 한 줄로."""
    kind, sid = resolve(cfg, style)
    d = item["data"]
    if kind == "jant":
        return jant.format_reference(d)
    if kind == "jpnt":
        return jpnt.format_reference(d, abbrev=cfg.journal_abbrev)
    try:
        return _NUM_PREFIX.sub("", (zot or Zotero(cfg.zotero_base)).bib(item["key"], sid))
    except ZoteroError:
        return jant.format_reference(d)  # Zotero에 닿지 못하면 IEEE식으로 대신한다


def build_reference_list(cfg: Config, zot: Zotero, items: list[dict], style: str = "") -> tuple[list[dict], dict]:
    """참고문헌 목록을 만든다.

    반환: ([{citekey, reference, cite, note}], {"kind", "id", "numbered", "order"})
    번호식이면 준 순서(= 인용 순서)대로 번호를 붙이고, 저자-연도식이면 알파벳순으로 정렬한다.
    """
    kind, sid = resolve(cfg, style)
    if kind == "jant":
        refs = [{"citekey": r["citekey"], "reference": r["reference"], "cite": r["narrative"], "note": r.get("note", "")} for r in jant.build_reference_list(items)]
        return refs, {"kind": kind, "id": sid, "numbered": True, "order": "주어진 순서 = 인용 순서"}
    if kind == "jpnt":
        refs = [{"citekey": r["citekey"], "reference": r["reference"], "cite": f"{r['narrative']} / {r['parenthetical']}", "note": ""} for r in jpnt.build_reference_list(items, cfg.journal_abbrev)]
        return refs, {"kind": kind, "id": sid, "numbered": False, "order": "제1저자 성 알파벳순"}

    raw = [(it, zot.bib(it["key"], sid)) for it in items]
    m = _NUM_PREFIX.match(raw[0][1]) if raw else None
    if m:  # 번호식 CSL: 접두 모양([1] / 1. / (1))을 유지하고 준 순서대로 다시 매긴다
        shape = m.group(1)
        fmt = "[{}] " if shape.startswith("[") else ("({}) " if shape.startswith("(") else "{}. ")
        refs = []
        for n, (it, text) in enumerate(raw, start=1):
            refs.append({"citekey": Zotero.citekey_of(it), "reference": fmt.format(n) + _NUM_PREFIX.sub("", text), "cite": f"[{n}]", "note": ""})
        return refs, {"kind": kind, "id": sid, "numbered": True, "order": "주어진 순서 = 인용 순서"}
    refs = []
    for it, text in sorted(raw, key=lambda p: p[1].casefold()):
        d = it["data"]
        refs.append({"citekey": Zotero.citekey_of(it), "reference": text, "cite": f"{jpnt.intext_author(d)} ({jpnt.year_of(d)})", "note": ""})
    return refs, {"kind": kind, "id": sid, "numbered": False, "order": "알파벳순"}
