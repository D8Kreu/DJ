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
from .sources import norm_doi, norm_title, zotero_link, zotero_pdf_link

USER_MARK = "%% ↓ 여기부터는 직접 쓰는 메모입니다. SourceAnchor가 덮어쓰지 않습니다. %%"

VERDICTS = {
    "supports": ("✅", "뒷받침"),
    "partial": ("🟡", "일부 뒷받침"),
    "related": ("⚪", "관련 있으나 뒷받침 안 함"),
    "contradicts": ("⛔", "반박"),
    "cannot_assess": ("❔", "판단 불가"),
}
NEEDS_QUOTE = ("supports", "partial", "contradicts")
LAYER_KO = {"reading": "읽는 논문의 참고문헌", "intro": "입문(리뷰·튜토리얼)", "origin": "원전 후보(많이 인용됐거나 일찍 나온 문헌)", "recent": "최신 연구",
            "added": "추가로 찾은 문헌"}
# 공부 모드의 핵심 구절: 판정 대신 그 구절이 공부 질문에서 하는 역할
ROLES = {"definition": ("📘", "정의"), "equation": ("🧮", "식"), "figure": ("📈", "그림"), "method": ("🛠️", "방법"),
         "result": ("📊", "결과"), "limitation": ("⚠️", "한계")}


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


def paper_key(p: dict) -> str:
    """여러 작업에 나온 같은 논문을 하나로 묶는 열쇠: DOI, 없으면 정규화한 제목."""
    d = norm_doi(p.get("doi") or "")
    return d.lower() if d else "t:" + norm_title(p.get("title") or "")


def topic_tag(concept: str) -> str:
    return "topic/" + (re.sub(r"[^\w가-힣]+", "-", concept).strip("-") or "기타")


def paper_line(p: dict, stem: str = "") -> str:
    bits = ([f"[[{stem}|📄]]"] if stem else []) + [f"**{md(p.get('title') or '(제목 없음)')}**", cite_short(p)]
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


SOURCE_KO = {"zotero": "Zotero", "s2": "Semantic Scholar", "s2_snippet": "Semantic Scholar", "openalex": "OpenAlex"}


def _short(s: str, n: int = 50) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _sources(job: dict) -> list[str]:
    """후보를 낸 출처(검색 순서대로). 외부 MCP 출처는 그 이름 그대로."""
    out: list[str] = []
    for c in job.get("candidates", {}).values():
        for k in (c.get("hits") or {}):
            name = SOURCE_KO.get(k, k)
            if name not in out:
                out.append(name)
    order = ["Zotero", "Semantic Scholar", "OpenAlex"]
    return sorted(out, key=lambda x: order.index(x) if x in order else len(order))


