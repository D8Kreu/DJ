"""기록(ledger.json)과 Obsidian 노트. ledger가 원본이고 노트는 거기서 다시 만든다.
노트의 메모 구분선 아래는 사용자가 쓴 내용이므로 보존한다."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

from .config import Config
from .fulltext import LEVEL_KO, page_ref
from .sources import zotero_link

USER_MARK = "%% ↓ 여기부터는 직접 쓰는 메모입니다. SourceAnchor가 덮어쓰지 않습니다. %%"

VERDICTS = {
    "supports": ("✅", "뒷받침"),
    "partial": ("🟡", "일부 뒷받침"),
    "related": ("⚪", "관련 있으나 뒷받침 안 함"),
    "contradicts": ("⛔", "반박"),
    "cannot_assess": ("❔", "판단 불가"),
}
NEEDS_QUOTE = ("supports", "partial", "contradicts")
LAYER_KO = {"reading": "읽는 논문의 참고문헌", "intro": "입문(리뷰·튜토리얼)", "origin": "원전 후보(많이 인용됐거나 일찍 나온 문헌)", "recent": "최신 연구"}


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def safe_name(s: str, maxlen: int = 60) -> str:
    s = re.sub(r'[\\/:*?"<>|#^\[\]]', " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:maxlen].rstrip(" .")


def ystr(s) -> str:
    return json.dumps(str(s), ensure_ascii=False)


def md(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def week_monday(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def write_note(path: Path, body: str) -> None:
    tail = ""
    if path.is_file():
        old = path.read_text(encoding="utf-8")
        if USER_MARK in old:
            tail = old.split(USER_MARK, 1)[1]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.rstrip() + "\n\n" + USER_MARK + (tail if tail else "\n"), encoding="utf-8")


def rel(cfg: Config, p: Path) -> str:
    return p.relative_to(cfg.vault_path).as_posix()


# ---------- ledger ----------
class Ledger:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.path = cfg.data_path / "ledger.json"
        self.data = {"jobs": {}}
        if self.path.is_file():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
            self.data.setdefault("jobs", {})

    @property
    def jobs(self) -> dict:
        return self.data["jobs"]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def new_id(self, day: dt.date) -> str:
        prefix = f"J-{day:%Y%m%d}-"
        n = 1 + max([int(k.rsplit("-", 1)[1]) for k in self.jobs if k.startswith(prefix)] or [0])
        return f"{prefix}{n:02d}"

    def get(self, job_id: str) -> dict:
        j = self.jobs.get(job_id.strip())
        if not j:
            recent = ", ".join(list(self.jobs)[-5:]) or "없음"
            raise KeyError(f"작업 '{job_id}'이 없습니다. 최근 작업: {recent}")
        return j

    def in_week(self, monday: dt.date) -> list[dict]:
        end = monday + dt.timedelta(days=7)
        return sorted([j for j in self.jobs.values() if monday <= dt.date.fromisoformat(j["date"]) < end], key=lambda j: j["id"])


# ---------- 표기 ----------
def cite_short(p: dict) -> str:
    a = p.get("authors") or []
    who = a[0] if a else "저자 미상"
    ko = bool(a) and any("가" <= ch <= "힣" for ch in a[0])
    if len(a) == 2:
        who = f"{a[0]}, {a[1]}" if ko else f"{a[0]} and {a[1]}"
    elif len(a) > 2:
        who = f"{a[0]} 외" if ko else f"{a[0]} et al."
    return f"{who} {p.get('year') or 'n.d.'}"


def paper_line(p: dict) -> str:
    bits = [f"**{md(p.get('title') or '(제목 없음)')}**", cite_short(p)]
    if p.get("venue"):
        bits.append(f"*{md(p['venue'])}*")
    if p.get("doi"):
        bits.append(f"[DOI](https://doi.org/{p['doi']})")
    if p.get("zotero_key"):
        bits.append(f"[Zotero]({zotero_link(p['zotero_key'])})")
    return " · ".join(bits)


# ---------- 단계 ----------
def set_stage(job: dict, sid: str, summary: str, artifacts: list[dict], replace: bool = False) -> None:
    st = job["stages"].setdefault(sid, {"summary": "", "artifacts": [], "at": now()})
    st["summary"], st["at"] = summary, now()
    if replace:
        st["artifacts"] = []
    for a in artifacts:
        st["artifacts"] = [x for x in st["artifacts"] if (x["kind"], x["ref"]) != (a["kind"], a["ref"])] + [a]


def missing_stages(cfg: Config, job: dict) -> list[str]:
    miss = []
    for sid in cfg.stage_ids:
        st = job["stages"].get(sid)
        if not st or not st["artifacts"]:
            miss.append(f"{cfg.stage_label(sid)}: 기록 없음")
        elif any(a.get("ok") is False for a in st["artifacts"]):
            miss.append(f"{cfg.stage_label(sid)}: 확인되지 않은 산출물")
    return miss


def log_line(cfg: Config, job: dict) -> str:
    d = dt.date.fromisoformat(job["date"])
    parts = []
    for sid in cfg.stage_ids:
        st = job["stages"].get(sid)
        if not st:
            parts.append(f"({cfg.stage_label(sid)} 없음)")
            continue
        names = [a.get("label") or a["ref"] for a in st["artifacts"]]
        shown = ", ".join(names[:3]) + (f" 외 {len(names) - 3}개" if len(names) > 3 else "")
        parts.append(f"{st['summary']}({shown})" if shown and shown not in st["summary"] else st["summary"])
    return f"{d.month}/{d.day} · " + " → ".join(parts)


def verdict_counts(job: dict) -> dict:
    c: dict[str, int] = {}
    for j in (job.get("judgments") or {}).values():
        c[j["verdict"]] = c.get(j["verdict"], 0) + 1
    return c


# ---------- 노트 ----------
def job_note_path(cfg: Config, job: dict) -> Path:
    sub = "Evidence" if job["mode"] == "find" else "Study"
    short = "J" + job["id"].rsplit("-", 1)[1]
    return cfg.sa_path / sub / f"{job['date']} {short} {safe_name(job['sentence'], 50)}.md"


def _stage_table(cfg: Config, job: dict) -> list[str]:
    lines = ["| 단계 | 한 일 | 산출물 | 기록 시각 |", "| --- | --- | --- | --- |"]
    for sid in cfg.stage_ids:
        st = job["stages"].get(sid)
        if st:
            arts = "<br>".join(_art(a) for a in st["artifacts"]) or "-"
            lines.append(f"| {cfg.stage_label(sid)} | {md(st['summary'])} | {arts} | {st['at']} |")
        else:
            lines.append(f"| {cfg.stage_label(sid)} | (아직 없음) | - | - |")
    return lines


def _art(a: dict) -> str:
    mark = "" if a.get("ok") in (True, None) else " ⚠️확인 실패"
    if a["kind"] == "zotero" and a.get("link"):
        return f"[{md(a.get('label') or a['ref'])}]({a['link']}){mark}"
    if a["kind"] == "note":
        return f"[[{Path(a['ref']).stem}]]{mark}"
    if a["kind"] == "file":
        return f"`{Path(a['ref']).name}`{mark}"
    return md(a.get("label") or a["ref"]) + mark


def write_job_note(cfg: Config, job: dict) -> Path:
    path = cfg.vault_path / job["note"] if job.get("note") else job_note_path(cfg, job)
    job["note"] = rel(cfg, path)
    counts = verdict_counts(job)
    done = [s for s in cfg.stage_ids if job["stages"].get(s)]
    fm = [
        "---",
        f"type: {'sa-evidence' if job['mode'] == 'find' else 'sa-study'}",
        f"job_id: {job['id']}",
        f"date: {job['date']}",
        f"week: {week_monday(dt.date.fromisoformat(job['date'])).isoformat()}",
        f"sentence: {ystr(job['sentence'])}",
        f"status: {'완료' if job['status'] == 'finished' else '진행중'}",
        f"counted: {'true' if job.get('counted') else 'false'}",
        f"stages_done: [{', '.join(done)}]",
    ]
    if job["mode"] == "find":
        fm += [f"supports: {counts.get('supports', 0)}", f"partial: {counts.get('partial', 0)}", f"contradicts: {counts.get('contradicts', 0)}"]
    else:
        fm += ["concepts: [" + ", ".join(ystr(c) for c in job.get("concepts", [])) + "]"]
    fm += ["tags:", f"  - sourceanchor/{'evidence' if job['mode'] == 'find' else 'study'}", "---", ""]
    title = "근거 찾기" if job["mode"] == "find" else "공부"
    lines = fm + [
        f"# {job['id']} · {title}",
        "",
        "> [!quote] 문장",
        f"> {job['sentence']}",
        "",
        "> [!summary] 일지용 한 줄",
        f"> {log_line(cfg, job)}",
        "",
    ]
    if job.get("manuscript") or job.get("target"):
        lines.append(f"- **원고**: {job.get('manuscript') or '-'}" + (f" › {job['target']}" if job.get("target") else ""))
    if job.get("reading"):
        lines.append(f"- **읽던 논문**: {job['reading'].get('label', '')}" + (f" · {job['reading'].get('page')}" if job["reading"].get("page") else ""))
    lines.append("- **검색어**: " + ", ".join(f"`{q}`" for q in job.get("queries", [])))
    lines.append("")
    if job["mode"] == "find":
        lines += _find_body(job)
    else:
        lines += _study_body(job)
    lines += ["", "## 기록", *_stage_table(cfg, job)]
    if job.get("result"):
        lines += ["", "## 결과", job["result"]]
    write_note(path, "\n".join(lines))
    return path


def _find_body(job: dict) -> list[str]:
    js = job.get("judgments") or {}
    counts = verdict_counts(job)
    lines = ["## 판정 요약", ""]
    if js:
        lines.append(" · ".join(f"{VERDICTS[v][0]} {VERDICTS[v][1]} {n}" for v, n in counts.items()))
    else:
        lines.append("아직 판정하지 않았습니다.")
    order = ["supports", "partial", "contradicts", "related", "cannot_assess"]
    for pid, j in sorted(js.items(), key=lambda kv: (order.index(kv[1]["verdict"]), kv[0])):
        p = job["candidates"][pid]
        icon, ko = VERDICTS[j["verdict"]]
        lines += ["", f"### {icon} {ko} · {pid}", paper_line(p), f"- 근거 수준: {LEVEL_KO.get(j.get('level', ''), j.get('level', ''))}" + (f" · {j['where']}" if j.get("where") else "")]
        if j.get("quote"):
            lines += ["", f"> {j['quote']}"]
        if j.get("reason"):
            lines += ["", f"- 이유: {j['reason']}"]
    rest = [pid for pid in job["candidates"] if pid not in js]
    if rest:
        lines += ["", "## 판정하지 않은 후보", ""]
        for pid in rest:
            p = job["candidates"][pid]
            lines.append(f"- {pid} · {paper_line(p)} · {LEVEL_KO.get(p.get('level', ''), '')}")
    return lines


def _study_body(job: dict) -> list[str]:
    lines = []
    path = job.get("path") or []
    if path:
        lines += ["## 읽는 순서", ""]
        for i, step in enumerate(path, start=1):
            p = job["candidates"].get(step["id"], {})
            lines.append(f"{i}. {paper_line(p)} — {LAYER_KO.get(p.get('layer', ''), '')}")
            if step.get("read"):
                lines.append(f"    - 읽을 부분: {step['read']}")
            if step.get("why"):
                lines.append(f"    - 왜: {step['why']}")
        lines.append("")
    lines += ["## 개념별 후보", ""]
    for c in job.get("concepts", []):
        lines.append(f"### {c}")
        for layer in ("reading", "intro", "origin", "recent"):
            ids = [pid for pid, p in job["candidates"].items() if p.get("concept") == c and p.get("layer") == layer]
            if ids:
                lines.append(f"- **{LAYER_KO[layer]}**")
                for pid in ids:
                    lines.append(f"    - {pid} · {paper_line(job['candidates'][pid])}")
        lines.append("")
    return lines


CONCEPT_BEGIN = "%% sa:begin {id} %%"
CONCEPT_END = "%% sa:end {id} %%"


def write_concept_note(cfg: Config, job: dict, concept: str) -> Path:
    """개념 노트에 이 작업의 읽기 목록 구역을 넣거나 바꾼다. 구역 밖의 내용은 건드리지 않는다."""
    path = cfg.sa_path / "Concepts" / f"{safe_name(concept, 60)}.md"
    begin, end = CONCEPT_BEGIN.format(id=job["id"]), CONCEPT_END.format(id=job["id"])
    steps = [s for s in job.get("path", []) if job["candidates"].get(s["id"], {}).get("concept") in (concept, None, "")]
    block = [begin, f"## {job['date']} · {job['id']}", f"> {job['sentence']}", ""]
    for i, step in enumerate(steps, start=1):
        p = job["candidates"].get(step["id"], {})
        block.append(f"{i}. {paper_line(p)} — {LAYER_KO.get(p.get('layer', ''), '')}" + (f" · 읽을 부분: {step['read']}" if step.get("read") else ""))
    block += ["", f"작업 노트: [[{Path(job['note']).stem}]]" if job.get("note") else "", end]
    text = "\n".join(block)
    if path.is_file():
        old = path.read_text(encoding="utf-8")
        if begin in old and end in old:
            new = old.split(begin, 1)[0] + text + old.split(end, 1)[1]
        else:
            new = old.rstrip() + "\n\n" + text + "\n"
    else:
        new = "\n".join(["---", "type: sa-concept", f"concept: {ystr(concept)}", "tags:", "  - sourceanchor/concept", "---", "", f"# {concept}", "", "%% 정의와 이해한 내용을 직접 적으세요. 아래 읽기 목록 구역은 SourceAnchor가 관리합니다. %%", "", text, ""])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    return path


# ---------- 주간 ----------
def week_summary(cfg: Config, led: Ledger, monday: dt.date) -> dict:
    jobs = led.in_week(monday)
    counted = [j for j in jobs if j.get("counted")]
    return {
        "monday": monday,
        "jobs": jobs,
        "counted": len(counted),
        "recognized": min(len(counted), int(cfg.weekly_cap)),
        "cap": int(cfg.weekly_cap),
        "label": (cfg.course_weeks or {}).get(monday.isoformat(), ""),
    }


def write_weekly_note(cfg: Config, led: Ledger, monday: dt.date) -> Path:
    s = week_summary(cfg, led, monday)
    path = cfg.sa_path / "Weekly" / f"{monday.isoformat()} 주간 사용일지.md"
    lines = [
        "---", "type: sa-weekly", f"week: {monday.isoformat()}", f"jobs_counted: {s['counted']}", f"jobs_recognized: {s['recognized']}",
        "tags:", "  - sourceanchor/weekly", "---", "",
        f"# 주간 사용 일지 · {monday:%Y-%m-%d} ~ {monday + dt.timedelta(days=6):%m-%d}" + (f" ({s['label']})" if s["label"] else ""),
        "",
        f"- 끝까지 수행: **{s['counted']}회** (주당 인정 상한 {s['cap']}회 → 인정 {s['recognized']}회)",
        f"- 미완료: {len(s['jobs']) - s['counted']}건",
        "",
        "| 날짜 | 모드 | 단계별 기록 | 작업 노트 | 인정 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for j in s["jobs"]:
        d = dt.date.fromisoformat(j["date"])
        note = f"[[{Path(j['note']).stem}]]" if j.get("note") else j["id"]
        lines.append(f"| {d.month}/{d.day} | {'근거' if j['mode'] == 'find' else '공부'} | {md(log_line(cfg, j).split(' · ', 1)[1])} | {note} | {'○' if j.get('counted') else '×'} |")
    write_note(path, "\n".join(lines))
    return path
