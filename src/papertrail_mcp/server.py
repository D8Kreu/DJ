"""PaperTrail MCP 서버 (stdio).

기존 MCP(Semantic Scholar · OpenAlex · Zotero · Obsidian)가 하지 않는 세 가지를 맡는다.
  1) 원고 수치·인용의 근거 추적과 재검증   2) 워크플로우 실행 기록   3) 투고 학술지 규정 점검(JANT · JPNT)
"""

from __future__ import annotations

import datetime as dt
import difflib
import functools
import json
import logging
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from . import jant, jpnt, manuscript as ms, profiles, refcheck, reflect, store, styles, verify
from .config import Config, ConfigError, load_config, require_vault
from .store import STATUS_ICON, STATUS_KO, Ledger
from .zotero import Zotero, ZoteroError, select_link

INSTRUCTIONS = """PaperTrail은 논문 원고의 수치·인용이 어디서 왔는지 기록하고 원문·원자료와 대조하며, 연구 워크플로우 실행을 기록한다.

워크플로우 1회 = 한 가지 목적으로 ①검색 → ②Zotero 수집 → ③Obsidian 정리 → ④산출·검증을 끝까지 수행.
순서: pt_run_start → (검색 MCP로 검색) pt_run_stage(search) → (Zotero MCP로 저장) pt_run_stage(collect)
→ pt_lit_note / pt_claim_add 후 pt_run_stage(note) → 원고 반영·pt_claim_verify 후 pt_run_stage(output) → pt_run_finish.

검증은 여러 층으로 한다: ①서지(pt_ref_verify: 문헌이 실재하고 철회되지 않았는가) ②원문·원자료 대조(pt_claim_add / pt_claim_verify)
③외부 검증기(연결돼 있으면 Starbuck·citecheck·Scite 등을 돌리고 pt_external_check로 결과 기록). 층끼리 결과가 다르면 '충돌'로 표시된다.
학술지 규정은 프로필로 다룬다(pt_journal_profile). 참고문헌은 어떤 CSL 스타일로도 만들 수 있다(pt_references).

원칙: 수치는 지어내지 않는다. 내 결과 값은 pt_data_lookup으로 파일에서 읽고, 문헌 값은 원문 인용문과 함께 등록해 PDF와 대조한다.
검증에 실패하면 실패했다고 그대로 보고한다. 실제로 하지 않은 단계는 기록하지 않는다."""

logging.getLogger("httpx").setLevel(logging.WARNING)

mcp = MCPServer("papertrail_mcp", instructions=INSTRUCTIONS, version="0.2.0")

RO = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
RW = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
RW_IDEM = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)

ARTIFACT_KINDS = ("zotero", "note", "file", "claim", "query")


def ctx() -> tuple[Config, Ledger, Zotero]:
    cfg = load_config()
    require_vault(cfg)
    return cfg, Ledger(cfg), Zotero(cfg.zotero_base)