def stage_phrase(cfg: Config, job: dict, sid: str) -> str:
    """일지용 '단계: 산출물' 구절. 사람이 읽기 쉽게 단계마다 무엇이 나왔는지만 적는다."""
    st = job["stages"].get(sid)
    label = cfg.stage_label(sid)
    if not st:
        return f"({label} 없음)"
    cands = job.get("candidates", {})
    ok_arts = [a for a in st["artifacts"] if a.get("ok") is not False]
    if sid == "search":
        if job["mode"] == "learn":
            cs = job.get("concepts", [])
            layered = sum(1 for k in cands if k.startswith("C"))  # 층별 후보(C…)만. 목록 밖에서 더 찾은 문헌(X…)은 따로
            extra = len(cands) - layered
            return (f"{label}: OpenAlex 층별 검색(개념 {len(cs)}개: {'·'.join(cs)}) → 후보 {layered}편"
                    + (f" + 추가로 찾은 문헌 {extra}편" if extra else ""))
        full = sum(1 for c in cands.values() if c.get("level") == "fulltext")
        src = "·".join(_sources(job)) or "검색"
        return f"{label}: {src} → 후보 {len(cands)}편 원문 확인(전문 {full}편)"
    if sid == "collect":
        names = [a.get("label") or a["ref"] for a in ok_arts]
        shown = ", ".join(names[:3]) + (f" 외 {len(names) - 3}편" if len(names) > 3 else "")
        if not names:
            return f"{label}: (확인된 문헌 없음)"
        new = sum(1 for a in ok_arts if a.get("new"))
        old = sum(1 for a in ok_arts if a.get("new") is False)
        if new and old:
            count = f"신규 {new}편 · 기존 {old}편 확인"
        elif old:
            count = f"기존 {old}편 확인"
        elif new:
            count = f"신규 {new}편"
        else:
            count = f"{len(names)}편"
        return f"{label}: {shown} ({count})"
    if sid == "note":
        notes = [a for a in ok_arts if a["kind"] == "note"]
        first = f"「{Path(notes[0]['ref']).stem}」" if notes else ""
        if job["mode"] == "find":
            c = verdict_counts(job)
            bits = [f"뒷받침 {c.get('supports', 0)}"] + [f"{ko} {c[v]}" for v, ko in (("partial", "일부"), ("contradicts", "반박")) if c.get(v)]
            return f"{label}: 근거 노트 {first}(판정 {len(job.get('judgments', {}))}편: {'·'.join(bits)})"
        extra = f" 외 개념 노트 {len(notes) - 1}개" if len(notes) > 1 else ""
        marks = job.get("marks") or {}
        hl = sum(1 for m in marks.values() if m.get("highlights"))
        mk = (f" · 핵심 구절 {len(marks)}개" + (f"(Zotero 하이라이트 {hl}개)" if hl else "")) if marks else ""
        return f"{label}: 읽기 순서 {len(job.get('path', []))}편{mk} · 작업 노트 {first}{extra}"
    if sid == "output":
        # 일지에는 원고에 넣은 문장을 줄이지 않고 그대로 적는다
        text = " ".join((job.get("result") or next((a["ref"] for a in st["artifacts"] if a["kind"] == "text"), "")).split())
        files = [a.get("label") for a in st["artifacts"] if a["kind"] == "file" and a.get("ok")]
        where = " ".join(x for x in (job.get("manuscript", ""), job.get("target", "")) if x)
        if job["mode"] == "find":
            return f"{label}: {where + '에 ' if where else '원고에 '}\"{text}\" 반영" + (f" ({', '.join(files)})" if files else "")
        img = (job.get("summary_image") or {}).get("image")
        pic = f" · 한 장 요약 그림 「{Path(img).stem}」" if img else ""
        if files:
            return f"{label}: {'·'.join(f'「{Path(f).stem}」' for f in files)}{pic} · 이해한 내용 \"{text}\""
        return f"{label}: {pic[3:] + ' · ' if pic else ''}이해한 내용 \"{text}\""
    names = [a.get("label") or a["ref"] for a in ok_arts]
    return f"{label}: {st['summary']}" + (f" ({', '.join(names[:3])})" if names else "")


def log_line(cfg: Config, job: dict) -> str:
    d = dt.date.fromisoformat(job["date"])
    return f"{d.month}/{d.day} · " + " → ".join(stage_phrase(cfg, job, sid) for sid in cfg.stage_ids)


def verdict_counts(job: dict) -> dict:
    c: dict[str, int] = {}
    for j in (job.get("judgments") or {}).values():
        c[j["verdict"]] = c.get(j["verdict"], 0) + 1
    return c


# ---------- 노트 ----------
def study_keyword(job: dict) -> str:
    """공부 작업 노트·공부 노트 제목에 넣을 키워드: 사용자가 준 keyword, 없으면 가장 짧은 개념, 없으면 문장 앞부분."""
    kw = job.get("keyword") or min(job.get("concepts") or [""], key=len) or job["sentence"]
    return safe_name(kw, 30) or "공부"


def note_prefix(job: dict) -> str:
    return "근거 노트" if job["mode"] == "find" else f"작업 노트({study_keyword(job)})"


NOTE_NO_RE = re.compile(r"^(?:근거 노트|작업 노트\(.*\))_(\d{4}-\d{2}-\d{2})_(\d+)$")


STUDY_DIR_RE = re.compile(r"^.+_(\d{4}-\d{2}-\d{2})_(\d+)$")


