"""학술지 스타일 선택. 설정의 journal_style 또는 도구의 style 인자로 고른다."""

from __future__ import annotations

from . import jant, jpnt

STYLES = {
    "jant": {
        "label": "JANT (한국항행학회논문지)",
        "numbered": True,
        "source": "koni.or.kr 논문작성요령, 2026년 10월호 게재 논문",
    },
    "jpnt": {
        "label": "JPNT (Journal of Positioning, Navigation, and Timing)",
        "numbered": False,
        "source": "jpnt.org 투고 규정(2025-07-02 개정), 2026년 3월호 게재 논문",
    },
}


def resolve(style: str, default: str) -> str:
    s = (style or default or "jant").strip().lower()
    if s not in STYLES:
        raise ValueError(f"지원하지 않는 스타일 '{style}'. 쓸 수 있는 값: {', '.join(STYLES)}")
    return s


def format_reference(style: str, data: dict, abbrev: dict | None = None) -> str:
    return jant.format_reference(data) if style == "jant" else jpnt.format_reference(data, abbrev=abbrev)


def build_reference_list(style: str, items: list[dict], abbrev: dict | None = None) -> list[dict]:
    """jant: 주어진 순서대로 번호. jpnt: 제1저자 성 알파벳순."""
    return jant.build_reference_list(items) if style == "jant" else jpnt.build_reference_list(items, abbrev)
