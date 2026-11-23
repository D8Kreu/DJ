"""기록 저장(ledger.json)과 Obsidian 노트 생성.

ledger.json이 원본이고, 노트는 거기서 다시 만들어 낸다. 노트의 메모 구분선 아래는 사용자가 쓴 내용이므로 보존한다.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

from . import jpnt, styles
from .config import Config
from .zotero import Zotero, select_link

USER_MARK = "%% ↓ 여기부터는 직접 쓰는 메모입니다. PaperTrail이 덮어쓰지 않습니다. %%"
STATUS_ICON = {"verified": "✅", "mismatch": "❌", "not_found": "❌", "partial": "⚠️", "unverified": "⬜", "error": "⚠️"}
STATUS_KO = {
    "verified": "검증됨",
    "mismatch": "불일치",
    "not_found": "원문에서 찾지 못함",
    "partial": "부분 확인",
    "unverified": "미검증",
    "error": "검증 오류",
}


# ---------- 공통 ----------
def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def safe_name(s: str, maxlen: int = 70) -> str:
    s = re.sub(r'[\\/:*?"<>|#^\[\]]', " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:maxlen].rstrip(" .")


def ystr(s) -> str:
    return json.dumps(str(s), ensure_ascii=False)


def week_monday(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def md_cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


# ---------- ledger ----------
class Ledger:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.path = cfg.pt_path / cfg.ledger_dir / "ledger.json"
        self.data = {"runs": {}, "claims": {}, "refs": {}}
        if self.path.is_file():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
            for k in ("runs", "claims", "refs"):
                self.data.setdefault(k, {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    @property
    def runs(self) -> dict:
        return self.data["runs"]

    @property
    def claims(self) -> dict:
        return self.data["claims"]

    @property
    def refs(self) -> dict:
        """citekey -> {"check": 서지 검증 결과, "external": [외부 검증 결과]}"""
        return self.data["refs"]

    def new_run_id(self, day: dt.date) -> str:
        prefix = f"R-{day:%Y%m%d}-"
        n = 1 + max([int(k.rsplit("-", 1)[1]) for k in self.runs if k.startswith(prefix)] or [0])
        return f"{prefix}{n:02d}"

    def new_claim_id(self) -> str:
        n = 1 + max([int(k.split("-")[1]) for k in self.claims] or [0])
        return f"C-{n:03d}"

    def runs_in_week(self, monday: dt.date) -> list[dict]:
        end = monday + dt.timedelta(days=7)
        out = [r for r in self.runs.values() if monday <= dt.date.fromisoformat(r["date"]) < end]
        return sorted(out, key=lambda r: r["id"])


# ---------- 검증 등급 ----------
EXT_ICON = {"pass": "✅", "warn": "⚠️", "fail": "❌"}
REF_KO = {"ok": "확인됨", "warn": "확인 필요", "fail": "문제 있음", "unknown": "등록 안 됨"}
REFL_KO = {"reflected": "반영됨", "changed": "문장 바뀜", "absent": "반영 안 됨"}
REFL_ICON = {"reflected": "✅", "changed": "⚠️", "absent": "❌"}


def reflection_label(claim: dict) -> str:
    r = claim.get("reflection")
    return f"{REFL_ICON[r['status']]} {REFL_KO[r['status']]}" if r else "미확인"


def claim_grade(led: "Ledger", claim: dict) -> tuple[str, str]:
    """여러 검증 층을 합친 등급. (기호, 이름)

    충돌: 한 층은 통과했는데 다른 층이 실패 → 사람이 봐야 한다.
    이중 검증: PaperTrail 대조 + 독립된 외부 검증기 통과.
    """
    own = claim["verification"]["status"]
    ext = claim.get("external") or []
    ref = (led.refs.get(claim["source"].get("citekey", "")) or {}).get("check") if claim["source"]["kind"] == "literature" else None
    ref_fail = bool(ref and ref.get("status") == "fail")
    if own == "verified" and (any(e["verdict"] == "fail" for e in ext) or ref_fail):
        return "🟠", "충돌"
    if own == "verified" and any(e["verdict"] == "pass" for e in ext):
        return "🟢", "이중 검증"
    if own == "verified":
        return "✅", "검증됨"
    return STATUS_ICON.get(own, ""), STATUS_KO.get(own, own)


def claim_layers(led: "Ledger", claim: dict) -> list[tuple[str, str, str, str]]:
    """[(층, 도구, 결과, 내용)]"""
    ver, src = claim["verification"], claim["source"]
    first = "원문 대조" if src["kind"] == "literature" else "원자료 대조"
    rows = [(first, "PaperTrail", f"{STATUS_ICON.get(ver['status'], '')} {STATUS_KO.get(ver['status'], ver['status'])}", (ver.get("detail") or "").split("\n")[0])]
    if src["kind"] == "literature":
        chk = (led.refs.get(src.get("citekey", "")) or {}).get("check")
        if chk:
            icon = {"ok": "✅", "warn": "⚠️", "fail": "❌", "unknown": "⬜"}.get(chk["status"], "")
            detail = "; ".join(t for _, t in chk.get("issues", [])[:2]) or "서지 일치"
            rows.append(("서지 존재·철회", " · ".join(chk.get("sources") or []) or "Crossref · OpenAlex", f"{icon} {REF_KO.get(chk['status'], chk['status'])}", detail))
        for e in (led.refs.get(src.get("citekey", "")) or {}).get("external", []):
            rows.append(("문헌 외부 검증", e["checker"], f"{EXT_ICON.get(e['verdict'], '')} {e['verdict']}", e.get("detail", "")))
    for e in claim.get("external") or []:
        rows.append(("주장 외부 검증", e["checker"], f"{EXT_ICON.get(e['verdict'], '')} {e['verdict']}", e.get("detail", "")))
    return rows


# ---------- 볼트 ----------
def all_notes(cfg: Config) -> list[Path]:
    return [p for p in cfg.vault_path.rglob("*.md") if ".obsidian" not in p.parts and ".trash" not in p.parts]


def find_note(cfg: Config, ref: str) -> Path | None:
    """볼트 기준 경로 또는 노트 이름(확장자 없이)으로 노트를 찾는다."""
    ref = ref.strip().strip("[]")
    cand = cfg.vault_path / ref
    for p in (cand, cand.with_name(cand.name + ".md")):
        if p.is_file():
            return p
    stem = Path(ref).stem if ref.lower().endswith(".md") else Path(ref).name
    for p in all_notes(cfg):
        if p.stem == stem:
            return p
    return None


def rel(cfg: Config, p: Path) -> str:
    return p.relative_to(cfg.vault_path).as_posix()


def frontmatter_value(text: str, key: str) -> str:
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    m = re.search(rf"^{re.escape(key)}:\s*(.+)$", text[: end if end > 0 else 2000], re.M)
    return m.group(1).strip().strip("\"'") if m else ""


def write_note(path: Path, body: str) -> None:
    """생성 내용을 쓰되, 메모 구분선 아래의 기존 내용은 보존한다."""
    tail = ""
    if path.is_file():
        old = path.read_text(encoding="utf-8")
        if USER_MARK in old:
            tail = old.split(USER_MARK, 1)[1]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.rstrip() + "\n\n" + USER_MARK + (tail if tail else "\n"), encoding="utf-8")


# ---------- 문헌 노트 ----------
def find_lit_note(cfg: Config, item: dict) -> Path | None:
    d = item["data"]
    ck = d.get("citationKey") or Zotero.citekey_of(item)
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", (d.get("DOI") or "").strip()).lower()
    notes = []
    for sub in cfg.lit_dirs:
        base = cfg.vault_path / sub
        if base.is_dir():
            notes.extend(p for p in base.rglob("*.md"))
    for p in notes:
        if ck and p.stem in (ck, "@" + ck):
            return p
    for p in notes:
        head = p.read_text(encoding="utf-8", errors="ignore")[:3000]
        if ck and frontmatter_value(head, "citekey") == ck:
            return p
        if doi and re.sub(r"^https?://(dx\.)?doi\.org/", "", frontmatter_value(head, "doi")).lower() == doi:
            return p
    return None


def ensure_lit_note(cfg: Config, item: dict) -> tuple[Path, bool]:
    """문헌 노트를 찾고, 없으면 Zotero 서지로 만든다. (경로, 새로 만들었는지)"""
    found = find_lit_note(cfg, item)
    if found:
        return found, False
    d = item["data"]
    ck = d.get("citationKey") or Zotero.citekey_of(item) or item["key"]
    path = cfg.vault_path / cfg.lit_stub_dir / f"{safe_name(ck)}.md"
    authors = [" ".join(x for x in [c.get("firstName", ""), c.get("lastName", "")] if x) or c.get("name", "") for c in d.get("creators", [])]
    venue = d.get("publicationTitle") or d.get("proceedingsTitle") or d.get("publisher") or d.get("institution") or ""
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", (d.get("DOI") or "").strip())
    kind, sid = styles.resolve(cfg)
    ref = styles.format_one(cfg, None, item)
    lines = [
        "---",
        "type: pt-lit",
        f"title: {ystr(d.get('title', ''))}",
        "authors:",
        *[f"  - {ystr(a)}" for a in authors],
        f"year: {jpnt.year_of(d)}",
        f"venue: {ystr(venue)}",
        f"doi: {doi}",
        f"url: {('https://doi.org/' + doi) if doi else d.get('url', '')}",
        f"citekey: {ck}",
        f"zotero: {ystr(select_link(item))}",
        "status: 읽는중",
        f"created: {dt.date.today().isoformat()}",
        "tags:",
        "  - 문헌노트",
        "  - papertrail/lit",
        "---",
        "",
        f"# {d.get('title', ck)}",
        "",
        "> [!info] 서지 정보",
        f"> - **저자**: {', '.join(authors)}",
        f"> - **연도 / 게재처**: {jpnt.year_of(d)} · {venue}",
        f"> - **Zotero**: [항목 열기]({select_link(item)})" + (f" · **DOI**: https://doi.org/{doi}" if doi else ""),
        f"> - **저자·연도**: {jpnt.intext_author(d)} ({jpnt.year_of(d)})",
        f"> - **참고문헌 ({styles.label(kind, sid)})**: {ref}",
        "",
        "## 이 문헌을 근거로 쓴 주장",
        "```dataview",
        "TABLE claim_id AS ID, value AS 값, unit AS 단위, status AS 상태, manuscript AS 원고",
        f'FROM "{cfg.pt_dir}/Claims"',
        "WHERE contains(file.outlinks, this.file.link)",
        "SORT claim_id",
        "```",
        "",
        "## 읽으며 적은 것",
        "",
    ]
    write_note(path, "\n".join(lines))
    return path, True


# ---------- 원고 허브 노트 ----------
def ensure_manuscript_note(cfg: Config, name: str) -> Path:
    found = find_note(cfg, name)
    if found:
        return found
    path = cfg.vault_path / cfg.manuscript_dir / f"{safe_name(name, 120)}.md"
    body = "\n".join(
        [
            "---",
            f"working_title: {ystr(name)}",
            "status: 작성중",
            f"created: {dt.date.today().isoformat()}",
            "tags:",
            "  - 논문집필",
            "---",
            "",
            f"# {name}",
            "",
            "## 근거 장부 (PaperTrail)",
            "```dataview",
            "TABLE claim_id AS ID, section AS 절, value AS 값, unit AS 단위, status AS 상태, source AS 출처",
            f'FROM "{cfg.pt_dir}/Claims"',
            "WHERE contains(file.outlinks, this.file.link)",
            "SORT claim_id",
            "```",
            "",
            "## 이 원고를 위해 돌린 실행",
            "```dataview",
            "TABLE date AS 날짜, purpose AS 목적, counted AS 인정",
            f'FROM "{cfg.pt_dir}/Runs"',
            "WHERE contains(file.outlinks, this.file.link)",
            "SORT date DESC",
            "```",
        ]
    )
    write_note(path, body)
    return path


# ---------- 실행 노트 ----------
def artifact_md(cfg: Config, a: dict) -> str:
    kind, ref, label = a["kind"], a["ref"], a.get("label") or a["ref"]
    mark = "" if a.get("ok") in (True, None) else " ⚠️확인 실패"
    if kind == "zotero":
        s = f"[{label}]({a['link']})" if a.get("link") else label
        if a.get("note"):
            s += f" · [[{Path(a['note']).stem}]]"
        return s + mark
    if kind in ("note", "claim") and a.get("note"):
        return f"[[{Path(a['note']).stem}]]" + mark
    if kind == "file":
        return f"`{Path(ref).name}`" + mark
    return md_cell(label) + mark


def artifact_plain(a: dict) -> str:
    if a["kind"] == "zotero":
        return a.get("label") or a["ref"]
    if a["kind"] == "claim":
        return a["ref"]
    if a["kind"] == "note" and a.get("note"):
        return Path(a["note"]).name
    if a["kind"] == "file":
        return Path(a["ref"]).name
    return a.get("label") or a["ref"]


def log_line(cfg: Config, run: dict) -> str:
    d = dt.date.fromisoformat(run["date"])
    parts = []
    for sid in cfg.stage_ids:
        st = run["stages"].get(sid)
        if not st:
            parts.append(f"({cfg.stage_label(sid)} 없음)")
            continue
        names = [artifact_plain(a) for a in st["artifacts"]]
        shown = ", ".join(names[:3]) + (f" 외 {len(names) - 3}개" if len(names) > 3 else "")
        summary = st.get("summary") or cfg.stage_label(sid)
        parts.append(f"{summary}({shown})" if shown and shown not in summary else summary)
    return f"{d.month}/{d.day} · " + " → ".join(parts)


def missing_stages(cfg: Config, run: dict) -> list[str]:
    miss = []
    for sid in cfg.stage_ids:
        st = run["stages"].get(sid)
        if not st or not st["artifacts"]:
            miss.append(f"{cfg.stage_label(sid)}: 기록 없음")
        elif any(a.get("ok") is False for a in st["artifacts"]):
            bad = ", ".join(a["ref"] for a in st["artifacts"] if a.get("ok") is False)
            miss.append(f"{cfg.stage_label(sid)}: 확인되지 않은 산출물({bad})")
    return miss


def run_note_path(cfg: Config, run: dict) -> Path:
    short = "R" + run["id"].rsplit("-", 1)[1]
    return cfg.pt_path / "Runs" / f"{run['date']} {short} {safe_name(run['purpose'], 50)}.md"


def write_run_note(cfg: Config, led: Ledger, run: dict) -> Path:
    path = cfg.vault_path / run["note"] if run.get("note") else run_note_path(cfg, run)
    run["note"] = rel(cfg, path)
    ms = Path(run["manuscript_note"]).stem if run.get("manuscript_note") else ""
    done = [s for s in cfg.stage_ids if run["stages"].get(s)]
    lines = [
        "---",
        "type: pt-run",
        f"run_id: {run['id']}",
        f"date: {run['date']}",
        f"week: {week_monday(dt.date.fromisoformat(run['date'])).isoformat()}",
        f"purpose: {ystr(run['purpose'])}",
        f"manuscript: {ystr('[[' + ms + ']]') if ms else ''}",
        f"target: {ystr(run.get('target', ''))}",
        f"status: {'완료' if run['status'] == 'finished' else '진행중'}",
        f"counted: {'true' if run.get('counted') else 'false'}",
        f"stages_done: [{', '.join(done)}]",
        "tags:",
        "  - papertrail/run",
        "---",
        "",
        f"# {run['id']} · {run['purpose']}",
        "",
        "> [!summary] 일지용 한 줄",
        f"> {log_line(cfg, run)}",
        "",
        f"- **원고**: {'[[' + ms + ']]' if ms else '-'}" + (f" › {run['target']}" if run.get("target") else ""),
        f"- **시작**: {run['started_at']}" + (f" · **끝**: {run['finished_at']}" if run.get("finished_at") else ""),
        f"- **1회 인정**: {'예' if run.get('counted') else '아니오'}",
        "",
        "| 단계 | 한 일 | 산출물 | 기록 시각 |",
        "| --- | --- | --- | --- |",
    ]
    for sid in cfg.stage_ids:
        st = run["stages"].get(sid)
        if st:
            arts = "<br>".join(artifact_md(cfg, a) for a in st["artifacts"]) or "-"
            lines.append(f"| {cfg.stage_label(sid)} | {md_cell(st.get('summary', ''))} | {arts} | {st['at']} |")
        else:
            lines.append(f"| {cfg.stage_label(sid)} | (아직 없음) | - | - |")
    claims = [led.claims[c] for c in run.get("claims", []) if c in led.claims]
    if claims:
        lines += ["", "## 이 실행에서 등록한 주장"]
        for c in claims:
            icon = STATUS_ICON.get(c["verification"]["status"], "")
            lines.append(f"- {icon} [[{Path(c['note']).stem}]]")
    if run.get("result"):
        lines += ["", "## 결과", run["result"]]
    write_note(path, "\n".join(lines))
    return path


# ---------- 주장 노트 ----------
def claim_note_path(cfg: Config, claim: dict) -> Path:
    return cfg.pt_path / "Claims" / f"{claim['id']} {safe_name(claim['statement'], 50)}.md"


def write_claim_note(cfg: Config, led: Ledger, claim: dict) -> Path:
    path = cfg.vault_path / claim["note"] if claim.get("note") else claim_note_path(cfg, claim)
    claim["note"] = rel(cfg, path)
    src, ver = claim["source"], claim["verification"]
    ms = Path(claim["manuscript_note"]).stem if claim.get("manuscript_note") else ""
    lit = Path(src["note"]).stem if src.get("note") else ""
    run = led.runs.get(claim.get("run_id") or "")
    callout = {"verified": "success", "mismatch": "failure", "not_found": "failure"}.get(ver["status"], "warning")
    fm = [
        "---",
        "type: pt-claim",
        f"claim_id: {claim['id']}",
        f"manuscript: {ystr('[[' + ms + ']]') if ms else ''}",
        f"section: {ystr(claim.get('section', ''))}",
        f"value: {ystr(claim.get('value', ''))}",
        f"unit: {ystr(claim.get('unit', ''))}",
        f"source_kind: {src['kind']}",
    ]
    if src["kind"] == "literature":
        fm += [f"source: {ystr('[[' + lit + ']]') if lit else ''}", f"citekey: {src.get('citekey', '')}"]
    else:
        fm += [f"source: {ystr(Path(src['file']).name)}", f"data_file: {ystr(src['file'])}"]
    fm += [
        f"status: {STATUS_KO.get(ver['status'], ver['status'])}",
        f"grade: {claim_grade(led, claim)[1]}",
        f"reflected: {REFL_KO[claim['reflection']['status']] if claim.get('reflection') else '미확인'}",
        f"checks: {len(claim_layers(led, claim))}",
        f"verified_at: {ystr(ver.get('at', ''))}",
        f"created: {claim['created'][:10]}",
        "tags:",
        "  - papertrail/claim",
        f"  - {'근거/문헌' if src['kind'] == 'literature' else '근거/데이터'}",
        "---",
        "",
    ]
    body = [
        f"# {claim['id']} · {claim['statement']}",
        "",
        f"> [!{callout}] {STATUS_ICON.get(ver['status'], '')} {STATUS_KO.get(ver['status'], ver['status'])} ({ver.get('at', '')})",
        *[f"> {ln}" for ln in (ver.get("detail") or "").splitlines()],
        "",
        f"- **원고 문장**: {claim['statement']}",
        f"- **값**: {claim.get('value', '-') or '-'} {claim.get('unit', '')}".rstrip(),
        f"- **원고**: {'[[' + ms + ']]' if ms else '-'}" + (f" › {claim['section']}" if claim.get("section") else ""),
    ]
    if src["kind"] == "literature":
        z = f" · [Zotero]({src['link']})" if src.get("link") else ""
        body.append(f"- **출처(문헌)**: {'[[' + lit + ']]' if lit else src.get('citekey', '')} · {src.get('locator', '') or '위치 미기재'}{z}")
        if src.get("quote"):
            body.append(f"- **원문 인용**: \"{src['quote']}\"")
    else:
        flt = ", ".join(f"{k}={v}" for k, v in (src.get("filter") or {}).items()) or "전체 행"
        body.append(f"- **출처(내 결과 자료)**: `{src['file']}`")
        body.append(f"- **읽는 방법**: 열 `{src['column']}` · 통계 `{src.get('stat', 'value')}` · 조건 {flt}" + (f" · 배율 ×{src['scale']}" if src.get("scale", 1) != 1 else ""))
    if claim.get("concepts"):
        body.append("- **관련 개념**: " + " · ".join(f"[[{c}]]" for c in claim["concepts"]))
    if run and run.get("note"):
        body.append(f"- **등록한 실행**: [[{Path(run['note']).stem}]]")
    if r := claim.get("reflection"):
        where = f" · {r['section']}" if r.get("section") else ""
        body.append(f"- **투고본 반영**: {reflection_label(claim)} · `{r.get('file', '')}` ({r.get('at', '')}){where}")
        if r.get("sentence"):
            body.append(f"  - 원고에서 찾은 문장: \"{r['sentence']}\"")
        if r.get("notes"):
            body.append(f"  - {'; '.join(r['notes'])}")
    icon, grade = claim_grade(led, claim)
    body += ["", f"## 검증 층 · 종합 {icon} {grade}", "| 층 | 도구 | 결과 | 내용 |", "| --- | --- | --- | --- |"]
    body += [f"| {a} | {md_cell(b)} | {c} | {md_cell(d)[:160]} |" for a, b, c, d in claim_layers(led, claim)]
    if grade == "충돌":
        body += ["", "> [!warning] 검증 층끼리 결과가 다릅니다", "> 문장이 원문에 있다는 것과 그 문장이 주장을 뒷받침한다는 것은 다릅니다. 원문을 직접 읽고 판단하세요."]
    write_note(path, "\n".join(fm + body))
    return path


# ---------- 주간 노트·대시보드 ----------
def week_summary(cfg: Config, led: Ledger, monday: dt.date) -> dict:
    runs = led.runs_in_week(monday)
    counted = [r for r in runs if r.get("counted")]
    return {
        "monday": monday,
        "runs": runs,
        "counted": len(counted),
        "recognized": min(len(counted), int(cfg.weekly_cap)),
        "cap": int(cfg.weekly_cap),
        "label": cfg.course_weeks.get(monday.isoformat(), ""),
    }


def write_weekly_note(cfg: Config, led: Ledger, monday: dt.date) -> Path:
    s = week_summary(cfg, led, monday)
    sunday = monday + dt.timedelta(days=6)
    path = cfg.pt_path / "Weekly" / f"{monday.isoformat()} 주간 사용일지.md"
    lines = [
        "---",
        "type: pt-weekly",
        f"week: {monday.isoformat()}",
        f"course_week: {ystr(s['label'])}",
        f"runs_counted: {s['counted']}",
        f"runs_recognized: {s['recognized']}",
        "tags:",
        "  - papertrail/weekly",
        "---",
        "",
        f"# 주간 사용 일지 · {monday:%Y-%m-%d} ~ {sunday:%m-%d}" + (f" ({s['label']})" if s["label"] else ""),
        "",
        f"- 끝까지 수행한 실행: **{s['counted']}회** (주당 인정 상한 {s['cap']}회 → 인정 {s['recognized']}회)",
        f"- 미완료 실행: {len(s['runs']) - s['counted']}건",
        "",
        "| 날짜 | 단계별 기록 | 실행 노트 | 인정 |",
        "| --- | --- | --- | --- |",
    ]
    for r in s["runs"]:
        d = dt.date.fromisoformat(r["date"])
        line = log_line(cfg, r).split(" · ", 1)[1]
        note = f"[[{Path(r['note']).stem}]]" if r.get("note") else r["id"]
        lines.append(f"| {d.month}/{d.day} | {md_cell(line)} | {note} | {'○' if r.get('counted') else '×'} |")
    write_note(path, "\n".join(lines))
    return path


def write_dashboard(cfg: Config) -> Path:
    path = cfg.pt_path / "PaperTrail 대시보드.md"
    d = cfg.pt_dir
    body = f"""---