def job_note_path(cfg: Config, job: dict) -> Path:
    """집필: Evidence/'근거 노트_날짜_n.md'.
    공부: Study/'키워드_날짜_n'/ 폴더 안의 '작업 노트(키워드)_날짜_n.md' (산출물인 공부 노트도 같은 폴더에 들어간다).
    n은 그날 같은 종류 작업의 순번(이미 있는 번호 다음)."""
    if job["mode"] == "find":
        folder = cfg.sa_path / "Evidence"
        used = [int(m.group(2)) for p in (folder.glob("*.md") if folder.is_dir() else [])
                if (m := NOTE_NO_RE.match(p.stem)) and m.group(1) == job["date"]]
        return folder / f"{note_prefix(job)}_{job['date']}_{max(used, default=0) + 1}.md"
    folder = cfg.sa_path / "Study"
    used = [int(m.group(2)) for p in (folder.iterdir() if folder.is_dir() else [])
            if (m := (STUDY_DIR_RE.match(p.name) if p.is_dir() else NOTE_NO_RE.match(p.stem) if p.suffix == ".md" else None))
            and m.group(1) == job["date"]]
    tail = f"{job['date']}_{max(used, default=0) + 1}"
    return folder / f"{study_keyword(job)}_{tail}" / f"{note_prefix(job)}_{tail}.md"


def study_output_path(cfg: Config, job: dict) -> Path:
    """공부 노트(공부 작업의 산출물로 만드는 공부 페이지) 경로: 작업 노트와 같은 폴더의 '공부 노트(키워드)_날짜_n.md'.
    n은 작업 노트의 번호를 그대로 쓴다."""
    work = cfg.vault_path / job["note"] if job.get("note") else job_note_path(cfg, job)
    n = work.stem.rsplit("_", 1)[-1]
    return work.parent / f"공부 노트({study_keyword(job)})_{job['date']}_{n}.md"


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
        # Obsidian 노트(.md)면 바로 열 수 있게 링크로, 그 밖의 파일은 이름만
        p = Path(a["ref"])
        return (f"[[{p.stem}]]" if p.suffix.lower() == ".md" else f"`{p.name}`") + mark
    return md(a.get("label") or a["ref"]) + mark


def manuscript_stem(name: str) -> str:
    return safe_name(name, 80)


def cited_keys(job: dict) -> list[str]:
    """이 작업에서 사용자가 골라 Zotero로 확인한 문헌(수집 단계)의 paper_key."""
    refs = {a["ref"] for a in (job["stages"].get("collect") or {}).get("artifacts", []) if a.get("ok")}
    return [paper_key(c) for c in job["candidates"].values() if c.get("citekey") and c["citekey"] in refs]


CHECK_RE = re.compile(r"^\s*- \[([ xX])\] .*\^check-([a-z0-9]+)\s*$", re.M)


def read_checks(cfg: Config, job: dict) -> int:
    """근거 노트의 '원문에서 확인함' 체크박스를 읽어 판정 기록에 반영한다. 바뀐 개수를 돌려준다."""
    if not job.get("note"):
        return 0
    path = cfg.vault_path / job["note"]
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8").split(USER_MARK, 1)[0]
    changed = 0
    for mark, pid in CHECK_RE.findall(text):
        j = (job.get("judgments") or {}).get(pid.upper()) or (job.get("marks") or {}).get(pid.upper())
        if not j:
            continue
        on = mark.lower() == "x"
        if bool(j.get("checked")) != on:
            j["checked"] = on
            j["checked_at"] = now() if on else ""
            changed += 1
    return changed


def quoted(job: dict) -> dict:
    """인용문이 있는 판정(근거 찾기)과 핵심 구절(공부)."""
    q = {pid: j for pid, j in (job.get("judgments") or {}).items() if j.get("quote")}
    q.update({mid: m for mid, m in (job.get("marks") or {}).items() if m.get("quote")})
    return q


def check_count(job: dict, pids: list[str] | None = None) -> tuple[int, int]:
    q = quoted(job)
    if pids is not None:
        q = {p: j for p, j in q.items() if p in pids}
    return sum(1 for j in q.values() if j.get("checked")), len(q)


