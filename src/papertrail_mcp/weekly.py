"""주간 사용 일지 docx 서식 채우기."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from .config import Config
from .store import Ledger, log_line, week_summary


def export_docx(cfg: Config, led: Ledger, monday: dt.date) -> Path:
    import docx

    form = Path(cfg.log_form_docx) if cfg.log_form_docx else None
    if not form or not form.is_file():
        raise FileNotFoundError(
            "일지 서식 파일이 설정되지 않았습니다. papertrail.config.json의 \"log_form_docx\"에 '주간 사용 일지 서식' docx 경로를 적으세요."
        )
    s = week_summary(cfg, led, monday)
    runs = [r for r in s["runs"] if r.get("counted")]
    doc = docx.Document(str(form))
    tables = doc.tables
    if len(tables) < 2:
        raise ValueError("서식에서 표 2개(이름·주차, 날짜·단계별 기록)를 찾지 못했습니다.")
    # 표 1: 이름 | 주차
    t0 = tables[0]
    if len(t0.rows) >= 2:
        t0.rows[1].cells[0].text = cfg.student_name or ""
        t0.rows[1].cells[1].text = s["label"] or f"{monday:%m/%d} ~ {monday + dt.timedelta(days=6):%m/%d}"
    # 표 2: 날짜 | 단계별 기록
    t1 = tables[1]
    while len(t1.rows) - 1 < len(runs):
        t1.add_row()
    for i, r in enumerate(runs, start=1):
        d = dt.date.fromisoformat(r["date"])
        t1.rows[i].cells[0].text = f"{d.month}/{d.day}"
        t1.rows[i].cells[1].text = log_line(cfg, r).split(" · ", 1)[1]
    out_dir = Path(cfg.log_export_dir) if cfg.log_export_dir else form.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"주간사용일지_{monday:%Y-%m-%d}주_{cfg.student_name or '이름'}.docx"
    doc.save(str(out))
    return out
