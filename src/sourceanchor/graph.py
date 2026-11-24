"""노트 사이의 연결: 논문 노트(Papers/), 원고 노트(Manuscripts/), 개념 노트(Concepts/)의 근거 구역.

모두 ledger.json에서 다시 만든다. 그래서 언제 다시 만들어도 같은 결과가 나오고, 메모 구분선 아래나
관리 구역 밖에 사용자가 쓴 내용은 그대로 둔다. 근거 노트는 이 노트들로 링크되어 그래프뷰에서
'문장 ― 논문 ― 원고 ― 개념'이 이어진다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .config import Config
from .sources import zotero_link
from .store import (
    NEEDS_QUOTE, USER_MARK, VERDICTS, Ledger, check_count, cite_short, cited_keys, manuscript_stem, md, paper_key, safe_name,
    topic_tag, write_job_note, write_note, ystr,
)

ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
         "Ⅰ": 1, "Ⅱ": 2, "Ⅲ": 3, "Ⅳ": 4, "Ⅴ": 5, "Ⅵ": 6, "Ⅶ": 7, "Ⅷ": 8, "Ⅸ": 9, "Ⅹ": 10}
ORDINAL = {"첫째": 1, "둘째": 2, "셋째": 3, "넷째": 4, "다섯째": 5, "여섯째": 6, "일곱째": 7, "여덟째": 8, "아홉째": 9, "열째": 10}
EVIDENCE_BEGIN, EVIDENCE_END = "%% sa:begin evidence %%", "%% sa:end evidence %%"

# 그래프뷰 색: 노트 종류마다 하나
GRAPH_GROUPS = [
    ("path:Evidence", 0x4C8BF5),
    ("path:Papers", 0xF39C12),
    ("path:Manuscripts", 0xE74C3C),
    ("path:Concepts", 0x2ECC71),
    ("path:Study", 0x9B59B6),
    ("path:Weekly", 0x95A5A6),
]


def _num(s: str) -> int | None:
    s = s.strip()
    if s.isdigit():
        return int(s)
    return ROMAN.get(s.upper()) or ORDINAL.get(s)


def target_key(target: str) -> tuple:
    """'I장 둘째 문단 셋째 문장' → (1, 2, 3). 못 읽으면 맨 뒤로."""
    m = re.search(r"([IVXⅠ-Ⅹ]+|\d+)\s*장", target or "")
    ch = _num(m.group(1)) if m else None
    m = re.search(r"(\S+)\s*문단", target or "")
    pa = _num(m.group(1)) if m else None
    m = re.search(r"(\S+)\s*문장", target or "")
    se = _num(m.group(1)) if m else None
    return (ch or 99, pa or 99, se or 99, target or "")


def section_of(target: str) -> str:
    """'I장 둘째 문단 셋째 문장' → 'I장 둘째 문단'."""
    m = re.match(r"(.*?문단)", target or "")
    return m.group(1).strip() if m else (target or "위치 미지정")


def _lastname(name: str) -> str:
    name = (name or "").strip()
    if not name:
        return "Anon"
    if any("가" <= ch <= "힣" for ch in name):
        return re.sub(r"\s+", "", name)
    if "," in name:
        return name.split(",")[0].strip().split()[-1]
    return name.split()[-1]


def _fallback_stem(p: dict) -> str:
    words = [w for w in re.findall(r"[A-Za-z가-힣]+", p.get("title") or "") if len(w) > 3 or any("가" <= ch <= "힣" for ch in w)]
    first = (words[0][:1].upper() + words[0][1:]) if words else "Untitled"
    a = p.get("authors") or [""]
    return "@" + safe_name(f"{_lastname(a[0])}{p.get('year') or ''}{first}", 60).replace(" ", "")


def build_index(led: Ledger) -> dict[str, dict]:
    """paper_key → {paper, citekey, zotero_key, uses:[…]}. 근거로 판정됐거나(인용문 있음) 수집된 논문만 노드가 된다."""
    idx: dict[str, dict] = {}
    for job in led.jobs.values():
        cited = set(cited_keys(job))
        for pid, p in job.get("candidates", {}).items():
            j = (job.get("judgments") or {}).get(pid)
            k = paper_key(p)
            if not k or k == "t:":
                continue
            useful = (j and j["verdict"] in NEEDS_QUOTE) or k in cited
            e = idx.setdefault(k, {"paper": dict(p), "citekey": "", "zotero_key": "", "uses": [], "useful": False})
            for f in ("doi", "venue", "year", "abstract"):
                if not e["paper"].get(f) and p.get(f):
                    e["paper"][f] = p[f]
            if p.get("citekey"):
                e["citekey"] = e["citekey"] or p["citekey"]
            if p.get("zotero_key"):
                e["zotero_key"] = e["zotero_key"] or p["zotero_key"]
            e["useful"] = e["useful"] or bool(useful)
            if useful or j:
                e["uses"].append({"job": job, "pid": pid, "judgment": j, "cited": k in cited})
    idx = {k: e for k, e in idx.items() if e["useful"]}
    taken: set[str] = set()
    for k, e in sorted(idx.items(), key=lambda kv: (not kv[1]["citekey"], kv[0])):
        base = "@" + e["citekey"] if e["citekey"] else _fallback_stem(e["paper"])
        stem, n = base, 1
        while stem.lower() in taken:
            n += 1
            stem = f"{base}{chr(ord('a') + n - 2)}"
        taken.add(stem.lower())
        e["stem"] = stem
    return idx


def _pos(job: dict) -> str:
    """원고 안 위치. position(정렬용으로 나중에 바로잡은 위치)이 있으면 그것, 없으면 target."""
    return job.get("position") or job.get("target", "")


def _job_concepts(job: dict) -> list[str]:
    return list(job.get("concepts", [])) if job["mode"] == "find" else []


def _note_stem(job: dict) -> str:
    return Path(job["note"]).stem if job.get("note") else job["id"]


def write_paper_note(cfg: Config, e: dict) -> Path:
    p = e["paper"]
    path = cfg.sa_path / "Papers" / f"{e['stem']}.md"
    concepts = sorted({c for u in e["uses"] for c in _job_concepts(u["job"]) if u["judgment"] and u["judgment"]["verdict"] in NEEDS_QUOTE or u["cited"]})
    cited_in = [u for u in e["uses"] if u["cited"]]
    fm = ["---", "type: sa-paper"]
    if e["citekey"]:
        fm.append(f"citekey: {e['citekey']}")
    fm += [f"title: {ystr(p.get('title') or '')}", f"year: {p.get('year') or ''}"]
    if p.get("authors"):
        fm += ["authors:"] + [f"  - {ystr(a)}" for a in p["authors"][:12]]
    if p.get("venue"):
        fm.append(f"venue: {ystr(p['venue'])}")
    if p.get("doi"):
        fm.append(f"doi: {ystr(p['doi'])}")
    if e["zotero_key"]:
        fm.append(f"zotero: {ystr(zotero_link(e['zotero_key']))}")
    fm.append(f"in_zotero: {'true' if e['zotero_key'] else 'false'}")
    if cited_in:
        fm += ["cited_in:"] + [f"  - {ystr('[[' + _note_stem(u['job']) + ']]')}" for u in cited_in]
    if concepts:
        fm += ["concepts:"] + [f"  - {ystr('[[' + safe_name(c, 60) + ']]')}" for c in concepts]
    fm += ["tags:", "  - sourceanchor/paper"] + [f"  - {topic_tag(c)}" for c in concepts] + ["---", ""]
    links = []
    if p.get("doi"):
        links.append(f"[DOI](https://doi.org/{p['doi']})")
    if e["zotero_key"]:
        links.append(f"[Zotero에서 열기]({zotero_link(e['zotero_key'])})")
    lines = fm + [f"# {p.get('title') or e['stem']}", "", f"- {cite_short(p)}" + (f" · *{md(p['venue'])}*" if p.get("venue") else ""),
                  "- " + (" · ".join(links) if links else "원문 링크 없음") + ("" if e["zotero_key"] else " · Zotero에 없음"), ""]
    if concepts:
        lines += ["- **개념**: " + " · ".join(f"[[{safe_name(c, 60)}]]" for c in concepts), ""]
    lines += ["## 이 논문이 근거로 쓰인 문장", ""]
    order = ["supports", "partial", "contradicts", "related", "cannot_assess"]
    uses = sorted(e["uses"], key=lambda u: (order.index(u["judgment"]["verdict"]) if u["judgment"] else 9, u["job"]["id"]))
    for u in uses:
        job, j = u["job"], u["judgment"]
        icon, ko = VERDICTS[j["verdict"]] if j else ("📎", "판정 없음")
        tag = " · 인용함" if u["cited"] else ""
        if j and j.get("quote"):
            tag += " · ✅ 원문 확인" if j.get("checked") else " · ⬜ 원문 미확인"
        if job.get("withdrawn"):
            tag += " · 원고 반영 취소"
        lines.append(f"### {icon} {ko}{tag} · [[{_note_stem(job)}]]")
        where = []
        if job.get("manuscript"):
            where.append(f"[[{manuscript_stem(job['manuscript'])}]]" + (f" › {job['target']}" if job.get("target") else ""))
        lines.append(f"> {job.get('result') or job['sentence']}")
        if where:
            lines.append(f"- 원고: {where[0]}")
        if j and j.get("quote"):
            lines += ["", "> [!quote] 원문" + (f" ({j['where']})" if j.get("where") else ""), f"> {j['quote']}"]
        lines.append("")
    write_note(path, "\n".join(lines))
    return path


def write_manuscript_note(cfg: Config, name: str, jobs: list[dict], idx: dict) -> Path:
    path = cfg.sa_path / "Manuscripts" / f"{manuscript_stem(name)}.md"
    by_key = {k: e for k, e in idx.items()}
    jobs = sorted(jobs, key=lambda j: (target_key(_pos(j)), j["id"]))
    papers: dict[str, dict] = {}
    for j in jobs:
        if not j.get("withdrawn"):
            for k in cited_keys(j):
                if k in by_key:
                    papers[by_key[k]["stem"]] = by_key[k]
    concepts = sorted({c for j in jobs for c in _job_concepts(j)})
    fm = ["---", "type: sa-manuscript", f"manuscript: {ystr(name)}", f"sentences: {len(jobs)}", f"cited_papers: {len(papers)}"]
    if concepts:
        fm += ["concepts:"] + [f"  - {ystr('[[' + safe_name(c, 60) + ']]')}" for c in concepts]
    fm += ["tags:", "  - sourceanchor/manuscript"] + [f"  - {topic_tag(c)}" for c in concepts] + ["---", ""]
    lines = fm + [f"# {name}", "", "근거를 찾은 원고 문장을 원고 순서대로 모았습니다. 문장마다 근거 노트와 인용한 문헌으로 이어집니다.", ""]
    section = None
    for j in jobs:
        pos = _pos(j)
        sec = section_of(pos)
        if sec != section:
            if lines[-1] != "":
                lines.append("")
            section = sec
            lines += [f"## {sec}", ""]
        cited = [by_key[k]["stem"] for k in cited_keys(j) if k in by_key]
        rest = (pos[len(sec):].strip() or pos) if pos else ""
        status = "원고 반영 취소" if j.get("withdrawn") else ("인정" if j.get("counted") else ("진행 중" if j["status"] == "open" else "닫음"))
        text = j.get("result") or j["sentence"]
        if j.get("withdrawn"):
            text = f"~~{text}~~"
        keys = set(cited_keys(j))
        ck, tot = check_count(j, [pid for pid, c in j["candidates"].items() if paper_key(c) in keys])
        mark = (" · ✅ 원문 확인 " if ck == tot else " · ⬜ 원문 확인 ") + f"{ck}/{tot}" if tot else ""
        lines.append(f"- **{rest or '문장'}** · [[{_note_stem(j)}]] · {status}{mark}")
        lines.append(f"    - {text}")
        if cited:
            lines.append("    - 인용: " + " · ".join(f"[[{s}]]" for s in cited))
    if papers:
        lines += ["", "## 인용한 문헌", ""]
        for s, e in sorted(papers.items(), key=lambda kv: kv[0].lower()):
            lines.append(f"- [[{s}]] · {cite_short(e['paper'])} · {md(e['paper'].get('title', ''))}")
    write_note(path, "\n".join(lines))
    return path


def write_concept_evidence(cfg: Config, concept: str, jobs: list[dict], idx: dict) -> Path:
    """개념 노트의 '근거 문장' 구역을 만들거나 바꾼다. 구역 밖(정의, 공부 모드의 읽기 목록)은 건드리지 않는다."""
    path = cfg.sa_path / "Concepts" / f"{safe_name(concept, 60)}.md"
    block = [EVIDENCE_BEGIN, "## 이 개념의 근거 문장", ""]
    for j in sorted(jobs, key=lambda j: j["id"]):
        cited = [idx[k]["stem"] for k in cited_keys(j) if k in idx]
        mark = " (원고 반영 취소)" if j.get("withdrawn") else ""
        block.append(f"- [[{_note_stem(j)}]]{mark}" + (" · 인용: " + " · ".join(f"[[{s}]]" for s in cited) if cited else ""))
        if j.get("manuscript"):
            block.append(f"    - [[{manuscript_stem(j['manuscript'])}]]" + (f" › {_pos(j)}" if _pos(j) else ""))
    block.append(EVIDENCE_END)
    text = "\n".join(block)
    if path.is_file():
        old = path.read_text(encoding="utf-8")
        if EVIDENCE_BEGIN in old and EVIDENCE_END in old:
            new = old.split(EVIDENCE_BEGIN, 1)[0] + text + old.split(EVIDENCE_END, 1)[1]
        else:
            new = old.rstrip() + "\n\n" + text + "\n"
    else:
        new = "\n".join(["---", "type: sa-concept", f"concept: {ystr(concept)}", "tags:", "  - sourceanchor/concept", f"  - {topic_tag(concept)}", "---", "",
                         f"# {concept}", "", "%% 정의와 이해한 내용을 직접 적으세요. sa:begin ~ sa:end 구역은 SourceAnchor가 관리합니다. %%", "", text, ""])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    return path


def setup_graph_colors(cfg: Config) -> bool:
    """볼트의 그래프뷰 색 그룹을 노트 종류별로 정한다. 사용자가 이미 색 그룹을 정했으면 건드리지 않는다."""
    gpath = cfg.vault_path / ".obsidian" / "graph.json"
    data = {}
    if gpath.is_file():
        try:
            data = json.loads(gpath.read_text(encoding="utf-8"))
        except ValueError:
            return False
    if data.get("colorGroups"):
        return False
    prefix = cfg.sa_dir.strip("/") + "/" if cfg.sa_dir.strip("/") else ""

    def query(folder: str) -> str:
        p = prefix + folder
        return f'path:"{p}"' if " " in p else f"path:{p}"

    data["colorGroups"] = [{"query": query(q.split(":", 1)[1]), "color": {"a": 1, "rgb": rgb}} for q, rgb in GRAPH_GROUPS]
    gpath.parent.mkdir(parents=True, exist_ok=True)
    gpath.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def refresh(cfg: Config, led: Ledger) -> dict:
    """기록 전체에서 논문·원고·개념 노트를 다시 만들고, 이미 있는 작업 노트에 링크를 단다."""
    idx = build_index(led)
    stems = {k: e["stem"] for k, e in idx.items()}
    for job in led.jobs.values():
        if job.get("note"):
            write_job_note(cfg, job, stems)
    papers = [write_paper_note(cfg, e) for e in idx.values()]
    removed = _remove_stale_papers(cfg, {p.name for p in papers})
    by_ms: dict[str, list[dict]] = {}
    by_concept: dict[str, list[dict]] = {}
    for job in led.jobs.values():
        if job["mode"] != "find" or not job.get("note"):
            continue
        if job.get("manuscript"):
            by_ms.setdefault(job["manuscript"], []).append(job)
        for c in _job_concepts(job):
            by_concept.setdefault(c, []).append(job)
    mss = [write_manuscript_note(cfg, name, jobs, idx) for name, jobs in by_ms.items()]
    cons = [write_concept_evidence(cfg, c, jobs, idx) for c, jobs in by_concept.items()]
    colors = setup_graph_colors(cfg)
    return {"papers": papers, "manuscripts": mss, "concepts": cons, "graph_colors": colors, "removed": removed}


def _remove_stale_papers(cfg: Config, keep: set[str]) -> list[str]:
    """인용 키가 바뀌는 등으로 더 이상 기록에 없는 논문 노트를 지운다. 사용자가 메모를 쓴 노트는 남긴다."""
    folder = cfg.sa_path / "Papers"
    removed = []
    if not folder.is_dir():
        return removed
    for f in folder.glob("*.md"):
        if f.name in keep:
            continue
        text = f.read_text(encoding="utf-8")
        if not text.startswith("---\ntype: sa-paper"):
            continue
        memo = text.split(USER_MARK, 1)[1].strip() if USER_MARK in text else "x"
        if not memo:
            f.unlink()
            removed.append(f.stem)
    return removed


def summary_line(cfg: Config, r: dict) -> str:
    return (f"연결 노트: 논문 {len(r['papers'])}개 · 원고 {len(r['manuscripts'])}개 · 개념 {len(r['concepts'])}개"
            + (" · 그래프뷰 색 그룹 설정" if r["graph_colors"] else "")
            + (f" · 지난 논문 노트 {len(r['removed'])}개 정리" if r.get("removed") else ""))