def write_job_note(cfg: Config, job: dict, stems: dict | None = None) -> Path:
    """stems(paper_key → 논문 노트 이름)를 주면 논문·원고·개념 노트로 가는 링크를 단다.
    쓰기 전에 사용자가 체크한 '원문에서 확인함'을 먼저 읽어 들여 잃지 않는다."""
    stems = stems or {}
    read_checks(cfg, job)
    path = cfg.vault_path / job["note"] if job.get("note") else job_note_path(cfg, job)
    job["note"] = rel(cfg, path)
    counts = verdict_counts(job)
    done = [s for s in cfg.stage_ids if job["stages"].get(s)]
    concepts = job.get("concepts", []) if job["mode"] == "find" else []
    cited = [stems[k] for k in cited_keys(job) if k in stems]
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
    if job.get("withdrawn"):
        fm.append("withdrawn: true")
    if job["mode"] == "find":
        fm += [f"supports: {counts.get('supports', 0)}", f"partial: {counts.get('partial', 0)}", f"contradicts: {counts.get('contradicts', 0)}"]
        ck, tot = check_count(job)
        fm.append(f"quotes_checked: {ystr(f'{ck}/{tot}')}")
        if job.get("manuscript"):
            fm.append(f"manuscript: {ystr('[[' + manuscript_stem(job['manuscript']) + ']]')}")
        if job.get("target"):
            fm.append(f"target: {ystr(job['target'])}")
        if cited:
            fm += ["cited:"] + [f"  - {ystr('[[' + s + ']]')}" for s in cited]
        if concepts:
            fm += ["concepts:"] + [f"  - {ystr('[[' + safe_name(c, 60) + ']]')}" for c in concepts]
    else:
        fm += ["concepts: [" + ", ".join(ystr(c) for c in job.get("concepts", [])) + "]"]
        if job.get("marks"):
            ck, tot = check_count(job)
            fm += [f"key_passages: {tot}", f"quotes_checked: {ystr(f'{ck}/{tot}')}"]
    fm += ["tags:", f"  - sourceanchor/{'evidence' if job['mode'] == 'find' else 'study'}"] + [f"  - {topic_tag(c)}" for c in concepts] + ["---", ""]
    title = "근거 찾기" if job["mode"] == "find" else "공부"
    lines = fm + [
        f"# {job['id']} · {title}",
        "",
        "> [!quote] 문장",
        f"> {job['sentence']}",
        "",
    ]
    if job.get("withdrawn"):
        w = job["withdrawn"]
        lines += ["> [!warning] 원고 반영 취소", f"> {w.get('at', '')} · {w.get('reason', '')}", "> 이 작업은 1회로 세지 않습니다.", ""]
    if job.get("manuscript") or job.get("target"):
        ms = f"[[{manuscript_stem(job['manuscript'])}]]" if job.get("manuscript") and stems is not None and job["mode"] == "find" else (job.get("manuscript") or "-")
        lines.append(f"- **원고**: {ms}" + (f" › {job['target']}" if job.get("target") else ""))
    if concepts:
        lines.append("- **개념**: " + " · ".join(f"[[{safe_name(c, 60)}]]" for c in concepts))
    if cited:
        lines.append("- **인용한 문헌**: " + " · ".join(f"[[{s}]]" for s in cited))
    if job.get("reading"):
        lines.append(f"- **읽던 논문**: {job['reading'].get('label', '')}" + (f" · {job['reading'].get('page')}" if job["reading"].get("page") else ""))
    lines.append("- **검색어**: " + ", ".join(f"`{q}`" for q in job.get("queries", [])))
    lines.append("")
    if job["mode"] == "find":
        lines += _find_body(job, stems)
    else:
        lines += _study_body(job, stems)
    lines += ["", "## 기록", *_stage_table(cfg, job)]
    if job.get("result"):
        lines += ["", "## 결과", job["result"]]
    write_note(path, "\n".join(lines))
    return path