type: pt-dashboard
tags:
  - papertrail
---

# PaperTrail 대시보드

원고의 수치·인용이 어디서 왔는지(근거 장부)와, 워크플로우를 언제 어떤 목적으로 돌렸는지(실행 기록)를 한곳에서 본다.

## 검증에 실패했거나, 검증 층끼리 결과가 다르거나, 아직 확인하지 못한 주장
```dataview
TABLE claim_id AS ID, value AS 값, unit AS 단위, status AS 상태, grade AS 종합, source AS 출처, manuscript AS 원고
FROM "{d}/Claims"
WHERE status != "검증됨" OR grade = "충돌"
SORT claim_id
```

## 투고본 반영 현황 (pt_manuscript_audit을 돌린 뒤 채워진다)
```dataview
TABLE length(rows) AS 건수
FROM "{d}/Claims"
GROUP BY reflected AS 반영
```

```dataview
TABLE claim_id AS ID, reflected AS 반영, section AS 절, value AS 값, source AS 출처
FROM "{d}/Claims"
WHERE reflected = "문장 바뀜" OR reflected = "반영 안 됨"
SORT claim_id
```

## 전체 근거 장부
```dataview
TABLE claim_id AS ID, section AS 절, value AS 값, unit AS 단위, grade AS 종합, checks AS 검증층, source AS 출처
FROM "{d}/Claims"
SORT claim_id
```

## 최근 실행
```dataview
TABLE date AS 날짜, purpose AS 목적, stages_done AS 단계, counted AS 인정
FROM "{d}/Runs"
SORT date DESC, run_id DESC
LIMIT 30
```

## 주간 사용 횟수
```dataview
TABLE course_week AS 주차, runs_counted AS 수행, runs_recognized AS 인정
FROM "{d}/Weekly"
SORT week DESC
```
"""
    write_note(path, body)
    return path