def guarded(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except (ConfigError, ZoteroError, verify.VerifyError, ms.ManuscriptError, refcheck.RefCheckError, FileNotFoundError, ValueError, KeyError) as e:
            return f"오류: {e}"

    return wrapper


def cite_label(item: dict) -> str:
    d = item["data"]
    return f"{jpnt.intext_author(d)} {jpnt.year_of(d)}"


def parse_day(s: str) -> dt.date:
    return dt.date.fromisoformat(s) if s else dt.date.today()


# ======================================================================
# 설정·초기화
# ======================================================================
@mcp.tool(name="pt_status", annotations=RO)
@guarded
def pt_status() -> str:
    """PaperTrail 설정과 연결 상태를 점검한다. 볼트 경로, Zotero 로컬 API, Better BibTeX, 기록 건수, 이번 주 인정 횟수를 보여 준다.

    무언가 동작하지 않을 때 가장 먼저 부른다. 읽기 전용이다.
    """
    cfg = load_config()
    lines = ["## PaperTrail 상태", f"- 설정 출처: `{cfg.source}`"]
    vault_ok = bool(cfg.raw.get("vault")) and cfg.vault_path.is_dir()
    lines.append(f"- Obsidian 볼트: `{cfg.raw.get('vault') or '(미설정)'}` {'✅' if vault_ok else '❌ 폴더 없음 → papertrail.config.json의 vault 확인'}")
    z = Zotero(cfg.zotero_base).ping()
    if z["local_api"]:
        lines.append(f"- Zotero 로컬 API: ✅ (Zotero {z['version']}, 최상위 항목 {z['items']}개)")
        lines.append(f"- Better BibTeX: {'✅' if z['bbt'] else '⚠️ 없음 (PDF 경로는 로컬 API로 찾음)'}")
    else:
        lines.append(f"- Zotero 로컬 API: ❌ {z.get('error', '')}")
    try:
        prof = profiles.get_profile(cfg)
        kind, sid = styles.resolve(cfg)
        lines.append(f"- 투고 학술지 프로필: `{prof['name']}` ({prof['label']}) · 참고문헌 형식: {styles.label(kind, sid)}")
    except ValueError as e:
        lines.append(f"- 투고 학술지 프로필: ❌ {e}")
    for k, v in (cfg.data_roots or {}).items():
        lines.append(f"- 결과 폴더 별칭 `{k}:` → `{v}` {'✅' if Path(v).is_dir() else '❌ 폴더 없음'}")
    lines.append("- 워크플로우 단계: " + " → ".join(f"{s['label']}(`{s['id']}`)" for s in cfg.stages))
    if vault_ok:
        led = Ledger(cfg)
        init = (cfg.pt_path / "PaperTrail 대시보드.md").is_file()
        lines.append(f"- PaperTrail 폴더: `{cfg.pt_dir}` {'✅' if init else '⚠️ 아직 없음 → pt_init_vault 실행'}")
        w = store.week_summary(cfg, led, store.week_monday(dt.date.today()))
        st = {}
        for c in led.claims.values():
            st[c["verification"]["status"]] = st.get(c["verification"]["status"], 0) + 1
        lines.append(f"- 기록: 실행 {len(led.runs)}건, 주장 {len(led.claims)}건 (" + ", ".join(f"{STATUS_KO.get(k, k)} {v}" for k, v in st.items()) + ")")
        lines.append(f"- 이번 주({w['monday']:%m/%d}~): 끝까지 수행 {w['counted']}회, 인정 {w['recognized']}/{w['cap']}회")
        open_runs = [r["id"] for r in led.runs.values() if r["status"] == "open"]
        if open_runs:
            lines.append(f"- 끝내지 않은 실행: {', '.join(open_runs)}")
    return "\n".join(lines)


@mcp.tool(name="pt_init_vault", annotations=RW_IDEM)
@guarded
def pt_init_vault() -> str:
    """Obsidian 볼트에 PaperTrail 폴더(Runs, Claims, Weekly, Audits)와 Dataview 대시보드 노트를 만든다.

    처음 한 번 실행한다. 다시 실행해도 기존 기록과 메모는 그대로 둔다.
    """
    cfg, led, _ = ctx()
    for sub in ("Runs", "Claims", "Weekly", "Audits"):
        (cfg.pt_path / sub).mkdir(parents=True, exist_ok=True)
    (cfg.vault_path / cfg.lit_stub_dir).mkdir(parents=True, exist_ok=True)
    dash = store.write_dashboard(cfg)
    led.save()
    return f"PaperTrail 폴더를 준비했습니다: `{cfg.pt_dir}/` (Runs, Claims, Weekly, Audits)\n대시보드: [[{dash.stem}]] (Dataview 플러그인 필요)"


# ======================================================================
# 실행 기록
# ======================================================================
@mcp.tool(name="pt_run_start", annotations=RW)
@guarded
def pt_run_start(
    purpose: Annotated[str, Field(description="이번 실행의 목적 한 줄. 한 실행은 한 가지 목적만. 예: '서론 2문단: 방송궤도력 SISRE 선행연구 근거 확보'", min_length=5, max_length=120)],
    manuscript: Annotated[str, Field(description="이 실행이 기여하는 원고의 Obsidian 노트 이름. 없으면 '7. Paper Work'에 새로 만든다. 예: 'JANT 2026 - 위성별 SISRE Overbounding'")] = "",
    target: Annotated[str, Field(description="원고에서 반영할 위치. 예: '1. INTRODUCTION 둘째 문단', 'Table 2'")] = "",
) -> str:
    """워크플로우 실행 1회를 시작하고 실행 ID를 돌려준다. 이후 단계마다 pt_run_stage로 산출물을 남기고 pt_run_finish로 끝낸다.

    실제로 워크플로우를 수행할 때만 부른다. 같은 날 비슷한 목적의 실행이 이미 있으면 경고한다(한 작업을 여러 줄로 쪼개지 않기 위함).
    """
    cfg, led, _ = ctx()
    day = dt.date.today()
    warn = ""
    for r in led.runs.values():
        if r["date"] == day.isoformat() and difflib.SequenceMatcher(None, r["purpose"], purpose).ratio() > 0.8:
            warn = f"\n\n⚠️ 오늘 비슷한 목적의 실행이 이미 있습니다: {r['id']} '{r['purpose']}'. 같은 작업이면 그 실행에 이어서 기록하세요."
            break
    rid = led.new_run_id(day)
    run = {
        "id": rid, "date": day.isoformat(), "started_at": store.now(), "purpose": purpose.strip(),
        "target": target.strip(), "stages": {}, "claims": [], "status": "open", "counted": False,
    }
    if manuscript.strip():
        run["manuscript_note"] = store.rel(cfg, store.ensure_manuscript_note(cfg, manuscript.strip()))
    led.runs[rid] = run
    note = store.write_run_note(cfg, led, run)
    led.save()
    stages = " → ".join(f"`{s['id']}`({s['label']})" for s in cfg.stages)
    return f"실행 **{rid}** 시작. 노트: [[{note.stem}]]\n남길 단계: {stages}\n각 단계를 마칠 때마다 pt_run_stage(run_id='{rid}', stage=..., summary=..., artifacts=[...])를 부르세요." + warn


def _resolve_artifact(cfg: Config, led: Ledger, zot: Zotero, spec: str) -> dict:
    kind, sep, ref = spec.partition(":")
    kind, ref = kind.strip().lower(), ref.strip()
    if not sep or kind not in ARTIFACT_KINDS or not ref:
        return {"kind": "query", "ref": spec.strip(), "label": spec.strip(), "ok": None}
    a: dict = {"kind": kind, "ref": ref, "label": ref, "ok": None}
    if kind == "zotero":
        try:
            item = zot.find(ref)
        except ZoteroError as e:
            return {**a, "ok": False, "detail": f"Zotero 미연결로 확인 못함: {e}"}
        if not item:
            sug = zot.suggest(ref)
            return {**a, "ok": False, "detail": "Zotero에 없는 citekey" + (f" (비슷한 키: {', '.join(sug)})" if sug else "")}
        a.update(ok=True, label=cite_label(item), link=select_link(item), ref=Zotero.citekey_of(item) or item["key"])
        lit = store.find_lit_note(cfg, item)
        if lit:
            a["note"] = store.rel(cfg, lit)
    elif kind == "note":
        p = store.find_note(cfg, ref)
        if p:
            a.update(ok=True, note=store.rel(cfg, p), label=p.stem)
        else:
            a.update(ok=False, detail="볼트에 없는 노트")
    elif kind == "file":
        p = Path(cfg.resolve_path(ref))
        a.update(ok=p.is_file(), label=p.name, ref=cfg.alias_path(ref))
        if not p.is_file():
            a["detail"] = "파일 없음"
    elif kind == "claim":
        c = led.claims.get(ref.upper())
        if c:
            a.update(ok=True, ref=c["id"], note=c.get("note", ""), label=c["id"])
        else:
            a.update(ok=False, detail="등록되지 않은 주장 ID")
    return a


@mcp.tool(name="pt_run_stage", annotations=RW)
@guarded
def pt_run_stage(
    run_id: Annotated[str, Field(description="pt_run_start가 준 실행 ID. 예: 'R-20261123-01'")],
    stage: Annotated[str, Field(description="단계 id. 기본 설정에서는 'search'(검색), 'collect'(Zotero 수집), 'note'(Obsidian 정리), 'output'(산출·검증)")],
    summary: Annotated[str, Field(description="그 단계에서 한 일을 일지에 들어갈 짧은 구절로. 예: 'Semantic Scholar 검색 12편', 'Zotero 저장 3편(컬렉션 \"E. 방법론\")', '서론 2문단 반영·주장 2건 검증'", min_length=2, max_length=120)],
    artifacts: Annotated[list[str], Field(description="산출물 목록. 형식 '종류:값'. 종류는 zotero(citekey) · note(노트 이름/경로) · file(절대 경로) · claim(주장 ID) · query(검색어와 결과 수). 예: ['query:\"GPS broadcast SISRE overbounding\" 12편', 'zotero:wangIntegrityMonitoringPrecise2021', 'note:SISRE', 'claim:C-003', 'file:D:/paper/JANT_draft_v1.docx']", min_length=1)],
) -> str:
    """실행의 한 단계를 기록한다. zotero·note·file·claim 산출물은 실제로 있는지 확인해 결과를 함께 저장한다.

    같은 단계를 다시 부르면 산출물이 추가되고 summary는 새 값으로 바뀐다. 확인에 실패한 산출물이 있으면 그 단계는 완료로 치지 않는다.
    """
    cfg, led, zot = ctx()
    run = led.runs.get(run_id.strip())
    if not run:
        return f"오류: 실행 '{run_id}'이 없습니다. 열려 있는 실행: {', '.join(r['id'] for r in led.runs.values() if r['status'] == 'open') or '없음'}. pt_run_start로 시작하세요."
    if stage not in cfg.stage_ids:
        return f"오류: 단계 '{stage}'은 없습니다. 쓸 수 있는 단계: {', '.join(cfg.stage_ids)}"
    st = run["stages"].setdefault(stage, {"summary": "", "artifacts": [], "at": store.now()})
    st["summary"], st["at"] = summary.strip(), store.now()
    resolved = [_resolve_artifact(cfg, led, zot, s) for s in artifacts]
    for a in resolved:
        st["artifacts"] = [x for x in st["artifacts"] if (x["kind"], x["ref"]) != (a["kind"], a["ref"])] + [a]
        if a["kind"] == "claim" and a.get("ok") and a["ref"] not in run["claims"]:
            run["claims"].append(a["ref"])
    store.write_run_note(cfg, led, run)
    led.save()
    lines = [f"**{run_id}** · {cfg.stage_label(stage)} 기록됨."]
    for a in resolved:
        mark = {True: "✅ 확인", False: "❌ " + a.get("detail", "확인 실패"), None: "· 기록(확인 대상 아님)"}[a.get("ok")]
        lines.append(f"- {a['kind']}: {a['label']} — {mark}")
    left = [cfg.stage_label(s) for s in cfg.stage_ids if not run["stages"].get(s)]
    lines.append("남은 단계: " + (", ".join(left) if left else "없음 → pt_run_finish로 마무리하세요."))
    return "\n".join(lines)


@mcp.tool(name="pt_run_finish", annotations=RW)
@guarded
def pt_run_finish(
    run_id: Annotated[str, Field(description="끝낼 실행 ID")],
    result: Annotated[str, Field(description="이 실행으로 얻은 결과 한두 문장. 예: '서론 2문단에 선행연구 3편 반영, 인용 수치 2건 원문 대조 완료'")] = "",
    close_incomplete: Annotated[bool, Field(description="단계가 빠졌어도 실행을 닫을지. 닫으면 1회로 인정되지 않는다.")] = False,
) -> str:
    """실행을 마무리한다. 모든 단계에 확인된 산출물이 있으면 1회로 인정하고, 주간 일지에 들어갈 한 줄을 돌려준다.

    빠진 단계나 확인 실패 산출물이 있으면 무엇이 빠졌는지 알려 주고 인정하지 않는다(보완 후 다시 부르면 된다).
    """
    cfg, led, _ = ctx()
    run = led.runs.get(run_id.strip())
    if not run:
        return f"오류: 실행 '{run_id}'이 없습니다."
    miss = store.missing_stages(cfg, run)
    if result:
        run["result"] = result.strip()
    if miss and not close_incomplete:
        store.write_run_note(cfg, led, run)
        led.save()
        return "아직 1회로 인정할 수 없습니다. 빠진 것:\n" + "\n".join(f"- {m}" for m in miss) + "\n해당 단계를 pt_run_stage로 보완한 뒤 다시 pt_run_finish를 부르세요."
    run["status"], run["finished_at"], run["counted"] = "finished", store.now(), not miss
    store.write_run_note(cfg, led, run)
    monday = store.week_monday(dt.date.fromisoformat(run["date"]))
    wnote = store.write_weekly_note(cfg, led, monday)
    led.save()
    w = store.week_summary(cfg, led, monday)
    head = f"**{run_id}** 완료 · 1회 인정." if run["counted"] else f"**{run_id}** 닫음 · 단계가 빠져 인정되지 않습니다."
    over = f"\n⚠️ 이번 주는 이미 상한({w['cap']}회)을 채웠습니다. 추가 실행은 기록되지만 횟수로는 인정되지 않습니다." if w["counted"] > w["cap"] else ""
    return f"{head}\n\n일지용 한 줄:\n> {store.log_line(cfg, run)}\n\n이번 주 인정 {w['recognized']}/{w['cap']}회 · 주간 노트 [[{wnote.stem}]]{over}"


@mcp.tool(name="pt_weekly_log", annotations=RW_IDEM)
@guarded
def pt_weekly_log(
    date: Annotated[str, Field(description="그 주에 속한 아무 날짜(YYYY-MM-DD). 비우면 이번 주.")] = "",
    export_docx: Annotated[bool, Field(description="참이면 설정된 '주간 사용 일지 서식' docx의 표를 채워 저장한다.")] = False,
) -> str:
    """한 주(월~일)의 실행 기록을 일지 표로 보여 주고 주간 노트를 갱신한다. 인정 횟수와 주당 상한, 미완료 실행을 알려 준다.

    export_docx가 참이면 수업 제출용 일지 서식을 채운 docx를 만든다. 화면 캡쳐는 직접 붙여야 한다.
    """
    cfg, led, _ = ctx()
    monday = store.week_monday(parse_day(date))
    w = store.week_summary(cfg, led, monday)
    note = store.write_weekly_note(cfg, led, monday)
    lines = [
        f"## 주간 사용 일지 · {monday:%Y-%m-%d} 주" + (f" ({w['label']})" if w["label"] else ""),
        f"끝까지 수행 {w['counted']}회 · 인정 {w['recognized']}/{w['cap']}회 · 노트 [[{note.stem}]]",
        "",
        "| 날짜 | 단계별 기록 | 인정 |",
        "| --- | --- | --- |",
    ]
    for r in w["runs"]:
        d = dt.date.fromisoformat(r["date"])
        lines.append(f"| {d.month}/{d.day} | {store.md_cell(store.log_line(cfg, r).split(' · ', 1)[1])} | {'○' if r.get('counted') else '× ' + '; '.join(store.missing_stages(cfg, r))} |")
    if not w["runs"]:
        lines.append("| - | 이 주에 기록된 실행이 없습니다. | - |")
    if export_docx:
        from .weekly import export_docx as _export

        out = _export(cfg, led, monday)
        lines += ["", f"docx 저장: `{out}` (인정된 실행만 들어갑니다. 화면 캡쳐 1장을 직접 붙이세요.)"]
    return "\n".join(lines)


# ======================================================================
# 근거 추적
# ======================================================================
@mcp.tool(name="pt_lit_note", annotations=RW_IDEM)
@guarded
def pt_lit_note(
    citekey: Annotated[str, Field(description="Zotero citekey(Better BibTeX) 또는 8자리 항목 키. 예: 'wangIntegrityMonitoringPrecise2021'")],
) -> str:
    """Zotero 항목에 대응하는 Obsidian 문헌 노트를 찾고, 없으면 서지 정보로 새로 만든다.

    기존 노트는 속성의 citekey 또는 doi, 파일 이름으로 찾는다. 새 노트에는 Zotero 링크, DOI, 투고 학술지 형식의 참고문헌 한 줄이 들어간다.
    본문 요약은 쓰지 않는다(읽고 직접 적거나 Obsidian MCP로 채운다).
    """
    cfg, _, zot = ctx()
    item = zot.find(citekey)
    if not item:
        sug = zot.suggest(citekey)
        return f"오류: Zotero에 '{citekey}'가 없습니다." + (f" 비슷한 키: {', '.join(sug)}" if sug else " Zotero MCP로 먼저 저장하세요.")
    path, created = store.ensure_lit_note(cfg, item)
    d = item["data"]
    return (
        f"{'새 문헌 노트를 만들었습니다' if created else '기존 문헌 노트를 찾았습니다'}: [[{path.stem}]] (`{store.rel(cfg, path)}`)\n"
        f"- 저자·연도: {jpnt.intext_author(d)} ({jpnt.year_of(d)})\n"
        f"- 참고문헌({styles.label(*styles.resolve(cfg))}): {styles.format_one(cfg, zot, item)}\n"
        f"- PDF 첨부: {len(zot.pdf_paths(item))}개"
    )


@mcp.tool(name="pt_data_lookup", annotations=RO)
@guarded
def pt_data_lookup(
    file: Annotated[str, Field(description="결과 CSV의 절대 경로, 또는 설정의 data_roots 별칭을 쓴 '별칭:상대경로'. 예: 'pod:LEO_altitude_SISRE/results/summary.csv'")],
    column: Annotated[str, Field(description="값을 읽을 열 이름. 예: 'sigma_SISRE_max_m'")],
    stat: Annotated[str, Field(description="value(한 행의 값) · mean · median · min · max · rms · std · count · sum · max_abs · mean_abs · p95 · p95_abs · p99_abs")] = "value",
    filter: Annotated[dict[str, str], Field(description="행을 고르는 조건(열 이름 → 값). 예: {'h_km': '500'} 또는 {'h_km': '500', 'prn': 'G15'}")] = {},
) -> str:
    """내 결과 CSV에서 값을 읽는다. 원고에 수치를 쓰기 전에 기억이 아니라 파일에서 값을 가져오기 위한 도구다. 읽기 전용.

    stat='value'는 조건에 맞는 행이 정확히 1개일 때만 쓴다. 열 이름을 모르면 아무 열이나 넣어 보면 오류 메시지에 열 목록이 나온다.
    """
    r = verify.data_lookup(load_config().resolve_path(file), column, stat, filter or None)
    flt = ", ".join(f"{k}={v}" for k, v in (filter or {}).items()) or "전체 행"
    lines = [f"**{r['text']}**", f"- 파일: `{r['file']}`", f"- 열 `{column}` · 통계 `{stat}` · 조건 {flt} · 사용 {r['rows']}행 / 전체 {r['total_rows']}행"]
    if stat == "value":
        row = r["row"]
        lines.append("- 같은 행: " + ", ".join(f"{k}={v}" for k, v in list(row.items())[:12]))
    return "\n".join(lines)


def _verify_claim(cfg: Config, zot: Zotero, claim: dict) -> None:
    src = claim["source"]
    value = (claim.get("value") or "").strip()
    ver = {"status": "unverified", "detail": "", "at": store.now()}
    try:
        if src["kind"] == "data":
            r = verify.data_lookup(cfg.resolve_path(src["file"]), src["column"], src.get("stat", "value"), src.get("filter") or None)
            ver["actual"] = r["text"]
            if not value:
                ver.update(status="unverified", detail=f"파일의 값은 {r['text']}입니다. 원고에 쓴 값(value)을 주면 대조합니다.")
            elif r["value"] is None:
                same = r["text"].strip() == value
                ver.update(status="verified" if same else "mismatch", detail=f"파일 값 '{r['text']}' {'=' if same else '≠'} 원고 값 '{value}'")
            else:
                ok, actual = verify.number_matches(value, r["value"], float(src.get("scale", 1) or 1))
                nd = verify.decimals(value)
                ver.update(
                    status="verified" if ok else "mismatch",
                    detail=f"파일 값 {actual!r} → 원고 자릿수({nd}자리)로 반올림하면 {actual:.{nd}f}. 원고 값 {value}와 {'일치' if ok else '불일치'}. ({r['rows']}행 사용)",
                )
        else:
            item = zot.find(src["citekey"])
            if not item:
                sug = zot.suggest(src["citekey"])
                ver.update(status="error", detail=f"Zotero에 '{src['citekey']}'가 없습니다." + (f" 비슷한 키: {', '.join(sug)}" if sug else ""))
            else:
                src["link"] = select_link(item)
                src["label"] = cite_label(item)
                src["first"] = (jpnt.surnames(item["data"]) or [""])[0]
                src["year"] = jpnt.year_of(item["data"])
                src["doi"] = refcheck.clean_doi(item["data"].get("DOI") or "")
                lit, _ = store.ensure_lit_note(cfg, item)
                src["note"] = store.rel(cfg, lit)
                pdfs = zot.pdf_paths(item)
                quote = (src.get("quote") or "").strip()
                if not pdfs:
                    ver.update(status="unverified", detail="Zotero 항목에 PDF 첨부가 없어 원문과 대조하지 못했습니다.")
                elif not quote and not value:
                    ver.update(status="unverified", detail="원문 인용문(quote)이나 값(value)을 주면 PDF와 대조합니다.")
                else:
                    r = verify.find_in_pdf(pdfs[0], quote, value)
                    vp = ", ".join(r["value_pages"])
                    if r["text_chars"] < 500:
                        ver.update(status="unverified", detail="PDF에서 텍스트를 읽지 못했습니다(스캔본일 수 있음). 직접 대조하세요.")
                    elif quote and (r["quote_pages"] or r.get("quote_spans_pages")):
                        where = "p." + ", ".join(r["quote_pages"]) if r["quote_pages"] else "쪽 경계에 걸쳐"
                        d = f"인용문을 PDF {where}에서 찾았습니다."
                        if value and verify.squash(value) not in verify.squash(quote):
                            d += f" 값 {value}는 " + (f"p.{vp}에 있습니다." if vp else "본문 텍스트에서 찾지 못했습니다(표·그림 속 값이면 직접 확인).")
                        status = "verified" if (not value or vp or verify.squash(value) in verify.squash(quote)) else "partial"
                        ver.update(status=status, detail=d + f" ({pdfs[0].name})")
                    elif quote:
                        ver.update(status="not_found", detail="인용문을 PDF에서 찾지 못했습니다. 원문 표현 그대로인지 확인하세요." + (f" 값 {value}는 p.{vp}에 있습니다." if vp else "") + f" ({pdfs[0].name})")
                    elif vp:
                        ver.update(status="partial", detail=f"값 {value}가 PDF p.{vp}에 있습니다. 숫자만 확인했고 문맥은 확인하지 않았습니다. 원문 인용문을 추가하면 완전히 검증됩니다.")
                    else:
                        ver.update(status="not_found", detail=f"값 {value}를 PDF 본문 텍스트에서 찾지 못했습니다(표·그림 속 값이거나 표기가 다를 수 있음).")
    except (verify.VerifyError, ZoteroError) as e:
        ver.update(status="error", detail=str(e))
    claim["verification"] = ver


@mcp.tool(name="pt_claim_add", annotations=RW)
@guarded
def pt_claim_add(
    manuscript: Annotated[str, Field(description="원고의 Obsidian 노트 이름. 없으면 새로 만든다.")],
    statement: Annotated[str, Field(description="원고에 쓴(쓸) 문장 또는 주장. 예: '500 km 고도에서 σ_SISRE의 최댓값은 G15의 0.940 m이다.'", min_length=5, max_length=400)],
    source_kind: Annotated[str, Field(description="'literature'(문헌에서 온 값·주장) 또는 'data'(내 결과 파일에서 온 값)")],
    value: Annotated[str, Field(description="원고에 쓴 값을 쓴 그대로. 예: '0.940', '10,080', 'G15'. 수치가 없는 주장은 비운다.")] = "",
    unit: Annotated[str, Field(description="단위. 예: 'm', 'ns', '%'")] = "",
    section: Annotated[str, Field(description="원고에서의 위치. 예: '3. RESULTS', 'Table 2'")] = "",
    concepts: Annotated[list[str], Field(description="관련 개념 노트 이름(볼트의 '1. Concept' 등). 예: ['Overbounding', 'SISRE']")] = [],
    run_id: Annotated[str, Field(description="이 주장을 등록하는 실행 ID(있으면 실행 노트와 연결)")] = "",
    citekey: Annotated[str, Field(description="[literature] Zotero citekey")] = "",
    locator: Annotated[str, Field(description="[literature] 원문 위치. 예: 'p.7, Table 4', 'Sec. 4.1, Fig. 3'")] = "",
    quote: Annotated[str, Field(description="[literature] 근거가 되는 원문 문장을 원문 그대로(영문 그대로). PDF에서 이 문장을 찾아 검증한다.")] = "",
    data_file: Annotated[str, Field(description="[data] 결과 CSV의 절대 경로 또는 '별칭:상대경로'(설정의 data_roots)")] = "",
    column: Annotated[str, Field(description="[data] 열 이름")] = "",
    stat: Annotated[str, Field(description="[data] value · mean · median · min · max · rms · std · count · sum · max_abs · mean_abs · p95 · p95_abs · p99_abs")] = "value",
    filter: Annotated[dict[str, str], Field(description="[data] 행 조건. 예: {'h_km': '500'}")] = {},
    scale: Annotated[float, Field(description="[data] 단위 환산 배율(파일 값 × scale = 원고 값). 예: m→cm는 100")] = 1.0,
) -> str:
    """원고의 주장 하나와 그 근거를 근거 장부에 등록하고, 등록하면서 바로 원문·원자료와 대조한다.

    문헌 근거는 Zotero PDF에서 인용문과 값을 찾고, 데이터 근거는 CSV를 다시 읽어 원고에 쓴 자릿수로 반올림해 비교한다.
    주장 노트는 원고·문헌·개념·실행 노트에 링크된다. 검증 실패도 그대로 기록된다.
    """
    cfg, led, zot = ctx()
    kind = source_kind.strip().lower()
    if kind not in ("literature", "data"):
        return "오류: source_kind는 'literature' 또는 'data'여야 합니다."
    if kind == "literature" and not citekey:
        return "오류: 문헌 근거에는 citekey가 필요합니다."
    if kind == "data" and not (data_file and column):
        return "오류: 데이터 근거에는 data_file과 column이 필요합니다."
    cid = led.new_claim_id()
    src = (
        {"kind": "literature", "citekey": citekey.strip().lstrip("@"), "locator": locator.strip(), "quote": quote.strip()}
        if kind == "literature"
        else {"kind": "data", "file": cfg.alias_path(data_file), "column": column.strip(), "stat": stat, "filter": dict(filter or {}), "scale": scale}
    )
    claim = {
        "id": cid, "created": store.now(), "statement": statement.strip(), "value": value.strip(), "unit": unit.strip(),
        "section": section.strip(), "manuscript": manuscript.strip(), "source": src, "run_id": run_id.strip(),
        "concepts": [c for c in (store.find_note(cfg, c) and store.find_note(cfg, c).stem or c for c in concepts) if c],
        "manuscript_note": store.rel(cfg, store.ensure_manuscript_note(cfg, manuscript.strip())),
    }
    _verify_claim(cfg, zot, claim)
    led.claims[cid] = claim
    note = store.write_claim_note(cfg, led, claim)
    run = led.runs.get(claim["run_id"])
    if run:
        if cid not in run["claims"]:
            run["claims"].append(cid)
        store.write_run_note(cfg, led, run)
    led.save()
    v = claim["verification"]
    nxt = ""
    if kind == "literature" and not (led.refs.get(src["citekey"]) or {}).get("check"):
        nxt = f"\n다음: pt_ref_verify(citekeys=['{src['citekey']}'])로 이 문헌의 서지·철회 여부를 확인하고, 외부 검증기가 있으면 결과를 pt_external_check로 기록하세요."
    return f"주장 **{cid}** 등록 · {STATUS_ICON.get(v['status'], '')} {STATUS_KO.get(v['status'], v['status'])}\n{v['detail']}\n노트: [[{note.stem}]]{nxt}"


@mcp.tool(name="pt_claim_verify", annotations=RW_IDEM)
@guarded
def pt_claim_verify(
    claim_id: Annotated[str, Field(description="주장 ID(예: 'C-003') 또는 'all'")] = "all",
    manuscript: Annotated[str, Field(description="'all'일 때 이 원고의 주장만 다시 검증. 비우면 전부.")] = "",
) -> str:
    """등록된 주장을 원문·원자료와 다시 대조한다. 결과 파일을 다시 계산했거나 원고 수치를 고친 뒤, 그리고 투고 직전에 부른다.

    검증 상태가 바뀐 주장을 표시해 주므로, 계산을 다시 돌린 뒤 원고에 남은 옛 수치를 찾아낼 수 있다.
    """
    cfg, led, zot = ctx()
    if claim_id.strip().lower() == "all":
        targets = [c for c in led.claims.values() if not manuscript or c.get("manuscript") == manuscript.strip()]
    else:
        c = led.claims.get(claim_id.strip().upper())
        if not c:
            return f"오류: 주장 '{claim_id}'이 없습니다. pt_claim_list로 ID를 확인하세요."
        targets = [c]
    if not targets:
        return "검증할 주장이 없습니다."
    lines, counts = ["| ID | 값 | 상태 | 내용 |", "| --- | --- | --- | --- |"], {}
    for c in sorted(targets, key=lambda c: c["id"]):
        before = c["verification"]["status"]
        _verify_claim(cfg, zot, c)
        store.write_claim_note(cfg, led, c)
        v = c["verification"]
        counts[v["status"]] = counts.get(v["status"], 0) + 1
        changed = f" (이전: {STATUS_KO.get(before, before)})" if before != v["status"] else ""
        lines.append(f"| {c['id']} | {c.get('value', '')} {c.get('unit', '')} | {STATUS_ICON.get(v['status'], '')} {STATUS_KO.get(v['status'], v['status'])}{changed} | {store.md_cell(v['detail'])} |")
    led.save()
    head = f"{len(targets)}건 재검증: " + ", ".join(f"{STATUS_KO.get(k, k)} {n}" for k, n in counts.items())
    return head + "\n\n" + "\n".join(lines)


@mcp.tool(name="pt_claim_list", annotations=RO)
@guarded
def pt_claim_list(
    manuscript: Annotated[str, Field(description="이 원고의 주장만. 비우면 전부.")] = "",
    only_problems: Annotated[bool, Field(description="참이면 '검증됨'이 아니거나 검증 층끼리 충돌하는 주장만")] = False,
) -> str:
    """근거 장부의 주장 목록과 검증 상태, 여러 검증 층을 합친 종합 등급(검증됨 · 이중 검증 · 충돌)을 보여 준다. 읽기 전용."""
    cfg, led, _ = ctx()
    rows = [c for c in led.claims.values() if (not manuscript or c.get("manuscript") == manuscript.strip()) and (not only_problems or c["verification"]["status"] != "verified" or store.claim_grade(led, c)[1] == "충돌")]
    if not rows:
        return "해당하는 주장이 없습니다."
    lines = ["| ID | 주장 | 값 | 출처 | 대조 | 종합 (검증 층 수) | 투고본 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for c in sorted(rows, key=lambda c: c["id"]):
        s = c["source"]
        src = f"{s.get('label') or s.get('citekey')} {s.get('locator', '')}".strip() if s["kind"] == "literature" else f"{Path(s['file']).name}:{s['column']}"
        v = c["verification"]["status"]
        lines.append(f"| {c['id']} | {store.md_cell(c['statement'][:70])} | {c.get('value', '')} {c.get('unit', '')} | {store.md_cell(src)} | {STATUS_ICON.get(v, '')} {STATUS_KO.get(v, v)} | {' '.join(store.claim_grade(led, c))} ({len(store.claim_layers(led, c))}) | {store.reflection_label(c)} |")
    return f"주장 {len(rows)}건\n\n" + "\n".join(lines)


# ======================================================================
# 원고 점검
# ======================================================================
@mcp.tool(name="pt_manuscript_audit", annotations=RW_IDEM)
@guarded
def pt_manuscript_audit(
    path: Annotated[str, Field(description="원고 파일의 절대 경로 (.docx .md .txt .pdf). 한글(.hwp)은 PDF나 docx로 내보낸 파일")],
    manuscript: Annotated[str, Field(description="근거 장부의 원고 이름. 주면 그 원고의 주장만 대조하고 주장별 반영 여부를 판정한다. 장부에 원고가 하나뿐이면 비워도 된다.")] = "",
) -> str:
    """원고를 읽어 양방향으로 대조한다. 투고 직전 최종 파일에 돌리면 그 결과가 '워크플로우 결과가 투고본에 반영됨'의 증빙이 된다.

    원고 → 장부: (1) 근거가 등록되지 않은 수치 (2) 참고문헌에 없는 인용과 인용되지 않은 참고문헌 (3) Zotero에 없는 참고문헌.
    장부 → 원고: (4) 주장마다 반영됨 · 문장 바뀜 · 반영 안 됨을 판정한다. 값이 원고에 있는지, 등록한 문장과 비슷한 문장이 있는지,
    문헌이 참고문헌에 있고 본문에서 인용되는지를 본다. 판정은 각 주장 노트에도 기록된다.
    수치 추출과 문장 대조는 정규식·글자 유사도 기반의 어림이다. 결과는 Obsidian 점검 노트로도 남는다.
    """
    cfg, led, zot = ctx()
    path = cfg.resolve_path(path)
    paras = ms.read_paragraphs(path)
    body, refs = ms.split_refs(paras)
    numbers = ms.extract_numbers(body)
    claims = [c for c in led.claims.values() if not manuscript or c.get("manuscript") == manuscript.strip()]
    backed, unbacked = ms.match_claims(numbers, claims)
    parsed = ms.parse_references(refs)
    numcit = ms.extract_numeric_citations(body)
    if parsed:  # 인용 방식은 참고문헌 목록의 모양으로 판단한다
        numbered = sum(r["num"] is not None for r in parsed) > len(parsed) / 2
    else:
        numbered = len(numcit["cited"]) > len(ms.extract_citations(body))
    if numbered:  # 번호식 인용 (JANT 등)
        cmp = ms.compare_numeric(numcit, parsed)
        missing = [f"[{n}]" for n in cmp["missing_in_refs"]]
        uncited = cmp["uncited_refs"]
        order_note = f"⚠️ 인용 순서: {cmp['order_violation']}. 번호는 본문에서 처음 인용된 순서와 같아야 합니다." if cmp["order_violation"] else ""
        n_cites, mode = len(numcit["cited"]), "번호식 [n]"
    else:  # 저자-연도 인용 (JPNT 등)
        cites = ms.extract_citations(body)
        cmp = ms.compare_citations(cites, parsed)
        missing = [f"{a} {y}" for a, y in cmp["missing_in_refs"]]
        uncited = cmp["uncited_refs"]
        order_note = "" if cmp["alphabetical"] or not parsed else "⚠️ 참고문헌이 알파벳순이 아닙니다."
        n_cites, mode = len(cites), "저자-연도"
    not_in_zotero, zerr = [], ""
    try:
        idx = {(jpnt.surnames(it["data"])[0].lower() if jpnt.surnames(it["data"]) else "", jpnt.year_of(it["data"])) for it in zot.all_items()}
        for r in parsed:
            if r["year"] and (r["first"].lower(), r["year"][:4]) not in idx:
                not_in_zotero.append(r)
    except ZoteroError as e:
        zerr = str(e)
    bad = [b for b in backed if any(c["verification"]["status"] != "verified" for c in b["claims"])]
    name = Path(path).name
    out = [
        f"# 원고 점검 · {name}",
        "",
        f"- 점검 시각: {store.now()} · 문단 {len(paras)}개 · 참고문헌 {len(parsed)}건 · 본문 인용 {n_cites}종 ({mode})",
        f"- 수치 후보 {len(backed) + len(unbacked)}종: 근거 등록됨 **{len(backed)}** (그중 검증 안 된 것 {len(bad)}) · 근거 없음 **{len(unbacked)}**",
        f"- 참고문헌에 없는 인용 **{len(missing)}** · 인용되지 않은 참고문헌 **{len(uncited)}** · Zotero에 없는 참고문헌 **{len(not_in_zotero)}**" + (f" (Zotero 확인 실패: {zerr})" if zerr else ""),
        "",
        "## 근거가 등록되지 않은 수치",
    ]
    if unbacked:
        out += ["| 값 | 단위 | 문장 |", "| --- | --- | --- |"] + [f"| {n['text']} | {n['unit']} | {store.md_cell(n['sentence'])} |" for n in unbacked[:60]]
        if len(unbacked) > 60:
            out.append(f"… 외 {len(unbacked) - 60}건")
    else:
        out.append("없음.")
    out += ["", "## 근거가 등록된 수치"]
    if backed:
        out += ["| 값 | 주장 | 상태 |", "| --- | --- | --- |"]
        for b in backed:
            for c in b["claims"]:
                v = c["verification"]["status"]
                link = f"[[{Path(c['note']).stem}]]" if c.get("note") else c["id"]
                out.append(f"| {b['text']} {b['unit']} | {link} | {STATUS_ICON.get(v, '')} {STATUS_KO.get(v, v)} |")
    else:
        out.append("없음.")
    out += ["", "## 인용과 참고문헌", "**본문에 인용했지만 참고문헌 목록에 없는 것**"]
    out += [f"- {m}" for m in missing] or ["- 없음"]
    out += ["", "**참고문헌 목록에 있지만 본문에서 인용하지 않은 것**"]
    out += [f"- {r['text'][:120]}" for r in uncited] or ["- 없음"]
    out += ["", "**Zotero 라이브러리에서 찾지 못한 참고문헌** (제1저자 성 + 연도 기준)"]
    out += [f"- {r['text'][:120]}" for r in not_in_zotero] or ["- 없음"]
    if order_note:
        out += ["", order_note]
    # 장부 → 원고: 주장별 반영 여부
    names = {c.get("manuscript") for c in led.claims.values()}
    scope = manuscript.strip() or (next(iter(names)) if len(names) == 1 else "")
    refl_counts: dict[str, int] = {}
    out += ["", "## 주장별 투고본 반영 여부"]
    if scope:
        targets = [c for c in led.claims.values() if c.get("manuscript") == scope]
        results = reflect.reflect(paras, targets)
        for r in results:
            c = led.claims[r["id"]]
            c["reflection"] = {**r, "file": name, "at": store.now()}
            store.write_claim_note(cfg, led, c)
            refl_counts[r["status"]] = refl_counts.get(r["status"], 0) + 1
        led.save()
        if results:
            out.append(f"원고 '{scope}'의 주장 {len(results)}건 중 " + ", ".join(f"{reflect.KO[k]} {refl_counts.get(k, 0)}" for k in ("reflected", "changed", "absent")) + f" · 확인한 파일 `{name}`")
            out += ["", "| 주장 | 반영 | 원고에서 찾은 문장 | 위치 | 비고 |", "| --- | --- | --- | --- | --- |"]
            for r in results:
                c = led.claims[r["id"]]
                link = f"[[{Path(c['note']).stem}]]" if c.get("note") else c["id"]
                out.append(f"| {link} | {reflect.ICON[r['status']]} {reflect.KO[r['status']]} | {store.md_cell(r['sentence'][:110])} | {store.md_cell(r['section'])} | {store.md_cell('; '.join(r['notes']))} |")
            out += ["", "> '반영됨'은 등록한 문장이 원고에 있다는 뜻입니다. 많이 풀어 썼거나 다른 언어로 옮긴 문장은 '문장 바뀜'으로 나올 수 있으니 주장 노트의 원고 문장과 직접 대조하세요."]
        else:
            out.append(f"원고 '{scope}'로 등록된 주장이 없습니다.")
    else:
        out.append("장부에 원고가 여러 개 있습니다. manuscript에 원고 이름을 주면 주장별 반영 여부를 판정합니다: " + ", ".join(sorted(n for n in names if n)))
    out += ["", "> 수치·인용 추출은 정규식 기반 어림 규칙이라 빠지거나 잘못 잡힌 것이 있을 수 있습니다. 최종 확인은 직접 합니다."]
    note = cfg.pt_path / "Audits" / f"{dt.date.today().isoformat()} 원고 점검 - {store.safe_name(Path(path).stem, 60)}.md"
    fm = f"---\ntype: pt-audit\ndate: {dt.date.today().isoformat()}\nfile: {store.ystr(path)}\nunbacked: {len(unbacked)}\nmissing_refs: {len(missing)}\nclaims_reflected: {refl_counts.get('reflected', 0)}\nclaims_changed: {refl_counts.get('changed', 0)}\nclaims_absent: {refl_counts.get('absent', 0)}\ntags:\n  - papertrail/audit\n---\n\n"
    store.write_note(note, fm + "\n".join(out))
    return "\n".join(out) + f"\n\n점검 노트: [[{note.stem}]]"


@mcp.tool(name="pt_journal_check", annotations=RO)
@guarded
def pt_journal_check(
    path: Annotated[str, Field(description="원고 파일의 절대 경로 (.docx .md .txt .pdf). 한글(.hwp)은 PDF나 docx로 내보낸 파일")],
    journal: Annotated[str, Field(description="학술지 프로필 이름. 내장: 'generic'(공통 점검만), 'jant', 'jpnt'. pt_journal_profile로 만든 이름도 가능. 비우면 설정의 journal.")] = "",
) -> str:
    """원고가 학술지 작성 규정을 지키는지 점검한다. 읽기 전용. 어느 학술지든 프로필만 있으면 같은 엔진으로 점검한다.

    모든 프로필 공통: 본문 인용과 참고문헌의 양방향 대조, 번호 연속성, 본문에서 언급되지 않은 그림·표.
    프로필별: 요약 길이, 키워드 수, 장·절 번호 형식, 인용 방식, 참고문헌 형식(언어·DOI·et al.), 캡션, 단위 띄어쓰기, AI 사용 선언.
    투고할 학술지의 프로필이 없으면 pt_journal_profile(action='save')로 투고 규정을 옮겨 적어 만든다.
    """
    cfg = load_config()
    prof = profiles.get_profile(cfg, journal)
    path = cfg.resolve_path(path)
    issues = profiles.check(prof, ms.read_paragraphs(path))
    icon = {"error": "❌", "warn": "⚠️", "info": "ℹ️"}
    n = {k: sum(1 for i in issues if i["level"] == k) for k in icon}
    lines = [f"## {prof['label']} 규정 점검 · {Path(path).name}", f"고칠 것 {n['error']} · 확인할 것 {n['warn']} · 참고 {n['info']}", ""]
    for lv in ("error", "warn", "info"):
        lines += [f"- {icon[lv]} **{i['rule']}**: {i['detail']}" for i in issues if i["level"] == lv]
    lines += ["", prof["unchecked"], f"프로필: `{prof['name']}` · 규정 출처: {prof['source']}"]
    if path.lower().endswith(".pdf"):
        lines.append("주의: PDF는 단 배치에 따라 문단 순서가 섞여 요약·캡션 판정이 틀릴 수 있습니다. docx나 txt로 점검하는 편이 정확합니다.")
    return "\n".join(lines)


@mcp.tool(name="pt_journal_profile", annotations=RW_IDEM)
@guarded
def pt_journal_profile(
    action: Annotated[str, Field(description="'list'(쓸 수 있는 프로필 목록) · 'show'(프로필 내용 보기) · 'save'(새 프로필 저장/수정)")] = "list",
    name: Annotated[str, Field(description="프로필 이름. 영문 소문자·숫자·하이픈. 예: 'ieee-taes', 'kasas', 'sensors'")] = "",
    settings: Annotated[dict, Field(description="[save] 프로필 설정. 적은 키만 바꾸고 나머지는 extends한 프로필(기본 'generic')을 따른다. 예: {'label': 'IEEE TAES', 'citation': 'numbered', 'reference': {'formatter': 'csl', 'csl': 'ieee', 'order': 'citation'}, 'abstract': {'max_words': 250}, 'keywords': {'min': 3, 'max': 8}}")] = {},
) -> str:
    """학술지 프로필을 보고 만든다. 프로필은 한 학술지의 작성 규정을 값으로 적은 것이고, pt_journal_check와 pt_references가 이를 따른다.

    새 학술지에 투고할 때: 그 학술지의 투고 규정을 읽고(웹 검색·PDF) 아래 키에 옮겨 적어 save한다. 규정에서 확인하지 못한 항목은 넣지 않는다.
    settings 키:
      label, source(규정 출처), extends('generic' | 'jant' | 'jpnt' | 다른 프로필)
      citation: 'numbered' | 'author-year' | 'auto' · strict_numbered_forms: bool
      reference: {formatter: 'csl' | 'jant' | 'jpnt', csl: 'ieee' 등 CSL 스타일 ID, order: 'citation' | 'alphabetical' | 'auto'}
      abstract: {max_words, note} · abstract_local: {label, pattern, max_chars} (본문 언어 요약이 따로 있을 때)
      keywords: {label, pattern, min, max, capitalize_first, english_only}
      required_sections: [{label, pattern(정규식)}] · structure_hint
      headings: {chapter: 'roman' | 'arabic' | 'any', section: 'dash' | 'dot' | 'any'}
      captions: {bilingual: bool} · unit_space · sentence_start · abbreviations
      wording: [{rule, pattern, message, level}] (본문에서 찾을 금지 표기)
      ref_rules: {english_only, forbid_et_al, upper_vol_no, hyphen_pages, no_title_quotes, need_doi_or_url, doi_ok, doi_bad, doi_example}
      ai_policy: {kind: 'declaration-required' | 'none-found' | 'unknown', pattern, note} · unchecked
    """
    cfg = load_config()
    act = action.strip().lower()
    if act == "list":
        lines = [f"현재 기본 프로필: `{cfg.journal}`", "", "| 이름 | 설명 |", "| --- | --- |"]
        lines += [f"| `{k}` | {v} |" for k, v in profiles.available(cfg).items()]
        lines.append("\n참고문헌 형식은 프로필과 별개로 pt_references(style='ieee')처럼 CSL 스타일 ID를 직접 줄 수도 있습니다.")
        return "\n".join(lines)
    if act == "show":
        prof = profiles.get_profile(cfg, name)
        return f"## 프로필 `{prof['name']}` · {prof['label']}\n\n```json\n" + json.dumps(prof, ensure_ascii=False, indent=2) + "\n```"
    if act == "save":
        require_vault(cfg)
        path = profiles.save_profile(cfg, name, dict(settings))
        prof = profiles.get_profile(cfg, name)
        return (
            f"프로필 `{prof['name']}`을 저장했습니다: `{store.rel(cfg, path)}`\n"
            f"- 인용 방식: {prof['citation']} · 참고문헌: {prof['reference']}\n"
            f"- 쓰는 법: pt_journal_check(path, journal='{prof['name']}'), 기본값으로 쓰려면 설정의 journal을 '{prof['name']}'으로 바꿉니다.\n"
            "- 이 파일을 다른 사람에게 주면 같은 학술지 점검을 그대로 쓸 수 있습니다."
        )
    return "오류: action은 'list', 'show', 'save' 중 하나입니다."


def _gather_items(led: Ledger, zot: Zotero, citekeys: list[str], collection: str, manuscript: str) -> tuple[list[dict], list[str]]:
    keys = [k.strip().lstrip("@") for k in citekeys if k.strip()]
    if manuscript:
        keys += [c["source"]["citekey"] for c in sorted(led.claims.values(), key=lambda c: c["id"]) if c.get("manuscript") == manuscript.strip() and c["source"]["kind"] == "literature"]
    items, missing = [], []
    for k in dict.fromkeys(keys):
        it = zot.find(k)
        if it:
            items.append(it)
        else:
            sug = zot.suggest(k, 3)
            missing.append(k + (f" (비슷한 키: {', '.join(sug)})" if sug else ""))
    if collection:
        items += sorted(zot.collection_items(collection), key=lambda it: jpnt.sort_key(it["data"]))
    return list({it["key"]: it for it in items}.values()), missing


@mcp.tool(name="pt_references", annotations=RO)
@guarded
def pt_references(
    citekeys: Annotated[list[str], Field(description="Zotero citekey 목록. 번호식 스타일에서는 본문에서 처음 인용하는 순서대로 준다. 예: ['wangIntegrityMonitoringPrecise2021', 'decleeneDefiningPseudorangeIntegrity2000']")] = [],
    collection: Annotated[str, Field(description="Zotero 컬렉션 이름 또는 키. 주면 그 컬렉션의 모든 항목을 뒤에 덧붙인다.")] = "",
    manuscript: Annotated[str, Field(description="원고 이름. 주면 근거 장부에서 그 원고가 문헌 근거로 쓴 citekey를 등록 순서대로 덧붙인다.")] = "",
    style: Annotated[str, Field(description="참고문헌 스타일. 'jant', 'jpnt'(내장) 또는 CSL 스타일 ID('ieee', 'apa', 'nature', 'elsevier-harvard', 'american-physics-society' 등 zotero.org/styles의 ID). 비우면 학술지 프로필을 따른다.")] = "",
) -> str:
    """Zotero 서지 정보를 원하는 학술지 형식의 참고문헌 목록과 본문 인용 표기로 바꾼다. 읽기 전용.

    CSL 스타일은 Zotero의 처리기가 만들므로 Zotero가 지원하는 1만여 개 학술지 형식을 모두 쓸 수 있다. CSL이 없는 국내 학술지(JANT, JPNT)는 내장 형식기를 쓴다.
    번호식은 준 순서대로 번호를 붙이고, 저자-연도식은 알파벳순으로 정렬한다. Zotero에 비어 있는 서지 필드와 서지 검증 결과를 함께 알려 준다.
    """
    cfg, led, zot = ctx()
    items, missing = _gather_items(led, zot, citekeys, collection, manuscript)
    if not items:
        return "오류: 변환할 항목이 없습니다. citekeys, collection, manuscript 중 하나를 주세요." + (f" 찾지 못한 키: {'; '.join(missing)}" if missing else "")
    refs, meta = styles.build_reference_list(cfg, zot, items, style)
    by_key = {Zotero.citekey_of(it) or it["key"]: it for it in items}
    lines = [f"## References ({styles.label(meta['kind'], meta['id'])}, {meta['order']})", ""] + [r["reference"] for r in refs]
    lines += ["", "## 본문 인용 표기와 서지 검증", "| citekey | 본문 표기 | 서지 검증 |", "| --- | --- | --- |"]
    for r in refs:
        chk = (led.refs.get(r["citekey"]) or {}).get("check")
        lines.append(f"| {r['citekey']} | {r['cite']} | {store.REF_KO.get(chk['status'], chk['status']) if chk else '미실행 (pt_ref_verify)'} |")
    gaps = []
    for r in refs:
        it = by_key.get(r["citekey"])
        if not it:
            continue
        d = it["data"]
        need = {"journalArticle": ["publicationTitle", "volume", "pages"], "conferencePaper": ["proceedingsTitle", "pages"]}.get(d.get("itemType"), [])
        lack = [f for f in need if not d.get(f)]
        if d.get("itemType") == "journalArticle" and not d.get("DOI"):
            lack.append("DOI")
        if meta["kind"] == "jant":
            if d.get("itemType") == "journalArticle" and not d.get("issue"):
                lack.append("issue(No.)")
            if d.get("itemType") in ("journalArticle", "conferencePaper") and not jant.month_of(d):
                lack.append("발행 월")
        msgs = ([f"Zotero에 {', '.join(lack)} 없음"] if lack else []) + ([r["note"]] if r.get("note") else [])
        if msgs:
            gaps.append(f"- {r['cite'] if meta['numbered'] else ''} {r['citekey']}: " + " · ".join(msgs))
    if gaps:
        lines += ["", "## 손볼 항목 (Zotero에서 채운 뒤 다시 실행. 빠진 값은 pt_ref_verify가 찾아 줍니다)"] + gaps
    if missing:
        lines += ["", "## Zotero에서 찾지 못한 키"] + [f"- {m}" for m in missing]
    if meta["kind"] == "jant":
        lines += ["", "> 학술지·도서·학술대회 이름은 기울임체로 바꾸고, 제목은 문장형(첫 글자·고유명사·약어만 대문자)으로 맞추세요. 국문 문헌도 영문으로 적습니다. 본문에서 인용 순서가 바뀌면 순서를 고쳐 다시 실행하세요."]
    elif meta["kind"] == "csl":
        lines += ["", f"> Zotero의 CSL 처리기가 만든 결과입니다(스타일 `{meta['id']}`). 기울임체 등 글자 모양은 빠져 있으므로 최종본은 Zotero 워드 플러그인이나 학술지 양식으로 확인하세요."]
    return "\n".join(lines)


@mcp.tool(name="pt_ref_verify", annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True))
@guarded
def pt_ref_verify(
    citekeys: Annotated[list[str], Field(description="검증할 Zotero citekey 목록")] = [],
    collection: Annotated[str, Field(description="Zotero 컬렉션 이름 또는 키")] = "",
    manuscript: Annotated[str, Field(description="원고 이름. 근거 장부에서 그 원고가 쓴 문헌 전체")] = "",
) -> str:
    """참고문헌 자체를 검증한다: 그 문헌이 실제로 있는가, Zotero의 서지(제목·저자·연도·권·호·쪽)가 맞는가, 철회되지 않았는가.

    Crossref와 OpenAlex의 공개 API에 DOI(없으면 제목)만 보내 대조한다. 원고 내용은 보내지 않는다.
    Zotero에 빠진 DOI·권·호·쪽·발행 월을 찾아 주고, 온라인 공개 연도와 인쇄본 연도가 다르면 알려 준다.
    결과는 근거 장부에 저장되어 해당 문헌을 쓰는 주장의 검증 층에 나타난다. 학술대회 논문·보고서는 등록되지 않은 경우가 많다.
    """
    cfg, led, zot = ctx()
    items, missing = _gather_items(led, zot, citekeys, collection, manuscript)
    if not items:
        return "오류: 검증할 항목이 없습니다. citekeys, collection, manuscript 중 하나를 주세요." + (f" 찾지 못한 키: {'; '.join(missing)}" if missing else "")
    icon = {"ok": "✅", "warn": "⚠️", "fail": "❌", "unknown": "⬜"}
    rows, counts, touched, net_err = [], {}, set(), ""
    for it in items:
        ck = Zotero.citekey_of(it) or it["key"]
        try:
            res = refcheck.check_item(it["data"])
        except refcheck.RefCheckError as e:
            net_err = str(e)
            rows.append(f"| {ck} | ⬜ 확인 못함 | {store.md_cell(net_err)} | |")
            continue
        led.refs.setdefault(ck, {})["check"] = {**res, "issues": [list(x) for x in res["issues"]], "at": store.now()}
        touched.add(ck)
        counts[res["status"]] = counts.get(res["status"], 0) + 1
        lit = store.find_lit_note(cfg, it)
        name = f"[[{lit.stem}]]" if lit else cite_label(it)
        detail = "<br>".join(f"{'❌' if lv == 'fail' else '⚠️' if lv == 'warn' else 'ℹ️'} {store.md_cell(t)}" for lv, t in res["issues"]) or "서지 일치"
        fill = "<br>".join(f"{k}: {v}" for k, v in res["suggest"].items())
        rows.append(f"| {ck}<br>{name} | {icon[res['status']]} {store.REF_KO[res['status']]} ({' · '.join(res['sources']) or '-'}) | {detail} | {fill} |")
    for c in led.claims.values():
        if c["source"]["kind"] == "literature" and c["source"].get("citekey") in touched:
            store.write_claim_note(cfg, led, c)
    led.save()
    head = f"참고문헌 {len(items)}건 검증: " + ", ".join(f"{store.REF_KO[k]} {n}" for k, n in counts.items())
    out = [f"# 참고문헌 검증 · {store.now()}", "", head, "", "| 문헌 | 상태 | 내용 | Zotero에 채울 값 |", "| --- | --- | --- | --- |"] + rows
    if missing:
        out += ["", "**Zotero에서 찾지 못한 키**"] + [f"- {m}" for m in missing]
    out += ["", "> Crossref·OpenAlex에 DOI 또는 제목만 보내 대조했습니다. '등록 안 됨'은 문헌이 없다는 뜻이 아닙니다(학술대회·보고서·단행본). '확인됨'은 서지가 맞다는 뜻이지 인용한 내용이 맞다는 뜻이 아닙니다."]
    note = cfg.pt_path / "Audits" / f"{dt.date.today().isoformat()} 참고문헌 검증.md"
    store.write_note(note, f"---\ntype: pt-refcheck\ndate: {dt.date.today().isoformat()}\nchecked: {len(items)}\ntags:\n  - papertrail/audit\n---\n\n" + "\n".join(out))
    return "\n".join(out) + f"\n\n검증 노트: [[{note.stem}]]"


@mcp.tool(name="pt_external_check", annotations=RW)
@guarded
def pt_external_check(
    target: Annotated[str, Field(description="주장 ID(예: 'C-003') 또는 문헌의 Zotero citekey")],
    checker: Annotated[str, Field(description="결과를 낸 외부 검증기 이름. 예: 'Starbuck', 'citecheck', 'citefact', 'Scite', 'OpenAlex MCP', 'Semantic Scholar MCP', '직접 확인'")],
    verdict: Annotated[str, Field(description="'pass'(뒷받침함·존재함) · 'warn'(부분적·판단 불가) · 'fail'(뒷받침하지 않음·찾지 못함·철회·반박됨)")],
    detail: Annotated[str, Field(description="검증기가 돌려준 판정 문구와 근거를 그대로 요약. 예: 'Supported. 근거 문장: \"…\" (p.6)', 'Scite: supporting 12, contrasting 1'")] = "",
) -> str:
    """PaperTrail 밖의 검증기(다른 MCP)가 낸 결과를 주장이나 문헌에 기록해, 여러 검증기의 결과를 하나의 검증 등급으로 합친다.

    PaperTrail은 '그 문장이 원문에 있는가'를 기계적으로 확인한다. '그 문장이 주장을 뒷받침하는가'(Starbuck, citefact),
    '그 논문이 이후 연구에서 반박되었는가'(Scite) 같은 판단은 다른 도구의 몫이다. 그 결과를 여기에 기록하면
    주장 노트의 검증 층에 나란히 나타나고, 층끼리 결과가 다르면 '충돌'로 표시된다.
    외부 검증기가 실제로 돌려준 결과만 기록한다. 같은 검증기의 결과를 다시 기록하면 덮어쓴다.
    """
    cfg, led, zot = ctx()
    v = verdict.strip().lower()
    if v not in ("pass", "warn", "fail"):
        return "오류: verdict는 'pass', 'warn', 'fail' 중 하나입니다."
    entry = {"checker": checker.strip(), "verdict": v, "detail": detail.strip(), "at": store.now()}

    def put(lst: list) -> None:
        lst[:] = [e for e in lst if e["checker"].lower() != entry["checker"].lower()] + [entry]

    claim = led.claims.get(target.strip().upper())
    if claim:
        put(claim.setdefault("external", []))
        note = store.write_claim_note(cfg, led, claim)
        led.save()
        icon, grade = store.claim_grade(led, claim)
        msg = f"**{claim['id']}**에 {entry['checker']}의 결과({v})를 기록했습니다. 종합: {icon} {grade} · 검증 층 {len(store.claim_layers(led, claim))}개 · [[{note.stem}]]"
        if grade == "충돌":
            msg += "\n⚠️ PaperTrail 대조는 통과했지만 외부 검증기가 실패로 판정했습니다. 원문을 직접 읽고 문장을 고치거나 근거를 바꾸세요."
        return msg
    item = zot.find(target)
    if not item:
        return f"오류: '{target}'은 등록된 주장 ID도 Zotero citekey도 아닙니다. pt_claim_list로 ID를 확인하세요."
    ck = Zotero.citekey_of(item) or item["key"]
    put(led.refs.setdefault(ck, {}).setdefault("external", []))
    affected = [c for c in led.claims.values() if c["source"]["kind"] == "literature" and c["source"].get("citekey") == ck]
    for c in affected:
        store.write_claim_note(cfg, led, c)
    led.save()
    return f"문헌 **{ck}**({cite_label(item)})에 {entry['checker']}의 결과({v})를 기록했습니다. 이 문헌을 쓰는 주장 {len(affected)}건의 검증 층에 반영했습니다."


@mcp.tool(name="pt_ai_declaration", annotations=RO)
@guarded
def pt_ai_declaration(
    manuscript: Annotated[str, Field(description="원고 이름. 비우면 전체 기록 기준.")] = "",
    journal: Annotated[str, Field(description="학술지 프로필 이름. 비우면 설정의 journal.")] = "",
) -> str:
    """생성형 AI 사용 내역을 밝히는 문구의 초안을 실행 기록에 근거해 만든다. 읽기 전용.

    선언 절이 필수인 학술지(프로필의 ai_policy가 declaration-required)는 그 형식으로, 그 밖에는 감사의 글·편집위원회 알림용 국·영문 문구로 만든다.
    초안은 이 서버의 기록만 반영하므로, 실제 사용 내용과 다르면 반드시 고친다.
    """
    cfg, led, _ = ctx()
    prof = profiles.get_profile(cfg, journal)
    runs = [r for r in led.runs.values() if r.get("counted") and (not manuscript or (r.get("manuscript_note") and Path(r["manuscript_note"]).stem == manuscript.strip()))]
    claims = [c for c in led.claims.values() if not manuscript or c.get("manuscript") == manuscript.strip()]
    nlit = sum(1 for c in claims if c["source"]["kind"] == "literature")
    text = (
        "During the preparation of this work, the authors used Claude (Anthropic) together with reference-management tools "
        "(Zotero, Obsidian) in order to search and organize the literature, to cross-check cited statements and reported values "
        "against the source documents and the authors' own result files, and to improve the clarity of the language. "
        "The tool was not used to generate data, analyses, results, or conclusions. After using this tool, the authors reviewed "
        "and edited the content as needed and take full responsibility for the content of the publication."
    )
    basis = f"### 근거가 된 기록\n- 끝까지 수행한 실행 {len(runs)}회\n- 근거 장부: 문헌 근거 {nlit}건, 내 결과 자료 근거 {len(claims) - nlit}건\n\n"
    note = prof["ai_policy"].get("note", "")
    if prof["ai_policy"].get("kind") == "declaration-required":
        return (
            "## Declaration of Generative AI and AI-assisted Technologies in the Writing Process (초안)\n\n" + text + "\n\n" + basis
            + f"### 확인할 것 ({prof['label']})\n- {note}\n- 이 문단은 실제 사용과 일치할 때만 쓸 수 있습니다. 공저자·교신저자와 문구를 확정하세요."
        )
    kor = (
        "본 논문의 작성 과정에서 문헌 검색·정리, 인용 문장과 수치의 원문·결과 파일 대조, 문장 교정에 생성형 AI(Claude, Anthropic)와 "
        "문헌 관리 도구(Zotero, Obsidian)를 사용하였다. 데이터, 분석, 결과 및 결론은 AI로 생성하지 않았으며, 저자들이 모든 내용을 검토하였고 그에 대한 책임을 진다."
    )
    return (
        "## 생성형 AI 사용 내역 문구 (초안)\n\n**국문** (감사의 글 또는 투고 시 편집위원회 알림용)\n\n" + kor + "\n\n**영문**\n\n" + text + "\n\n" + basis
        + f"### 확인할 것 ({prof['label']})\n- {note}\n"
        "- 의무 조항이 없더라도 밝혀 두는 편이 안전하며, 넣을지와 위치는 지도교수·편집위원회와 정하세요.\n"
        "- 이 문구는 실제 사용과 일치할 때만 쓸 수 있습니다. 위조·변조·표절 금지는 어느 학술지에서나 그대로 적용됩니다."
    )


# ======================================================================
# 프롬프트
# ======================================================================
@mcp.prompt(name="evidence_cycle", description="근거 한 건을 원고에 넣는 워크플로우 1회(검색 → Zotero → Obsidian → 산출·검증)를 수행한다.")
def evidence_cycle(question: str, manuscript: str, section: str = "") -> str:
    return f"""다음 목적으로 연구 워크플로우를 한 바퀴 수행해 주세요.

목적: {question}
원고: {manuscript}
반영 위치: {section or '(정해지면 알려 드림)'}

순서와 규칙
1. pt_run_start로 실행을 시작합니다(purpose에 위 목적, manuscript에 원고 이름).
2. [검색] Semantic Scholar나 OpenAlex(국내 문헌은 KISTI)로 검색합니다. 검색어와 결과 편수, 후보 논문을 표로 보여 주고 어떤 것을 쓸지 저에게 묻습니다. 그런 다음 pt_run_stage(stage='search', artifacts=['query:...'])로 기록합니다.
3. [수집] 제가 고른 논문을 Zotero MCP로 저장합니다(이미 있으면 그 항목을 씁니다). pt_run_stage(stage='collect', artifacts=['zotero:<citekey>', ...]).
4. [정리] pt_lit_note로 문헌 노트를 준비하고, 원고에 쓸 사실마다 pt_claim_add로 주장을 등록합니다. 문헌 근거에는 원문 문장을 그대로 quote에 넣고 위치(locator)를 적습니다. 제 계산 결과에서 온 값은 pt_data_lookup으로 파일에서 읽어 data 근거로 등록합니다. pt_run_stage(stage='note', artifacts=['note:...', 'claim:C-...']).
   새로 쓰는 문헌은 pt_ref_verify로 서지·철회 여부를 확인합니다. 인용 검증 MCP(Starbuck, citecheck, citefact, Scite 등)가 연결되어 있으면 주장마다 돌려 보고 그 결과를 pt_external_check로 기록합니다. 연결되어 있지 않으면 건너뛰고 그렇다고 말합니다.
5. [산출·검증] 등록한 주장만을 근거로, 제가 원고에 넣을 문장을 제안하거나 제 문장을 다듬습니다. pt_claim_verify로 다시 대조하고, 검증되지 않은 주장은 문장에 쓰지 않습니다. 원고 파일을 제가 알려 주면 pt_run_stage(stage='output', artifacts=['file:<원고 경로>', 'claim:C-...']).
6. pt_run_finish로 마무리하고 일지용 한 줄을 보여 줍니다.

지킬 것
- 수치를 기억으로 쓰지 않습니다. 반드시 pt_data_lookup이나 원문 인용에서 가져옵니다.
- 결과 해석과 결론은 제가 정합니다. 저에게 묻지 않고 과학적 주장을 새로 만들지 않습니다.
- 검증이 실패하면 실패했다고 말하고, 원문 어디를 봐야 하는지 알려 줍니다.
- 실제로 하지 않은 단계는 기록하지 않습니다."""


@mcp.prompt(name="verify_manuscript", description="투고 전 원고 전체를 점검한다(수치 근거, 인용, 학술지 규정).")
def verify_manuscript(path: str, manuscript: str = "") -> str:
    return f"""원고 `{path}`를 투고 전 점검해 주세요.
1. pt_claim_verify(claim_id='all'{", manuscript='" + manuscript + "'" if manuscript else ""})로 등록된 모든 근거를 다시 대조합니다.
(pt_manuscript_audit은 주장마다 이 원고에 반영됐는지도 판정합니다. '문장 바뀜'과 '반영 안 됨'은 따로 모아 보여 주세요.)
2. pt_ref_verify(manuscript=...)로 참고문헌이 실재하는지, 서지가 맞는지, 철회되지 않았는지 확인합니다.
2-1. pt_manuscript_audit으로 근거 없는 수치와 인용·참고문헌 불일치를 찾습니다.
3. pt_journal_check로 투고 학술지 규정 위반을 찾습니다.
4. pt_claim_list(only_problems=true)로 검증 층끼리 충돌하는 주장을 확인합니다. 그런 다음 결과를 '반드시 고칠 것 / 확인할 것 / 참고'로 묶어 정리하고, 근거 없는 수치마다 어느 결과 파일이나 문헌을 근거로 등록하면 될지 제안합니다. 추측으로 근거를 지어내지 않습니다."""


@mcp.prompt(name="weekly_report", description="이번 주 사용 일지를 정리하고 제출용 docx를 만든다.")
def weekly_report() -> str:
    return """이번 주 PaperTrail 사용 일지를 정리해 주세요.
1. pt_status로 끝내지 않은 실행이 있는지 봅니다. 있으면 무엇이 빠졌는지 알려 주고, 실제로 한 단계만 보완합니다.
2. pt_weekly_log(export_docx=true)로 표와 제출용 docx를 만듭니다.
3. 캡쳐로 쓰기 좋은 실행 1건을 골라, 어떤 화면(검색 결과, Zotero 컬렉션, Obsidian 노트, 원고)을 한 장에 모으면 되는지 알려 줍니다."""


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