def _find_body(job: dict, stems: dict | None = None) -> list[str]:
    stems = stems or {}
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
        lines += ["", f"### {icon} {ko} · {pid}", paper_line(p, stems.get(paper_key(p), "")), f"- 근거 수준: {LEVEL_KO.get(j.get('level', ''), j.get('level', ''))}" + (f" · {j['where']}" if j.get("where") else "")]
        if j.get("reason"):
            lines += [f"- 이유: {j['reason']}"]
        if j.get("quote"):
            lines += [""] + scrap_block(p, j, pid)
    rest = [pid for pid in job["candidates"] if pid not in js]
    if rest:
        lines += ["", "## 판정하지 않은 후보", ""]
        for pid in rest:
            p = job["candidates"][pid]
            lines.append(f"- {pid} · {paper_line(p, stems.get(paper_key(p), ''))} · {LEVEL_KO.get(p.get('level', ''), '')}")
    return lines


SRC_KO = {"zotero": "Zotero PDF", "oa": "공개 PDF", "snippet": "본문 발췌", "abstract": "초록"}


def source_kind(j: dict) -> str:
    src = j.get("src") or {}
    origin = src.get("origin", "")
    kind = "zotero" if origin.startswith("Zotero PDF") else "oa" if origin.startswith("공개 원문") else j.get("level", "")
    label = SRC_KO.get(kind, LEVEL_KO.get(kind, kind))
    return label + (" · OCR로 읽음" if src.get("ocr_pdf") else "")


def scrap_block(p: dict, j: dict, pid: str) -> list[str]:
    """원문 스크랩: 인용문 앞뒤 문맥, 원문을 그 쪽으로 여는 링크, 사용자가 직접 확인했는지 체크박스."""
    loc = j.get("loc") or {}
    src = j.get("src") or {}
    segs = loc.get("segments") or []
    page = next((s.get("page") for s in segs if s.get("page")), None)
    head = f"> [!quote] 원문 스크랩 · {j.get('where') or '쪽 없음'} · {source_kind(j)}"
    body = loc.get("context") or f"=={j['quote']}=="
    out = [head, f"> {body}"]
    if j.get("level") == "abstract":
        out.append("> *(초록에서 찾은 문장입니다. 본문의 세부 내용은 원문에서 확인하세요.)*")
    links = []
    hl = (j.get("highlights") or [{}])[0]
    if src.get("attachment"):
        links.append(f"[Zotero에서 {'p. ' + str(page) if page else 'PDF'} 열기{' (하이라이트)' if hl.get('key') else ''}]({zotero_pdf_link(src['attachment'], page, hl.get('key', ''))})")
    elif src.get("pdf_url"):
        links.append(f"[공개 PDF {'p. ' + str(page) if page else ''} 열기]({src['pdf_url']}{'#page=' + str(page) if page else ''})")
    if p.get("doi"):
        links.append(f"[DOI 원문](https://doi.org/{p['doi']})")
    if p.get("zotero_key") and not src.get("attachment"):
        links.append(f"[Zotero 항목]({zotero_link(p['zotero_key'])})")
    if links:
        out.append("- 원문 열기: " + " · ".join(links))
    if hl.get("key"):
        out.append(f"- Zotero 하이라이트: ✅ {len(j.get('highlights') or [])}개")
    if src.get("scanned") and not src.get("ocr_pdf"):
        out.append("- ⚠️ PDF가 스캔 이미지라 본문과 자동 대조하지 못했습니다(OCRmyPDF를 설치하면 자동으로 읽습니다). 원문에서 직접 확인하세요.")
    when = f" ({j['checked_at']})" if j.get("checked") and j.get("checked_at") else ""
    out.append(f"- [{'x' if j.get('checked') else ' '}] 원문에서 이 문장을 직접 확인함{when} ^check-{pid.lower()}")
    return out


def _study_body(job: dict, stems: dict | None = None) -> list[str]:
    stems = stems or {}
    lines = []
    if (img := job.get("summary_image")) and img.get("image"):
        lines += ["> [!tip]- 한 장 요약 (펼쳐 보기) · 공부 노트에도 들어 있습니다", f"> ![[{Path(img['image']).name}]]", ""]
    path = job.get("path") or []
    if path:
        lines += ["## 읽는 순서", ""]
        for i, step in enumerate(path, start=1):
            p = job["candidates"].get(step["id"], {})
            lines.append(f"{i}. {paper_line(p, stems.get(paper_key(p), '') if p else '')} — {LAYER_KO.get(p.get('layer', ''), '')}")
            if step.get("read"):
                lines.append(f"    - 읽을 부분: {step['read']}")
            if step.get("why"):
                lines.append(f"    - 왜: {step['why']}")
        lines.append("")
    lines += _marks_body(job, stems)
    # 검색 후보는 읽지 않은 목록이라 접어 둔다. 저장해 읽은 문헌과 섞여 보이지 않게 한다.
    cand, n = [], 0
    for c in job.get("concepts", []):
        cand.append(f"### {c}")
        for layer in ("reading", "intro", "origin", "recent"):
            ids = [pid for pid, p in job["candidates"].items() if p.get("concept") == c and p.get("layer") == layer]
            if ids:
                cand.append(f"- **{LAYER_KO[layer]}**")
                for pid in ids:
                    cand.append(f"    - {pid} · {paper_line(job['candidates'][pid])}")
                n += len(ids)
        cand.append("")
    lines += ["## 개념별 후보", "",
              f"> [!note]- 검색 후보 {n}편 (펼쳐 보기) · 저장해 읽은 문헌은 위 '읽는 순서'와 '핵심 구절'에 있습니다"]
    lines += [f"> {x}" if x else ">" for x in cand]
    lines.append("")
    added = [pid for pid, p in job["candidates"].items() if p.get("layer") == "added"]
    if added:
        lines.append(f"### {LAYER_KO['added']}")
        lines += [f"- {pid} · {paper_line(job['candidates'][pid])}" for pid in added]
        lines.append("")
    return lines


def _marks_body(job: dict, stems: dict | None = None) -> list[str]:
    """공부 질문마다 Claude가 원문에서 찾아 기록한 핵심 구절. 구절마다 원문 스크랩·원문 여는 링크·확인 체크박스가 붙는다."""
    stems = stems or {}
    marks = job.get("marks") or {}
    if not marks:
        return []
    ck, tot = check_count(job, list(marks))
    lines = ["## 핵심 구절", "",
             f"> 공부 질문마다 원문에서 찾은 문장입니다. 원문과 대조한 뒤 체크하세요 (현재 {ck}/{tot}).", ""]
    questions = job.get("questions") or {}
    order = list(questions) + sorted({m.get("question", "") for m in marks.values()} - set(questions))

    def num(mid: str) -> int:
        return int(mid[1:]) if mid[1:].isdigit() else 0

    # 논문별 한눈에 보기: 어느 논문에서 몇 개를, 어느 질문에 답하려고 뽑았는지
    by_paper: dict[str, list[str]] = {}
    for mid in sorted(marks, key=num):
        by_paper.setdefault(marks[mid]["paper"], []).append(mid)
    lines += ["| 논문 | 구절 | 질문 |", "| --- | --- | --- |"]
    for pid, mids in by_paper.items():
        p = job["candidates"].get(pid, {})
        stem = stems.get(paper_key(p), "")
        name = f"[[{stem}\\|{cite_short(p)}]]" if stem else cite_short(p)
        qs = [q for q in order if any(marks[m].get("question", "") == q for m in mids)]
        lines.append(f"| {name} · {pid} | {len(mids)}개 | {', '.join(qs)} |")
    lines.append("")

    for qid in order:
        ms = sorted(((mid, m) for mid, m in marks.items() if m.get("question", "") == qid), key=lambda kv: num(kv[0]))
        if not ms:
            continue
        lines += [f"### {qid} · {questions.get(qid, '(질문 없음)')}", ""]
        # 같은 논문의 구절을 모아, 논문 정보는 한 번만 보여 준다
        groups: dict[str, list] = {}
        for mid, m in ms:
            groups.setdefault(m["paper"], []).append((mid, m))
        for pid, items in groups.items():
            p = job["candidates"].get(pid, {})
            lines += [f"#### 📄 {cite_short(p)} · {pid} · 구절 {len(items)}개", paper_line(p, stems.get(paper_key(p), "")), ""]
            for mid, m in items:
                icon, ko = ROLES.get(m.get("role", ""), ("🔖", m.get("role", "")))
                lines.append(f"##### {icon} {ko} · {mid}" + (f" — {m['note']}" if m.get("note") else ""))
                lines += scrap_block(p, m, mid) + [""]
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
