"""SourceAnchor MCP 서버 (stdio).

문장 하나 → 뒷받침하는 원문 문장과 쪽(찾은 문헌이 반대 결과면 반박으로 표시). 이해가 안 되는 문장 → 입문·원전·최신 순서의 읽기 목록.
판단(검색어 만들기, 근거 판정)은 이 서버를 부르는 Claude가 하고, 서버는 검색·원문 확보·인용문 실재 확인·기록을 맡는다.
"""

from __future__ import annotations

import datetime as dt
import difflib
import functools
import json
import logging
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import __version__, docs, fulltext, graph, search, sources as src, store, summary
from .config import Config, ConfigError, load_config, require_vault
from .fulltext import LEVEL_KO, page_ref
from .sources import SourceError, Zotero, norm_doi, norm_title, zotero_link
from .sources import zotero_attachment_for as src_mod_attachment
from .store import LAYER_KO, NEEDS_QUOTE, VERDICTS, Ledger
from .text import find_quote, load_profile, rank_passages, tokens, expand_query
from .text import locate_quote as text_locate

INSTRUCTIONS = """SourceAnchor는 문장 하나를 뒷받침하는 '원문 문장과 쪽'을 찾아 주고(찾은 문헌이 반대 결과면 반박으로 판정), 이해가 안 되는 문장에는 읽는 순서를 만들어 준다.

집필(근거 찾기) 1회: sa_find → (후보 구절을 읽고) sa_judge → (뒷받침 문헌을 Zotero MCP로 저장) sa_note → (원고에 넣은 문장) sa_finish.
공부 1회: sa_learn → (후보를 보고 순서를 정해) Zotero 저장 → sa_path → (이해한 내용 한두 문장) sa_finish.
공부 핵심 구절: 사용자가 알고 싶은 것을 공부 질문으로 나눠, 저장한 논문마다 sa_study_passages(질문으로 원문 구절 찾기) → sa_mark(글자 그대로의
핵심 구절 기록, 역할: 정의·식·그림·방법·결과·한계) → sa_highlight(Zotero PDF에 초록색 하이라이트, 그림은 영역 표시)를 부른다.
공부 노트와 한 장 요약: 핵심 구절을 바탕으로 공부 노트(작업 노트와 같은 폴더의 '공부 노트(키워드)_날짜_n.md')를 쓴 뒤,
그 내용으로 한 장 요약 인포그래픽 SVG를 그려 sa_summary_image로 넘기면 PNG가 되어 공부 노트에 들어간다. 그다음 sa_finish(file=공부 노트).
후보 목록 밖에서 찾아 Zotero에 저장한 논문도 citekey(또는 DOI)로 sa_path 단계·sa_study_passages·sa_mark에 바로 쓸 수 있다.
원고에서 인용이 필요한 문장 고르기: sa_scan. 고른 문장마다 집필 1회를 따로 돌린다.
국내 문헌: KISTI ScienceON MCP 같은 다른 검색 MCP로 찾은 논문은 sa_add(job_id, papers, source)로 같은 작업에 들여와 판정한다. 그 MCP가 준 값만 넘긴다.
연결: sa_note에 이 문장이 다루는 개념 1~3개(concepts)를 넘기면 근거 노트가 논문 노트(Papers/)·원고 노트(Manuscripts/)·개념 노트(Concepts/)로 이어진다.
원고에서 인용을 뺐으면 sa_withdraw로 산출을 취소한다(1회에서 빠진다). 노트 연결만 다시 만들 때는 sa_relink.
원문 확인: 근거 노트에는 인용문마다 앞뒤 문맥(원문 스크랩), 원문을 그 쪽으로 여는 링크, '원문에서 직접 확인함' 체크박스가 들어간다.
사용자가 체크하면 다음 호출 때 기록에 반영된다. Zotero PDF가 있으면 sa_highlight로 위치를 받아 Zotero MCP의 zotero_create_annotation으로
하이라이트하고, 돌려받은 키를 다시 sa_highlight에 넘긴다. AI의 판정을 사실로 단정하지 말고 사용자가 원문에서 확인하도록 안내한다.

역할 나누기: 검색어(영어 1~4개)는 Claude가 문장에서 핵심 주장을 뽑아 만든다. 한국어 문장이면 영어로 옮긴 문장(sentence_en)도 넘긴다.
판정은 Claude가 구절만 보고 한다: supports(뒷받침) · partial(일부) · related(관련 있으나 뒷받침 안 함) · contradicts(반박) · cannot_assess(판단 불가).
supports · partial · contradicts에는 구절에서 글자 그대로 옮긴 인용문이 꼭 있어야 하고, 서버는 원문에 없는 인용문을 거부한다.
근거 수준이 '초록만'이면 세부 수치·방법은 cannot_assess로 둔다. 뒷받침 문헌이 없으면 없다고 사용자에게 그대로 말한다.
수치나 결과를 지어내지 않는다. 사용자가 고르지 않은 문헌을 Zotero에 저장하지 않는다. 실제로 하지 않은 단계는 기록하지 않는다."""

logging.getLogger("httpx").setLevel(logging.WARNING)

mcp = MCPServer("sourceanchor_mcp", instructions=INSTRUCTIONS, version=__version__)

RO = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
RO_NET = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)
RW_NET = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)
RW = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)


def ctx() -> tuple[Config, Ledger, Zotero]:
    cfg = load_config()
    require_vault(cfg)
    fulltext.OCR.update(mode=str(cfg.raw.get("ocr", "auto")), langs=str(cfg.raw.get("ocr_langs", "eng+kor")))
    return cfg, Ledger(cfg), Zotero(cfg.zotero_base)


SRC_KEYS = ("origin", "attachment", "pdf_url", "ocr_pdf", "scanned")


def _locate(cfg: Config, zot: Zotero | None, c: dict, j: dict, force: bool = False) -> bool:
    """판정의 인용문이 원문 어디에 있는지(쪽, 원문 그대로의 문장, 앞뒤 문맥)와 원문 출처를 기록한다."""
    if not j.get("quote"):
        return False
    old = j.get("src") or {}
    need_att = bool(zot) and not old.get("attachment") and (
        old.get("origin", "").startswith("Zotero PDF") or (c.get("zotero_key") and not old.get("zotero_tried")))
    if j.get("loc") and old.get("origin") and not force and not need_att:
        return False
    t = fulltext.load(cfg.data_path, c.get("key", ""))
    if not t:
        return False
    j["loc"] = text_locate(j["quote"], t.get("pages", [])) or j.get("loc") or {}
    src = {k: t[k] for k in SRC_KEYS if t.get(k)}
    if zot and src.get("origin", "").startswith("Zotero PDF") and not src.get("attachment") and c.get("zotero_key"):
        name = src["origin"][len("Zotero PDF ("):].split(")")[0]
        att = src_mod_attachment(zot, c["zotero_key"], Path(name))
        if att:
            src["attachment"] = att
            t["attachment"] = att  # 캐시에도 적어 둔다
            cp = cfg.data_path / "texts" / f"{c['key']}.json"
            cp.write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    if zot and c.get("zotero_key") and not src.get("attachment"):
        _prefer_zotero_pdf(zot, c, j, src)
    j["src"] = src
    return True


def _prefer_zotero_pdf(zot: Zotero, c: dict, j: dict, src: dict) -> None:
    """공개 PDF·초록으로 판정했지만 그 뒤 Zotero에 PDF가 생긴 경우: Zotero PDF에서 인용문을 다시 찾아
    찾으면 그 PDF의 첨부 키와 쪽으로 바꾼다(하이라이트를 그 PDF에 긋기 위해). 못 찾으면 그대로 둔다."""
    try:
        paths = zot.pdf_paths(c["zotero_key"], c.get("citekey", ""))
    except (SourceError, RuntimeError, ValueError, AttributeError):
        return
    for path in paths:
        try:
            pages = fulltext.pdf_pages(path)
        except Exception:
            continue
        loc = text_locate(j["quote"], pages)
        if loc and all(s.get("page") for s in loc["segments"]):
            att = src_mod_attachment(zot, c["zotero_key"], path)
            if att:
                src.update(attachment=att, zotero_pdf=path.name)
                j["loc"] = loc
                s0 = loc["segments"][0]
                j["where"] = page_ref(s0.get("page"), s0.get("label"))
                return
    src["zotero_tried"] = store.now()


def _quote_items(job: dict) -> list[tuple[str, dict, dict]]:
    """(ID, 후보, 인용문 기록). 근거 찾기는 판정(P1…), 공부는 핵심 구절(M1…)."""
    if job["mode"] == "learn":
        return [(mid, job["candidates"].get(m["paper"]), m) for mid, m in (job.get("marks") or {}).items()]
    return [(pid, job["candidates"].get(pid), j) for pid, j in (job.get("judgments") or {}).items()]


def _locate_job(cfg: Config, zot: Zotero | None, job: dict, retry_zotero: bool = False) -> int:
    n = 0
    for _, c, j in _quote_items(job):
        if retry_zotero and j.get("src"):
            j["src"].pop("zotero_tried", None)
        if c and _locate(cfg, zot, c, j):
            n += 1
    return n


def _save(cfg: Config, led: Ledger) -> dict:
    """노트 사이 연결(논문·원고·개념 노트)을 기록에서 다시 만들고 기록을 저장한다."""
    r = graph.refresh(cfg, led)
    led.save()
    return r


def _clean_concepts(concepts: list[str]) -> list[str]:
    out: list[str] = []
    for c in concepts:
        c = " ".join(str(c).split())
        if c and c not in out:
            out.append(c)
    return out[:5]


def guarded(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except (ConfigError, SourceError, docs.DocError, FileNotFoundError, ValueError, KeyError) as e:
            msg = e.args[0] if isinstance(e, KeyError) and e.args else e
            return f"오류: {msg}"

    return wrapper


def _similar_job(led: Ledger, mode: str, sentence: str) -> dict | None:
    cutoff = dt.date.today() - dt.timedelta(days=14)
    for j in reversed(list(led.jobs.values())):
        if j["mode"] == mode and dt.date.fromisoformat(j["date"]) >= cutoff:
            if difflib.SequenceMatcher(None, j["sentence"], sentence).ratio() > 0.85:
                return j
    return None


def _new_job(led: Ledger, mode: str, sentence: str, **extra) -> dict:
    day = dt.date.today()
    jid = led.new_id(day)
    job = {"id": jid, "mode": mode, "date": day.isoformat(), "created_at": store.now(), "sentence": sentence.strip(),
           "queries": [], "candidates": {}, "judgments": {}, "stages": {}, "status": "open", "counted": False, **extra}
    led.jobs[jid] = job
    return job


def _local_added(item: dict) -> str:
    """Zotero의 dateAdded(UTC, 예: '2026-11-24T23:10:05Z')를 이 컴퓨터의 현지 시각 'YYYY-MM-DD HH:MM'으로."""
    raw = (item.get("data", {}).get("dateAdded") or "").strip()
    if not raw:
        return ""
    try:
        t = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw[:16].replace("T", " ")
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return t.astimezone().strftime("%Y-%m-%d %H:%M")


def _is_new(added: str, job: dict) -> bool | None:
    """이 작업을 시작한 뒤에 Zotero에 들어온 문헌이면 신규. 같은 날 앞 작업에서 저장한 문헌은 기존이다."""
    if not added:
        return None
    start = job.get("created_at") or (job["date"] + " 00:00")
    return added >= start


def _refresh_new_flags(zot: Zotero, job: dict) -> int:
    """이미 기록한 수집 단계의 신규·기존 표시를 다시 계산한다(예전 날짜 기준 판별을 바로잡는다)."""
    st = (job.get("stages") or {}).get("collect")
    if not st:
        return 0
    changed = 0
    for a in st["artifacts"]:
        if a.get("kind") != "zotero" or not a.get("ok"):
            continue
        try:
            it = zot.find(a.get("item") or a["ref"])
        except SourceError:
            continue
        if not it:
            continue
        added = _local_added(it)
        new = _is_new(added, job)
        if (a.get("added"), a.get("new")) != (added, new):
            a.update(added=added, new=new, item=it["key"])
            changed += 1
    return changed


def _zotero_artifacts(zot: Zotero, job: dict, citekeys: list[str]) -> tuple[list[dict], list[str]]:
    arts, msgs = [], []
    for ck in citekeys:
        ck = ck.strip()
        if not ck:
            continue
        try:
            it = zot.find(ck)
        except SourceError as e:
            arts.append({"kind": "zotero", "ref": ck, "label": ck, "ok": False})
            msgs.append(f"- ❌ {ck}: {e}")
            continue
        if not it:
            sug = zot.suggest(ck)
            arts.append({"kind": "zotero", "ref": ck, "label": ck, "ok": False})
            msgs.append(f"- ❌ {ck}: Zotero에 없습니다." + (f" 비슷한 키: {', '.join(sug)}" if sug else " Zotero MCP로 먼저 저장하세요."))
            continue
        p = zot.to_paper(it)
        matched = ""
        for pid, c in job["candidates"].items():
            if (p["doi"] and c.get("doi") == p["doi"]) or (norm_title(c.get("title", "")) == norm_title(p["title"]) and len(norm_title(p["title"])) > 15):
                c["zotero_key"], c["citekey"] = it["key"], p["citekey"]
                matched = pid
                break
        label = f"{store.cite_short(p)}"
        added = _local_added(it)
        arts.append({"kind": "zotero", "ref": p["citekey"] or it["key"], "label": label, "ok": True, "link": zotero_link(it["key"]),
                     "item": it["key"], "added": added, "new": _is_new(added, job)})
        msgs.append(f"- ✅ {p['citekey'] or it['key']} ({label})" + (f" ↔ {matched}" if matched else " (후보 목록에 없는 문헌)"))
    return arts, msgs


# ======================================================================
# 상태
# ======================================================================
@mcp.tool(name="sa_status", annotations=RO_NET)
@guarded
def sa_status() -> str:
    """설정과 검색 출처 연결 상태, 이번 주 사용 횟수를 보여 준다. 무언가 동작하지 않을 때 가장 먼저 부른다."""
    cfg = load_config()
    lines = ["## SourceAnchor 상태", f"- 버전 {__version__} · 설정 출처: `{cfg.source}`"]
    vault_ok = bool(cfg.raw.get("vault")) and cfg.vault_path.is_dir()
    lines.append(f"- Obsidian 볼트: `{cfg.raw.get('vault') or '(미설정)'}` {'✅' if vault_ok else '❌'} · 폴더 `{cfg.sa_dir}`")
    z = Zotero(cfg.zotero_base).ping()
    lines.append(f"- Zotero: {'✅ ' + str(z['items']) + '개 항목' if z['ok'] else '❌ ' + z.get('error', '')}")
    s2 = src.s2_status(cfg.s2_api_key)
    if s2.get("ok"):
        s2_txt = "✅"
    elif s2.get("code") == 403:
        s2_txt = "❌ 키가 거부됨(403). s2_api_key 값을 확인하세요."
    elif s2.get("code") == 429:
        s2_txt = ("⚠️ 키는 받아들여졌지만 지금 요청 한도 초과(429). 잠시 뒤 다시 확인하세요(키 한도는 초당 1회)." if cfg.s2_api_key
                  else "⚠️ 요청 한도 초과(429) — 키 없이는 공용 한도를 나눠 씁니다. 무료 키를 신청해 s2_api_key에 넣으세요.")
    else:
        s2_txt = f"❌ {s2}"
    lines.append(f"- Semantic Scholar: {s2_txt} · 키 {'있음' if cfg.s2_api_key else '없음'}")
    oa = src.oa_status(cfg.openalex_api_key)
    oa_txt = ("✅" + (" (키 없음: 같은 IP의 공용 일일 한도를 나눠 씀. openalex.org/settings/api에서 무료 키를 직접 받아 openalex_api_key에 넣으세요)" if oa.get("shared") else " (개인 키)")) if oa.get("ok") else f"❌ {oa}"
    lines.append(f"- OpenAlex: {oa_txt}")
    lines.append(f"- Unpaywall: {'✅ 이메일 설정됨' if cfg.unpaywall_email else '⚪ 미설정(공개 원문을 조금 덜 찾음)'}")
    ocr_mode = str(cfg.raw.get("ocr", "auto"))
    exe = fulltext.ocr_available()
    if ocr_mode == "off":
        ocr_txt = "⚪ 꺼짐(설정 ocr: off)"
    elif exe:
        ocr_txt = f"✅ OCRmyPDF 사용 가능 · 언어 {cfg.raw.get('ocr_langs', 'eng+kor')} (스캔 PDF에 글자층을 입혀 읽음)"
    else:
        ocr_txt = "⚪ OCRmyPDF 없음(선택). 스캔 PDF는 자동 대조하지 못하고 '직접 확인'으로 표시합니다."
    lines.append(f"- OCR: {ocr_txt}")
    try:
        prof = load_profile(cfg.field)
        lines.append(f"- 분야 프로필: `{cfg.field or '없음'}` ({prof['label']}) · 학술지 {len(prof['venues'])}개, 약어 {len(prof['synonyms'])}개")
    except ValueError as e:
        lines.append(f"- 분야 프로필: ❌ {e}")
    if vault_ok:
        led = Ledger(cfg)
        w = store.week_summary(cfg, led, store.week_monday(dt.date.today()))
        open_jobs = [j["id"] for j in led.jobs.values() if j["status"] == "open"]
        lines.append(f"- 기록: 작업 {len(led.jobs)}건 · 이번 주({w['monday']:%m/%d}~) 끝까지 수행 {w['counted']}회, 인정 {w['recognized']}/{w['cap']}회")
        if open_jobs:
            lines.append(f"- 끝내지 않은 작업: {', '.join(open_jobs[-8:])}")
    return "\n".join(lines)


# ======================================================================
# 집필 모드
# ======================================================================
def _render_candidates(job: dict, pids: list[str], passages: dict[str, list[dict]]) -> list[str]:
    out = []
    for pid in pids:
        p = job["candidates"][pid]
        lvl = LEVEL_KO.get(p.get("level", ""), "")
        out += ["", f"### {pid} · {store.paper_line(p)}", f"근거 수준: **{lvl}**" + (f" ({p['origin']})" if p.get("origin") and lvl == "전문" else "")]
        ps = passages.get(pid) or []
        if not ps:
            out.append("- (구절 없음: 원문·발췌·초록을 얻지 못했습니다)")
        for x in ps:
            out.append(f"> [{page_ref(x.get('page'), x.get('label'))}] {x['text'][:700]}")
    return out


@mcp.tool(name="sa_find", annotations=RW_NET)
@guarded
def sa_find(
    sentence: Annotated[str, Field(description="근거를 찾을 원고 문장 그대로(한국어 가능).", min_length=8)],
    queries: Annotated[list[str], Field(description="Claude가 문장의 핵심 주장에서 만든 영어 검색어 1~4개. 약어와 풀어 쓴 말을 섞는다. 예: ['GPS user range accuracy overbounding validation', 'URA SISRE ground users ARAIM']", min_length=1, max_length=4)],
    sentence_en: Annotated[str, Field(description="문장이 한국어면 영어로 옮긴 문장. 구절 순위에 쓴다.")] = "",
    manuscript: Annotated[str, Field(description="원고 이름. 예: 'JANT 2026 위성별 SISRE'")] = "",
    target: Annotated[str, Field(description="원고 안 위치. 예: 'Ⅰ장 셋째 문단'")] = "",
    year_from: Annotated[int | None, Field(description="이 연도 이후만")] = None,
    year_to: Annotated[int | None, Field(description="이 연도 이전만")] = None,
    max_papers: Annotated[int, Field(description="원문까지 확인할 상위 논문 수", ge=1, le=15)] = 8,
    job_id: Annotated[str, Field(description="같은 문장으로 이미 만든 작업에 검색을 더할 때 그 작업 ID. 비우면 새 작업.")] = "",
    force_new: Annotated[bool, Field(description="비슷한 문장의 작업이 있어도 새로 만든다. 같은 작업을 쪼개는 용도로 쓰지 않는다.")] = False,
) -> str:
    """문장 하나의 근거 후보를 찾는다: 내 Zotero → Semantic Scholar(논문·본문 발췌) → OpenAlex를 검색해 합치고,
    상위 논문의 원문(Zotero PDF → 공개 PDF → 발췌 → 초록)을 확보한 뒤 문장과 가장 가까운 구절을 쪽 번호와 함께 보여 준다.

    결과의 구절을 읽고 sa_judge로 논문마다 판정을 기록한다. 이 호출이 워크플로우의 '검색' 단계다.
    """
    cfg, led, zot = ctx()
    prof = load_profile(cfg.field)
    if job_id.strip():
        job = led.get(job_id)
        if job["mode"] != "find":
            return f"오류: {job['id']}는 공부 작업입니다. sa_learn을 쓰세요."
    else:
        dup = _similar_job(led, "find", sentence)
        if dup and not force_new:
            return (f"⚠️ 비슷한 문장의 작업이 이미 있습니다: **{dup['id']}** ({dup['date']}) “{dup['sentence'][:60]}”\n"
                    f"같은 문장이면 sa_find(job_id='{dup['id']}', queries=[…])로 검색을 더하세요. 다른 문장이면 force_new=true로 다시 부르세요.")
        job = _new_job(led, "find", sentence, manuscript=manuscript.strip(), target=target.strip())
    pool, report = search.gather(cfg, zot, queries, year_from, year_to)
    known = {(c.get("doi") or norm_title(c.get("title", ""))) for c in job["candidates"].values()}
    ranked = sorted(pool.items, key=lambda p: -search.score(p, prof["venues"], year_from, year_to))
    ranked = [p for p in ranked if search.score(p, prof["venues"], year_from, year_to) > 0 and (p.get("doi") or norm_title(p.get("title", ""))) not in known][:max_papers]
    qwords = search.query_words(cfg, f"{sentence} {sentence_en}", queries, prof["synonyms"])
    search.acquire_all(cfg, zot, ranked, qwords, k=2)
    start = len(job["candidates"])
    pids, passages = [], {}
    for i, p in enumerate(ranked, start=start + 1):
        pid = f"P{i}"
        job["candidates"][pid] = search.strip_for_ledger(p)
        passages[pid] = p.get("passages") or []
        pids.append(pid)
    job["queries"] = list(dict.fromkeys(job["queries"] + [q.strip() for q in queries]))
    if sentence_en:
        job["sentence_en"] = sentence_en.strip()
    levels = [job["candidates"][x].get("level") for x in pids]
    full = levels.count("fulltext")
    store.set_stage(job, "search", f"{search.report_short(report)} → 상위 {len(job['candidates'])}편(전문 {sum(1 for c in job['candidates'].values() if c.get('level') == 'fulltext')}편)",
                    [{"kind": "query", "ref": q, "label": f'"{q}"', "ok": None} for q in job["queries"]])
    store.write_job_note(cfg, job)
    _save(cfg, led)
    head = [
        f"## {job['id']} · 근거 후보 {len(pids)}편" + (" (추가 검색)" if start else ""),
        f"문장: “{job['sentence']}”",
        f"검색: {search.report_long(report)} → 합쳐 {len(pool.items)}편 중 상위 {len(pids)}편 원문 확인 (전문 {full} · 발췌 {levels.count('snippet')} · 초록만 {levels.count('abstract')} · 없음 {levels.count('none')})",
    ]
    if not pids:
        head.append("\n후보를 찾지 못했습니다. 검색어를 바꾸어 sa_find(job_id=…)로 다시 찾거나, 문장이 너무 구체적인지 확인하세요.")
    body = _render_candidates(job, pids, passages)
    tail = [
        "",
        "---",
        f"다음: 구절만 보고 논문마다 판정해 sa_judge(job_id='{job['id']}', judgments=[{{paper:'P1', verdict:'supports|partial|related|contradicts|cannot_assess', quote:'구절에서 글자 그대로', reason:'한 줄'}}, …])를 부르세요.",
        "구절이 부족한 논문은 sa_passages로 더 볼 수 있습니다. 초록만 있는 논문은 세부 내용을 cannot_assess로 둡니다.",
    ]
    return "\n".join(head + body + tail)


@mcp.tool(name="sa_passages", annotations=RO)
@guarded
def sa_passages(
    job_id: Annotated[str, Field(description="작업 ID")],
    paper: Annotated[str, Field(description="후보 ID. 예: 'P3'")],
    queries: Annotated[list[str], Field(description="이번에 찾을 말(영어). 비우면 작업의 검색어")] = [],
    k: Annotated[int, Field(ge=1, le=10)] = 5,
) -> str:
    """후보 논문 하나의 원문에서 구절을 더 찾는다. 이미 확보한 원문(캐시)만 쓴다."""
    cfg, led, _ = ctx()
    job = led.get(job_id)
    c = job["candidates"].get(paper.strip().upper())
    if not c:
        return f"오류: {job_id}에 후보 '{paper}'가 없습니다. 있는 후보: {', '.join(job['candidates'])}"
    t = fulltext.load(cfg.data_path, c.get("key", ""))
    if not t or not t["pages"]:
        return f"{paper}: 확보한 원문이 없습니다(근거 수준: {LEVEL_KO.get(c.get('level', ''), '-')})."
    prof = load_profile(cfg.field)
    words = expand_query(tokens(" ".join(queries or job["queries"]) + " " + job["sentence"] + " " + job.get("sentence_en", "")), prof["synonyms"])
    ps = rank_passages(t["pages"], words, k)
    lines = [f"## {job['id']} · {paper} · {store.paper_line(c)}", f"근거 수준: {LEVEL_KO.get(t['level'], '')} ({t['origin']})"]
    for x in ps:
        lines.append(f"\n> [{page_ref(x.get('page'), x.get('label'))}] {x['text'][:900]}")
    if not ps:
        lines.append("검색어와 맞는 구절이 없습니다.")
    return "\n".join(lines)


class ExtPaper(BaseModel):
    title: str = Field(description="논문 제목(원문 그대로, 한국어 가능)")
    doi: str = Field(default="", description="DOI. 있으면 꼭 넣는다(Zotero 연결, 공개 원문 찾기에 쓴다)")
    authors: list[str] = Field(default=[], description="저자 이름 목록")
    year: int | None = Field(default=None, description="발행 연도")
    venue: str = Field(default="", description="학술지·학회 이름")
    abstract: str = Field(default="", description="그 MCP가 준 초록 원문 그대로. 요약하거나 고쳐 쓰지 않는다")
    pdf_url: str = Field(default="", description="그 MCP가 준 원문(PDF) 주소")
    source_id: str = Field(default="", description="그 출처의 논문 번호. 예: KISTI ScienceON의 CN 'JAKO201433150758892'")


def _ext_to_paper(e: ExtPaper) -> dict:
    urls = [e.pdf_url.strip()] if e.pdf_url.strip() else []
    sid = e.source_id.strip()
    if sid.upper().startswith("JAKO"):  # KISTI CN → KoreaScience 원문 PDF
        urls.append(f"https://koreascience.kr/article/{sid}.pdf")
    return {
        "doi": norm_doi(e.doi), "title": e.title.strip(), "authors": [a.strip() for a in e.authors if a.strip()],
        "year": e.year, "venue": e.venue.strip(), "abstract": e.abstract.strip(), "citations": None, "type": "",
        "pdf_urls": urls, "snippets": [], "source_id": sid,
    }


@mcp.tool(name="sa_add", annotations=RW_NET)
@guarded
def sa_add(
    papers: Annotated[list[ExtPaper], Field(description="다른 검색 MCP(KISTI ScienceON, PubMed, Scite 등)가 돌려준 논문. 그 MCP의 결과에 있는 값만 넣는다", min_length=1, max_length=15)],
    source: Annotated[str, Field(description="결과를 준 출처 이름. 예: 'KISTI ScienceON'", min_length=2)],
    job_id: Annotated[str, Field(description="논문을 더할 근거 찾기 작업 ID. 비우면 sentence로 새 작업을 만든다")] = "",
    sentence: Annotated[str, Field(description="새 작업일 때 근거를 찾을 원고 문장")] = "",
    sentence_en: Annotated[str, Field(description="새 작업이고 문장이 한국어일 때 영어 번역")] = "",
    queries: Annotated[list[str], Field(description="그 MCP에서 실제로 쓴 검색어(기록용). 예: ['GPS 방송궤도력 SISRE']")] = [],
    enrich: Annotated[bool, Field(description="DOI가 있으면 OpenAlex에서 공개 원문 주소·피인용 수를 더 찾는다")] = True,
) -> str:
    """다른 검색 MCP가 찾은 논문을 근거 찾기 작업의 후보로 들여온다. 이후는 sa_find와 같다:
    원문(Zotero PDF → 공개 PDF → 초록)을 확보하고 문장과 가까운 구절을 쪽 번호와 함께 보여 주며, sa_judge로 판정한다.

    국내 문헌은 KISTI ScienceON MCP로 국문 검색어를 써서 찾고, 결과의 제목·저자·연도·학술지·DOI·초록·CN을 그대로 넘긴다.
    이 호출은 해당 작업의 '검색' 단계에 출처와 검색어를 더해 기록한다.
    """
    cfg, led, zot = ctx()
    prof = load_profile(cfg.field)
    if job_id.strip():
        job = led.get(job_id)
        if job["mode"] != "find":
            return f"오류: {job['id']}는 공부 작업입니다. sa_add는 근거 찾기 작업에만 씁니다."
    else:
        if len(sentence.strip()) < 8:
            return "오류: 새 작업을 만들려면 sentence(원고 문장)가 필요합니다. 기존 작업에 더하려면 job_id를 주세요."
        dup = _similar_job(led, "find", sentence)
        if dup:
            return f"⚠️ 비슷한 문장의 작업이 이미 있습니다: **{dup['id']}**. sa_add(job_id='{dup['id']}', …)로 그 작업에 더하세요."
        job = _new_job(led, "find", sentence)
        if sentence_en.strip():
            job["sentence_en"] = sentence_en.strip()
    # DOI와 제목 둘 다로 이미 있는 후보를 거른다(한쪽에만 DOI가 있어도 같은 논문으로 본다)
    known = {k for c in job["candidates"].values() for k in (c.get("doi"), norm_title(c.get("title", ""))) if k}
    new, skipped = [], 0
    for e in papers:
        p = _ext_to_paper(e)
        keys = {k for k in (p["doi"], norm_title(p["title"])) if k}
        if not p["title"] or keys & known:
            skipped += 1
            continue
        known |= keys
        if enrich and p["doi"]:
            try:
                w = src.oa_work(p["doi"], cfg.openalex_api_key)
            except SourceError:
                w = None
            if w:
                p["pdf_urls"] = list(dict.fromkeys(p["pdf_urls"] + w.get("pdf_urls", [])))
                p["citations"] = w.get("citations")
                p["openalex_id"] = w.get("openalex_id", "")
                p["abstract"] = p["abstract"] or w.get("abstract", "")
                p["venue"] = p["venue"] or w.get("venue", "")
                p["year"] = p["year"] or w.get("year")
        p["hits"] = {source: len(new)}
        new.append(p)
    try:
        dmap, tmap = zot.by_doi(), zot.by_title()
        for p in new:
            it = (dmap.get(p["doi"]) if p["doi"] else None) or tmap.get(norm_title(p["title"]))
            if it:
                p["zotero_key"], p["citekey"] = it["key"], Zotero.citekey_of(it)
    except SourceError:
        pass
    qwords = search.query_words(cfg, f"{job['sentence']} {job.get('sentence_en', '')}", job["queries"] + list(queries), prof["synonyms"])
    search.acquire_all(cfg, zot, new, qwords, k=2)
    start = len(job["candidates"])
    pids, passages = [], {}
    for i, p in enumerate(new, start=start + 1):
        pid = f"P{i}"
        job["candidates"][pid] = {**search.strip_for_ledger(p), "source": source}
        if p.get("source_id"):
            job["candidates"][pid]["source_id"] = p["source_id"]
        passages[pid] = p.get("passages") or []
        pids.append(pid)
    job["queries"] = list(dict.fromkeys(job["queries"] + [q.strip() for q in queries if q.strip()]))
    prev = job["stages"].get("search", {}).get("summary", "")
    add = f"{source} {len(pids)}편"
    full = sum(1 for c in job["candidates"].values() if c.get("level") == "fulltext")
    summary = (prev.split(" → ")[0] + f" + {add}" if prev else add) + f" → 후보 {len(job['candidates'])}편(전문 {full}편)"
    arts = [{"kind": "query", "ref": f"{source}:{q}", "label": f'{source} "{q}"', "ok": None} for q in queries if q.strip()] or [{"kind": "query", "ref": f"{source}:{len(pids)}", "label": add, "ok": None}]
    store.set_stage(job, "search", summary, arts)
    store.write_job_note(cfg, job)
    _save(cfg, led)
    levels = [job["candidates"][x].get("level") for x in pids]
    head = [
        f"## {job['id']} · {source}에서 후보 {len(pids)}편 추가" + (f" (중복 {skipped}편 제외)" if skipped else ""),
        f"문장: “{job['sentence']}”",
        f"원문 확인: 전문 {levels.count('fulltext')} · 초록만 {levels.count('abstract')} · 없음 {levels.count('none')}",
    ]
    tail = ["", "---", f"다음: 구절만 보고 판정해 sa_judge(job_id='{job['id']}', judgments=[…])를 부르세요. 국문 원문은 국문 문장을 글자 그대로 인용합니다."]
    return "\n".join(head + _render_candidates(job, pids, passages) + tail)


class Judgment(BaseModel):
    paper: str = Field(description="후보 ID. 예: 'P1'")
    verdict: Literal["supports", "partial", "related", "contradicts", "cannot_assess"] = Field(description="supports 뒷받침 · partial 일부 · related 관련 있으나 뒷받침 안 함 · contradicts 반박 · cannot_assess 판단 불가")
    quote: str = Field(default="", description="판정의 근거가 된 구절을 글자 그대로. supports·partial·contradicts는 필수. 중간을 줄이려면 … 사용")
    reason: str = Field(default="", description="판정 이유 한 줄. 예: '정의는 맞으나 LEO 사용자는 다루지 않음'")


@mcp.tool(name="sa_judge", annotations=RW)
@guarded
def sa_judge(
    job_id: Annotated[str, Field(description="작업 ID")],
    judgments: Annotated[list[Judgment], Field(description="논문마다 판정 하나", min_length=1)],
) -> str:
    """Claude가 구절을 보고 내린 판정을 기록한다. 인용문이 확보한 원문에 글자 그대로 있는지 확인하고, 없으면 그 판정을 거부한다.

    같은 논문을 다시 판정하면 새 판정으로 바뀐다.
    """
    cfg, led, _ = ctx()
    job = led.get(job_id)
    if job["mode"] != "find":
        return "오류: 공부 작업에는 판정을 기록하지 않습니다. sa_path를 쓰세요."
    ok_lines, bad_lines = [], []
    for jd in judgments:
        pid = jd.paper.strip().upper()
        c = job["candidates"].get(pid)
        if not c:
            bad_lines.append(f"- ❌ {pid}: 이 작업에 없는 후보입니다.")
            continue
        quote = jd.quote.strip().strip('"“”')
        if jd.verdict in NEEDS_QUOTE and not quote:
            bad_lines.append(f"- ❌ {pid}: '{VERDICTS[jd.verdict][1]}' 판정에는 인용문이 필요합니다.")
            continue
        where, level = "", c.get("level", "")
        if quote:
            t = fulltext.load(cfg.data_path, c.get("key", "")) or {"pages": [], "level": "none"}
            res = find_quote(quote, t["pages"])
            if not res["found"]:
                bad_lines.append(f"- ❌ {pid}: {res['reason']} 인용문: “{quote[:80]}…”")
                continue
            level = t["level"]
            where = page_ref(res.get("page"), res.get("label"))
        old = job["judgments"].get(pid) or {}
        job["judgments"][pid] = {"verdict": jd.verdict, "quote": quote, "reason": jd.reason.strip(), "level": level, "where": where, "at": store.now()}
        if quote and old.get("quote") == quote:  # 같은 인용문이면 사용자 확인·하이라이트는 유지
            for k in ("checked", "checked_at", "highlights"):
                if old.get(k):
                    job["judgments"][pid][k] = old[k]
        _locate(cfg, None, c, job["judgments"][pid], force=True)
        icon, ko = VERDICTS[jd.verdict]
        warn = " · ⚠️ 초록만 보고 내린 판정" if level == "abstract" and jd.verdict in ("supports", "contradicts") else ""
        ok_lines.append(f"- {icon} {pid} {ko} · {store.cite_short(c)}" + (f" · {LEVEL_KO.get(level, '')} {where}" if where else "") + warn)
    store.write_job_note(cfg, job)
    _save(cfg, led)
    counts = store.verdict_counts(job)
    lines = [f"## {job['id']} · 판정 기록", *ok_lines]
    if bad_lines:
        lines += ["", "거부된 판정:", *bad_lines]
    lines += ["", "현재: " + (" · ".join(f"{VERDICTS[v][0]} {VERDICTS[v][1]} {n}" for v, n in counts.items()) or "판정 없음")]
    sup = [pid for pid, j in job["judgments"].items() if j["verdict"] in ("supports", "partial")]
    if counts.get("contradicts"):
        lines.append("⛔ 반박하는 문헌이 있습니다. 문장을 그대로 둘지, 반대 결과를 함께 쓸지 사용자가 정해야 합니다.")
    if not sup:
        lines.append("뒷받침하는 문헌을 찾지 못했습니다. 문장이 너무 강하거나 구체적일 수 있습니다. 문장을 고치거나 다른 검색어로 sa_find(job_id=…)를 다시 부르세요.")
    else:
        lines.append(f"다음: 사용자가 고른 문헌({', '.join(sup)} 중)을 Zotero MCP로 저장하고 sa_note(job_id='{job['id']}', citekeys=[…])를 부르세요.")
    return "\n".join(lines)


@mcp.tool(name="sa_note", annotations=RW)
@guarded
def sa_note(
    job_id: Annotated[str, Field(description="근거 찾기 작업 ID")],
    citekeys: Annotated[list[str], Field(description="사용자가 골라 Zotero에 저장한 문헌의 citekey(또는 DOI). 비우면 수집 단계 없이 노트만 쓴다")] = [],
    concepts: Annotated[list[str], Field(description="이 문장이 다루는 개념 1~3개(Claude가 문장에서 고른 짧은 이름, 예: ['LEO 정밀궤도결정', '무결성 감시']). 같은 개념은 늘 같은 이름으로 쓴다. 개념 노트(Concepts/)로 이어진다")] = [],
) -> str:
    """Zotero 저장을 확인하고(수집 단계) Obsidian 근거 노트를 쓴다(정리 단계). 노트에는 판정, 원문 인용문과 쪽, Zotero 링크가 들어가고,
    논문 노트(Papers/) · 원고 노트(Manuscripts/) · 개념 노트(Concepts/)로 이어진다."""
    cfg, led, zot = ctx()
    job = led.get(job_id)
    if job["mode"] != "find":
        return "오류: 공부 작업은 sa_path로 정리합니다."
    if not job["judgments"]:
        return "오류: 아직 판정이 없습니다. sa_judge를 먼저 부르세요."
    if concepts:
        job["concepts"] = _clean_concepts(concepts)
    _locate_job(cfg, zot, job)
    lines = [f"## {job['id']} · 정리"]
    if citekeys:
        arts, msgs = _zotero_artifacts(zot, job, citekeys)
        good = [a for a in arts if a["ok"]]
        store.set_stage(job, "collect", f"Zotero {len(good)}편 확인", arts, replace=True)
        lines += ["Zotero 확인:", *msgs]
    path = store.write_job_note(cfg, job)
    c = store.verdict_counts(job)
    store.set_stage(job, "note", f"근거 판정 {len(job['judgments'])}편(뒷받침 {c.get('supports', 0)}·일부 {c.get('partial', 0)}·반박 {c.get('contradicts', 0)})",
                    [{"kind": "note", "ref": store.rel(cfg, path), "label": path.stem, "ok": True}])
    path = store.write_job_note(cfg, job)
    r = _save(cfg, led)
    lines.append(f"근거 노트: [[{path.stem}]] (`{store.rel(cfg, path)}`)")
    lines.append(graph.summary_line(cfg, r) + (" · 개념: " + ", ".join(job["concepts"]) if job.get("concepts") else ""))
    if not job.get("concepts"):
        lines.append("💡 concepts(이 문장의 개념 1~3개)를 넘기면 개념 노트로도 이어집니다.")
    ck, tot = store.check_count(job)
    lines.append(f"원문 스크랩: 인용문 {tot}개의 앞뒤 문맥과 원문 여는 링크를 노트에 넣었습니다. 사용자가 원문과 대조한 뒤 체크박스에 표시합니다(현재 {ck}/{tot}).")
    lines.append(f"(선택) Zotero PDF에 인용문 하이라이트: sa_highlight(job_id='{job['id']}')로 하이라이트할 위치를 받으세요.")
    if not citekeys:
        lines.append("⚠️ Zotero 수집을 기록하지 않았습니다. 저장한 문헌이 있으면 citekeys와 함께 다시 부르세요(수집 단계가 없으면 1회로 인정되지 않습니다).")
    lines.append(f"다음: 원고에 넣은 문장(인용 번호 포함)을 sa_finish(job_id='{job['id']}', output='…')로 기록하세요.")
    return "\n".join(lines)


# ======================================================================
# 공부 모드
# ======================================================================
def _concept_match(concept: str, p: dict) -> bool:
    need = set(tokens(concept))
    have = set(tokens((p.get("title") or "") + " " + (p.get("abstract") or "")))
    return bool(need) and need <= have


@mcp.tool(name="sa_learn", annotations=RW_NET)
@guarded
def sa_learn(
    sentence: Annotated[str, Field(description="이해가 안 되는 문장 그대로", min_length=8)],
    concepts: Annotated[list[str], Field(description="Claude가 문장에서 뽑은 모르는 개념 1~3개(영어). 예: ['Gaussian overbounding', 'tail probability']", min_length=1, max_length=3)],
    reading: Annotated[str, Field(description="지금 읽는 논문의 DOI 또는 Zotero citekey. 주면 그 논문의 참고문헌에서 먼저 찾는다")] = "",
    page: Annotated[str, Field(description="읽던 쪽. 예: 'p. 5'")] = "",
    recent_years: Annotated[int, Field(description="최신 연구로 볼 기간(년)", ge=1, le=10)] = 3,
    per_layer: Annotated[int, Field(description="층마다 후보 수", ge=1, le=6)] = 3,
    context: Annotated[str, Field(description="분야 단서(영어 1~3단어). 개념과 함께 검색해 다른 분야 결과를 거른다. 비우면 분야 프로필의 값. 예: 'GNSS integrity'")] = "",
    force_new: Annotated[bool, Field(description="비슷한 문장의 공부 작업이 있어도 새로 만든다")] = False,
    keyword: Annotated[str, Field(description="작업 노트·공부 노트 제목 '작업 노트(키워드)_날짜_n'·'공부 노트(키워드)_날짜_n'에 넣을 짧은 키워드. 예: 'T-RAIM'. 비우면 가장 짧은 개념")] = "",
) -> str:
    """이해가 안 되는 문장의 개념마다 네 층으로 읽을거리를 찾는다:
    ① 읽는 논문이 그 개념에 인용한 문헌 ② 입문(리뷰·튜토리얼) ③ 원전 후보(많이 인용됐거나 일찍 나온 문헌) ④ 최신 연구(원전 후보를 인용한 최근 논문).
    개념은 따옴표로 묶어 구절 그대로 검색하고, 분야 단서(context)를 함께 넣는다.

    후보를 보고 순서를 정해 sa_path로 기록한다. 이 호출이 '검색' 단계다. OpenAlex를 쓴다.
    """
    cfg, led, zot = ctx()
    dup = _similar_job(led, "learn", sentence)
    if dup and not force_new:
        return f"⚠️ 비슷한 문장의 공부 작업이 이미 있습니다: **{dup['id']}** “{dup['sentence'][:60]}”. 그 작업을 이어 쓰거나, 다른 문장이면 force_new=true로 다시 부르세요."
    key = cfg.openalex_api_key
    job = _new_job(led, "learn", sentence, concepts=[c.strip() for c in concepts])
    if keyword.strip():
        job["keyword"] = keyword.strip()
    job["queries"] = list(job["concepts"])
    notes = []
    refs: list[dict] = []
    if reading.strip():
        doi, label = "", reading.strip()
        if "10." in reading:
            doi = norm_doi(reading)
        else:
            try:
                it = zot.find(reading)
            except SourceError:
                it = None
            if it:
                doi, label = norm_doi(it["data"].get("DOI", "")), f"{store.cite_short(zot.to_paper(it))} · {it['data'].get('title', '')[:60]}"
        if doi:
            w = src.oa_work(doi, key)
            if w:
                label = f"{store.cite_short(w)} · {w['title'][:60]}"
                ids = w.get("referenced_works") or []
                for i in range(0, len(ids), 50):
                    refs += src.oa_filter([f"ids.openalex:{'|'.join(ids[i:i + 50])}"], key, limit=50)
                notes.append(f"읽는 논문의 참고문헌 {len(refs)}편을 OpenAlex에서 읽었습니다.")
            else:
                notes.append("읽는 논문을 OpenAlex에서 찾지 못해 참고문헌 층은 건너뜁니다.")
        else:
            notes.append("읽는 논문의 DOI를 알 수 없어 참고문헌 층은 건너뜁니다.")
        job["reading"] = {"ref": reading.strip(), "label": label, "page": page.strip()}
    ctx_terms = context.strip() or load_profile(cfg.field).get("context", "")
    y0 = search.this_year() - recent_years
    dmap = {}
    try:
        dmap = zot.by_doi()
    except SourceError:
        pass
    seen: set[str] = set()
    out = [f"## {job['id']} · 공부 후보", f"문장: “{job['sentence']}”", *notes]
    total = 0
    for ci, concept in enumerate(job["concepts"], start=1):
        layers: dict[str, list[dict]] = {}
        layers["reading"] = sorted([p for p in refs if _concept_match(concept, p)], key=lambda p: -(p.get("citations") or 0))[:per_layer]
        q = f'"{concept}"' + (f" {ctx_terms}" if ctx_terms else "")
        intro = src.oa_search(q, key, per_layer, ["type:review"])
        if not intro:
            pool = src.oa_search(f'"{concept}"', key, 25)
            intro = [p for p in pool if any(w in (p.get("title") or "").lower() for w in ("tutorial", "overview", "introduction", "review", "survey", "primer"))]
        layers["intro"] = intro[:per_layer]
        cited = src.oa_search(q, key, 25, sort="cited_by_count:desc")
        early = src.oa_search(q, key, 15, sort="publication_year:asc")
        cand = {(p.get("doi") or norm_title(p.get("title", ""))): p for p in cited + early}
        ranked = sorted(cand.values(), key=lambda p: -(p.get("citations") or 0))[: per_layer * 3]
        titled = [p for p in ranked if _concept_match(concept, {"title": p.get("title")})]
        layers["origin"] = sorted((titled + [p for p in ranked if p not in titled])[:per_layer], key=lambda p: p.get("year") or 9999)
        rf = [f"from_publication_date:{y0}-01-01"]
        recent = []
        if layers["origin"] and layers["origin"][0].get("openalex_id"):
            recent = src.oa_search(q, key, per_layer, rf + [f"cites:{layers['origin'][0]['openalex_id']}"])
        if len(recent) < per_layer:
            more = src.oa_search(q, key, per_layer * 2, rf)
            have = {(p.get("doi") or norm_title(p.get("title", ""))) for p in recent}
            recent += [p for p in more if (p.get("doi") or norm_title(p.get("title", ""))) not in have]
        layers["recent"] = recent[:per_layer]
        out += ["", f"### C{ci} · {concept}"]
        letters = {"reading": "R", "intro": "I", "origin": "O", "recent": "N"}
        for layer in ("reading", "intro", "origin", "recent"):
            items = [p for p in layers[layer] if (p.get("doi") or norm_title(p.get("title", ""))) not in seen]
            if layer == "reading" and not reading.strip():
                continue
            out.append(f"**{LAYER_KO[layer]}**" + ("" if items else " — 찾지 못함"))
            for n, p in enumerate(items, start=1):
                seen.add(p.get("doi") or norm_title(p.get("title", "")))
                it = dmap.get(p.get("doi")) if p.get("doi") else None
                if it:
                    p["zotero_key"], p["citekey"] = it["key"], Zotero.citekey_of(it)
                pid = f"C{ci}-{letters[layer]}{n}"
                job["candidates"][pid] = {**search.strip_for_ledger(p), "concept": concept, "layer": layer}
                ab = (p.get("abstract") or "")[:220]
                oa = " · 공개 원문 있음" if p.get("pdf_urls") else ""
                cit = f" · 피인용 {p['citations']}" if p.get("citations") is not None else ""
                out.append(f"- **{pid}** · {store.paper_line(p)}{cit}{oa}" + (f"\n    - {ab}…" if ab else ""))
                total += 1
    store.set_stage(job, "search", f"OpenAlex 층별 검색: 개념 {len(job['concepts'])}개 → 후보 {total}편",
                    [{"kind": "query", "ref": c, "label": f'"{c}"', "ok": None} for c in job["concepts"]]
                    + ([{"kind": "query", "ref": job["reading"]["ref"], "label": "읽던 논문 " + job["reading"]["label"][:30], "ok": None}] if job.get("reading") else []))
    store.write_job_note(cfg, job)
    _save(cfg, led)
    out += ["", "---", f"다음: 사용자와 함께 읽을 순서를 정하고, 고른 문헌을 Zotero MCP로 저장한 뒤 sa_path(job_id='{job['id']}', steps=[{{id:'C1-I1', read:'2절', why:'개념 정의'}}, …], citekeys=[…])를 부르세요.",
            "초록만 보고 이 개념을 설명하지 말고, 사용자가 읽을 문헌과 부분을 고르게 돕습니다."]
    return "\n".join(out)


def _learn_paper(job: dict, zot: Zotero, ref: str) -> tuple[str, str]:
    """공부 작업의 후보 ID를 돌려준다. ref가 후보 ID면 그대로, citekey·DOI·Zotero 키면 Zotero에서 찾아
    같은 논문 후보가 있으면 그 ID, 없으면 '추가로 찾은 문헌'(X1, X2, …)으로 등록한다. (ID, 오류 문구)."""
    r = ref.strip()
    if r.upper() in job["candidates"]:
        return r.upper(), ""
    try:
        it = zot.find(r)
    except SourceError as e:
        return "", f"{r}: {e}"
    if not it:
        return "", f"{r}: 후보 ID도 아니고 Zotero에도 없습니다. 있는 후보: {', '.join(job['candidates'])}"
    p = zot.to_paper(it)
    for pid, c in job["candidates"].items():
        if (p["doi"] and c.get("doi") == p["doi"]) or (norm_title(c.get("title", "")) == norm_title(p["title"]) and len(norm_title(p["title"])) > 15):
            c["zotero_key"], c["citekey"] = it["key"], p["citekey"]
            return pid, ""
    n = 1 + max([int(k[1:]) for k in job["candidates"] if k.startswith("X") and k[1:].isdigit()], default=0)
    pid = f"X{n}"
    job["candidates"][pid] = {**search.strip_for_ledger(p), "layer": "added", "concept": ""}
    return pid, ""


class Step(BaseModel):
    id: str = Field(description="sa_learn이 준 후보 ID(예: 'C1-I1'), 또는 후보 목록 밖에서 찾아 Zotero에 저장한 문헌의 citekey·DOI")
    read: str = Field(default="", description="읽을 부분. 예: '2절 정의', 'pp. 3-5'")
    why: str = Field(default="", description="이 순서에 둔 이유 한 줄")


@mcp.tool(name="sa_path", annotations=RW)
@guarded
def sa_path(
    job_id: Annotated[str, Field(description="공부 작업 ID")],
    steps: Annotated[list[Step], Field(description="읽는 순서대로", min_length=1)],
    citekeys: Annotated[list[str], Field(description="Zotero에 저장한 문헌의 citekey(또는 DOI)")] = [],
) -> str:
    """읽기 순서를 기록하고(정리 단계) Zotero 저장을 확인한다(수집 단계). 작업 노트와 개념 노트(Concepts/)를 쓴다."""
    cfg, led, zot = ctx()
    job = led.get(job_id)
    if job["mode"] != "learn":
        return "오류: 근거 찾기 작업은 sa_note로 정리합니다."
    ids, bad = [], []
    for s in steps:
        pid, err = _learn_paper(job, zot, s.id)
        (bad.append(err) if err else ids.append(pid))
    if bad:
        return "오류: 단계로 쓸 수 없는 문헌:\n" + "\n".join(f"- {b}" for b in bad)
    job["path"] = [{"id": pid, "read": s.read.strip(), "why": s.why.strip()} for pid, s in zip(ids, steps)]
    lines = [f"## {job['id']} · 읽기 순서 {len(steps)}편"]
    if citekeys:
        arts, msgs = _zotero_artifacts(zot, job, citekeys)
        store.set_stage(job, "collect", f"Zotero {sum(1 for a in arts if a['ok'])}편 확인", arts, replace=True)
        lines += ["Zotero 확인:", *msgs]
    path = store.write_job_note(cfg, job)
    concept_paths = []
    for c in job.get("concepts", []):
        if any(job["candidates"][s["id"]].get("concept") == c for s in job["path"]):
            concept_paths.append(store.write_concept_note(cfg, job, c))
    arts = [{"kind": "note", "ref": store.rel(cfg, path), "label": path.stem, "ok": True}] + [{"kind": "note", "ref": store.rel(cfg, p), "label": p.stem, "ok": True} for p in concept_paths]
    store.set_stage(job, "note", f"읽기 순서 {len(steps)}편 · 개념 노트 {len(concept_paths)}개", arts, replace=True)
    store.write_job_note(cfg, job)
    _save(cfg, led)
    for i, s in enumerate(job["path"], start=1):
        p = job["candidates"][s["id"]]
        lines.append(f"{i}. {s['id']} · {store.paper_line(p)}" + (f" — {s['read']}" if s["read"] else ""))
    lines.append(f"작업 노트: [[{path.stem}]] · 개념 노트: " + (", ".join(f"[[{p.stem}]]" for p in concept_paths) or "-"))
    if not citekeys:
        lines.append("⚠️ Zotero 수집을 기록하지 않았습니다. 저장한 문헌이 있으면 citekeys와 함께 다시 부르세요.")
    lines.append(f"(권장) 사용자가 알고 싶은 것을 공부 질문으로 나눠 sa_study_passages(job_id='{job['id']}', paper='…', question='…', queries=[…])로 "
                 "원문에서 답이 되는 구절을 찾고, sa_mark로 기록한 뒤 sa_highlight로 Zotero PDF에 하이라이트하세요.")
    lines.append(f"다음: 읽고 이해한 내용을 사용자의 말로 한두 문장 정리해 sa_finish(job_id='{job['id']}', output='…')로 기록하세요.")
    return "\n".join(lines)


MARKS_PER_QUESTION_PAPER = 4


def _question_id(job: dict, question: str) -> tuple[str, str]:
    """공부 질문 ID. 'Q2'처럼 이미 있는 ID나 같은 질문 문장이면 그 ID, 새 문장이면 새 ID를 만든다. (ID, 오류)."""
    qs = job.setdefault("questions", {})
    q = " ".join(question.split())
    if not q:
        return "", "공부 질문(question)이 필요합니다."
    if q.upper() in qs:
        return q.upper(), ""
    for qid, text in qs.items():
        if text == q:
            return qid, ""
    if len(q) < 4:
        return "", f"없는 질문 ID: {q}. 있는 질문: {', '.join(qs) or '없음'}"
    qid = f"Q{len(qs) + 1}"
    qs[qid] = q
    return qid, ""


def _study_text(cfg: Config, zot: Zotero, c: dict) -> dict:
    """공부 후보의 원문을 확보한다(Zotero PDF → 공개 PDF → 초록). 이미 확보했으면 캐시를 쓴다."""
    t = fulltext.acquire(c, cfg.data_path, zot, cfg.unpaywall_email, int(cfg.max_pdf_mb))
    c["key"] = fulltext.paper_key(c)
    c["level"], c["origin"] = t["level"], t["origin"]
    return t


@mcp.tool(name="sa_study_passages", annotations=RW)
@guarded
def sa_study_passages(
    job_id: Annotated[str, Field(description="공부 작업 ID")],
    paper: Annotated[str, Field(description="후보 ID(예: 'C3-O3', 'X1') 또는 Zotero에 저장한 문헌의 citekey·DOI")],
    question: Annotated[str, Field(description="공부 질문 한 문장(사용자 말 그대로, 한국어 가능) 또는 이미 있는 질문 ID('Q1'). 예: '스푸핑을 당하면 측정 도플러에 무엇이 더해지는가'")],
    queries: Annotated[list[str], Field(description="원문에서 찾을 영어 낱말·구절 2~6개. 예: ['Doppler bias', 'clock drift', 'spoofing']")] = [],
    k: Annotated[int, Field(ge=1, le=10)] = 6,
) -> str:
    """공부 질문에 답이 되는 구절을 저장한 논문의 원문(Zotero PDF 우선)에서 쪽 번호와 함께 찾는다.
    Claude는 구절만 보고 질문에 답이 되는 문장을 골라 sa_mark로 글자 그대로 기록한다. 이 도구는 질문을 작업에 등록한다."""
    cfg, led, zot = ctx()
    job = led.get(job_id)
    if job["mode"] != "learn":
        return "오류: 공부 작업에만 씁니다. 근거 찾기 작업은 sa_passages를 쓰세요."
    pid, err = _learn_paper(job, zot, paper)
    if err:
        return f"오류: {err}"
    qid, err = _question_id(job, question)
    if err:
        return f"오류: {err}"
    c = job["candidates"][pid]
    t = _study_text(cfg, zot, c)
    store.write_job_note(cfg, job)
    _save(cfg, led)
    head = [f"## {job['id']} · {qid} “{job['questions'][qid]}”", f"{pid} · {store.paper_line(c)}",
            f"근거 수준: {LEVEL_KO.get(t['level'], '')} ({t['origin'] or '-'})"]
    if not t["pages"]:
        return "\n".join(head + ["확보한 원문이 없습니다. Zotero에 PDF를 붙인 뒤 다시 부르세요."])
    prof = load_profile(cfg.field)
    words = expand_query(tokens(" ".join(queries) + " " + job["questions"][qid]), prof["synonyms"])
    ps = rank_passages(t["pages"], words, k)
    lines = head[:]
    if t["level"] != "fulltext":
        lines.append("⚠️ 전문이 아니라 초록·발췌만 있습니다. 식·그림·세부 수치는 찾을 수 없습니다.")
    for x in ps:
        lines.append(f"\n> [{page_ref(x.get('page'), x.get('label'))}] {x['text'][:900]}")
    if not ps:
        lines.append("검색어와 맞는 구절이 없습니다. 다른 낱말(queries)로 다시 부르세요.")
    lines += ["", "---",
              f"다음: 질문에 답이 되는 문장만 골라 sa_mark(job_id='{job['id']}', marks=[{{paper:'{pid}', question:'{qid}', role:'definition|equation|figure|method|result|limitation', quote:'…'}}])로 기록하세요.",
              f"인용문은 구절에서 글자 그대로 옮깁니다(한 질문·한 논문에 {MARKS_PER_QUESTION_PAPER}개까지). 식은 PDF 글자층이 깨지기 쉬우니 식을 설명하는 앞뒤 문장을, 그림은 캡션 문장을 고릅니다."]
    return "\n".join(lines)


class Mark(BaseModel):
    paper: str = Field(description="후보 ID(예: 'C3-O3', 'X1') 또는 Zotero 문헌의 citekey·DOI")
    question: str = Field(description="공부 질문 ID(예: 'Q1') 또는 새 질문 문장")
    role: Literal["definition", "equation", "figure", "method", "result", "limitation"] = Field(
        description="이 구절이 질문에서 하는 역할: definition 정의 · equation 식(식을 설명하는 문장) · figure 그림(캡션) · method 방법 · result 결과 · limitation 한계")
    quote: str = Field(description="원문 구절에서 글자 그대로 옮긴 문장. 중간을 줄이려면 …")
    note: str = Field(default="", description="이 구절을 고른 이유나 읽는 법 한 줄(선택). 예: '식 (6)의 세 성분을 말로 풀어 쓴 문장'")


@mcp.tool(name="sa_mark", annotations=RW)
@guarded
def sa_mark(
    job_id: Annotated[str, Field(description="공부 작업 ID")],
    marks: Annotated[list[Mark], Field(description="기록할 핵심 구절")] = [],
    remove: Annotated[list[str], Field(description="지울 핵심 구절 ID. 예: ['M3']")] = [],
) -> str:
    """공부 질문에 답이 되는 핵심 구절을 기록한다. 인용문이 원문에 글자 그대로 있는지 확인하고, 없으면 거부한다.
    기록한 구절은 작업 노트의 '핵심 구절' 절에 질문별로 원문 스크랩·원문 여는 링크·확인 체크박스와 함께 들어간다."""
    cfg, led, zot = ctx()
    job = led.get(job_id)
    if job["mode"] != "learn":
        return "오류: 공부 작업에만 씁니다. 근거 찾기 작업은 sa_judge를 쓰세요."
    if not marks and not remove:
        return "오류: marks나 remove 중 하나는 있어야 합니다."
    store_marks = job.setdefault("marks", {})
    ok, bad = [], []
    for mid in remove:
        if store_marks.pop(mid.strip().upper(), None) is not None:
            ok.append(f"- 🗑️ {mid.strip().upper()} 지움 (Zotero 하이라이트는 Zotero에서 직접 지우세요)")
        else:
            bad.append(f"- ❌ {mid}: 없는 구절 ID입니다.")
    for m in marks:
        pid, err = _learn_paper(job, zot, m.paper)
        if err:
            bad.append(f"- ❌ {err}")
            continue
        qid, err = _question_id(job, m.question)
        if err:
            bad.append(f"- ❌ {pid}: {err}")
            continue
        c = job["candidates"][pid]
        quote = m.quote.strip().strip('"“”')
        t = fulltext.load(cfg.data_path, c.get("key", "")) if c.get("key") else None
        if not t or not t.get("pages"):
            t = _study_text(cfg, zot, c)
        res = find_quote(quote, t.get("pages") or [])
        if not res["found"]:
            bad.append(f"- ❌ {pid} {qid}: {res['reason']} 인용문: “{quote[:80]}…”")
            continue
        same = next((x for x, v in store_marks.items() if v["paper"] == pid and v["quote"] == quote), "")
        count = sum(1 for x, v in store_marks.items() if v["paper"] == pid and v.get("question") == qid and x != same)
        if count >= MARKS_PER_QUESTION_PAPER:
            bad.append(f"- ❌ {pid} {qid}: 한 질문·한 논문에 {MARKS_PER_QUESTION_PAPER}개까지입니다. 덜 중요한 구절을 remove로 지운 뒤 다시 기록하세요.")
            continue
        mid = same or f"M{1 + max([int(x[1:]) for x in store_marks if x[1:].isdigit()], default=0)}"
        old = store_marks.get(mid) or {}
        rec = {"paper": pid, "question": qid, "role": m.role, "quote": quote, "note": m.note.strip(), "level": t["level"],
               "where": page_ref(res.get("page"), res.get("label")), "at": store.now()}
        for key in ("checked", "checked_at", "highlights"):
            if old.get(key):
                rec[key] = old[key]
        store_marks[mid] = rec
        _locate(cfg, zot, c, rec, force=True)
        icon, ko = store.ROLES[m.role]
        ok.append(f"- {icon} {mid} · {qid} {ko} · {pid} {store.cite_short(c)} · {rec['where']}" + (" · ⚠️ 초록에서 찾은 문장" if t["level"] == "abstract" else ""))
    path = store.write_job_note(cfg, job)
    _save(cfg, led)
    lines = [f"## {job['id']} · 핵심 구절 기록", *ok]
    if bad:
        lines += ["", "거부·실패:", *bad]
    qs = job.get("questions") or {}
    lines.append("")
    for qid, text in qs.items():
        n = sum(1 for v in store_marks.values() if v.get("question") == qid)
        lines.append(f"- {qid} “{text}” — 구절 {n}개" + ("" if n else " ⚠️ 아직 없음"))
    lines.append(f"작업 노트: [[{path.stem}]]의 '핵심 구절' 절에 질문별로 들어갔습니다. 사용자가 원문과 대조해 체크합니다.")
    if store_marks:
        lines.append(f"다음: sa_highlight(job_id='{job['id']}')로 Zotero PDF에 하이라이트할 위치를 받으세요.")
    return "\n".join(lines)


# ======================================================================
# 마무리·일지
# ======================================================================
@mcp.tool(name="sa_summary_image", annotations=RW)
@guarded
def sa_summary_image(
    job_id: Annotated[str, Field(description="공부 작업 ID")],
    svg: Annotated[str, Field(description="Claude가 그린 한 장 요약 SVG 전체('<svg'로 시작). " + summary.GUIDE, min_length=50)],
) -> str:
    """공부 노트에 넣을 '한 장 요약' 인포그래픽을 저장한다. 공부 노트를 쓴 뒤, sa_finish 전에 부른다.
    SVG를 검사해 작업 폴더에 '키워드 한 장 요약.svg'로 저장하고, Edge/Chrome으로 PNG를 만들어
    공부 노트의 '한눈에 보기' 아래에 끼워 넣는다(브라우저가 없으면 SVG를 넣는다). 같은 이름으로 다시 부르면 그림을 바꾼다.
    그림 속 문장·수치는 공부 노트에서 원문과 대조한 것만 쓰고, 수치마다 (약어 p.N)을 붙인다. 실제 데이터가 아닌 그림은 '개념도'라고 적는다."""
    cfg, led, _ = ctx()
    job = led.get(job_id)
    if job["mode"] != "learn":
        return "한 장 요약은 공부 작업에만 씁니다."
    size = summary.check_svg(svg)
    note = store.study_output_path(cfg, job)
    note.parent.mkdir(parents=True, exist_ok=True)
    base = f"{store.study_keyword(job)} 한 장 요약"
    svg_path, png_path = note.parent / f"{base}.svg", note.parent / f"{base}.png"
    svg_path.write_text(svg.strip() + "\n", encoding="utf-8")
    why = summary.render_png(cfg, svg_path, png_path, size)
    shown = png_path if not why else svg_path
    if why and png_path.exists():
        png_path.unlink()  # 예전 그림이 남아 새 SVG와 어긋나지 않게
    job["summary_image"] = {"svg": store.rel(cfg, svg_path), "image": store.rel(cfg, shown), "at": store.now()}
    added = summary.embed(note, shown.name, svg_path.name) if note.is_file() else False
    store.write_job_note(cfg, job)
    _save(cfg, led)
    lines = [f"## {job['id']} · 한 장 요약", f"- 그림: {store.rel(cfg, shown)} ({size[0]}×{size[1]})",
             f"- 원본 SVG: {store.rel(cfg, svg_path)}"]
    lines.append(f"- PNG를 만들지 못해 SVG를 넣었습니다: {why}" if why else "- PNG로 렌더링했습니다(2배 해상도). 사용자에게 보여 주고 확인받으세요.")
    if note.is_file():
        lines.append(f"- 공부 노트 [[{note.stem}]]에 {'넣었습니다' if added else '이미 들어 있어 그림 파일만 바꿨습니다'}.")
    else:
        lines.append(f"- 공부 노트가 아직 없습니다. 공부 노트를 쓸 때 '한눈에 보기' 아래에 `![[{shown.name}]]`를 넣으세요.")
    return "\n".join(lines)


@mcp.tool(name="sa_finish", annotations=RW)
@guarded
def sa_finish(
    job_id: Annotated[str, Field(description="작업 ID")],
    output: Annotated[str, Field(description="산출물. 집필: 원고에 실제로 넣은 문장(인용 번호 포함). 공부: 사용자가 이해한 내용 한두 문장.", min_length=5)],
    file: Annotated[str, Field(description="원고 파일이나 공부 노트의 경로(선택). 있으면 존재를 확인한다. 공부 노트(작업 노트와 따로 만든 공부 페이지)는 작업 노트와 같은 폴더(Study/'키워드_날짜_n'/)에 '공부 노트(키워드)_날짜_n.md'로 저장한다")] = "",
    close_incomplete: Annotated[bool, Field(description="단계가 빠져도 닫는다. 닫으면 1회로 인정되지 않는다")] = False,
) -> str:
    """산출 단계를 기록하고 작업을 마친다. 네 단계(검색 · Zotero 수집 · Obsidian 정리 · 산출)에 확인된 산출물이 모두 있으면 1회로 인정하고 일지용 한 줄을 돌려준다."""
    cfg, led, _ = ctx()
    job = led.get(job_id)
    arts = [{"kind": "text", "ref": output.strip()[:200], "label": "“" + output.strip()[:40] + ("…”" if len(output.strip()) > 40 else "”"), "ok": None}]
    if file.strip():
        p = Path(file.strip())
        arts.append({"kind": "file", "ref": str(p), "label": p.name, "ok": p.is_file()})
    store.set_stage(job, "output", "원고 반영" if job["mode"] == "find" else ("공부 노트" if file.strip() else "이해한 내용"), arts, replace=True)
    job["result"] = output.strip()
    job.pop("withdrawn", None)
    miss = store.missing_stages(cfg, job)
    if miss and not close_incomplete:
        store.write_job_note(cfg, job)
        _save(cfg, led)
        return "아직 1회로 인정할 수 없습니다. 빠진 것:\n" + "\n".join(f"- {m}" for m in miss) + "\n실제로 한 단계만 보완한 뒤 다시 sa_finish를 부르세요."
    job["status"], job["finished_at"], job["counted"] = "finished", store.now(), not miss
    store.write_job_note(cfg, job)
    monday = store.week_monday(dt.date.fromisoformat(job["date"]))
    wnote = store.write_weekly_note(cfg, led, monday)
    _save(cfg, led)
    w = store.week_summary(cfg, led, monday)
    head = f"**{job['id']}** 완료 · 1회 인정." if job["counted"] else f"**{job['id']}** 닫음 · 단계가 빠져 인정되지 않습니다."
    over = f"\n⚠️ 이번 주 상한({w['cap']}회)을 넘었습니다. 기록은 남지만 횟수로는 인정되지 않습니다." if w["counted"] > w["cap"] else ""
    tip = ("\n\n참고: 이 공부 작업에는 아직 한 장 요약 이미지가 없습니다. 공부 노트 내용으로 sa_summary_image를 부르면 노트에 들어갑니다."
           if job["mode"] == "learn" and file.strip() and not job.get("summary_image") else "")
    return f"{head}\n\n일지용 한 줄:\n> {store.log_line(cfg, job)}\n\n이번 주 인정 {w['recognized']}/{w['cap']}회 · 주간 노트 [[{wnote.stem}]]{over}{tip}"


@mcp.tool(name="sa_withdraw", annotations=RW)
@guarded
def sa_withdraw(
    job_id: Annotated[str, Field(description="산출을 취소할 작업 ID")],
    reason: Annotated[str, Field(description="취소 이유 한 줄. 예: '원고에서 이 문장의 인용을 뺌'", min_length=3)],
) -> str:
    """원고에 넣었던 문장을 사용자가 뺐거나 인용을 지웠을 때 산출 단계를 취소한다. 그 작업은 1회에서 빠지고,
    검색·판정·근거 노트는 남는다. 같은 작업으로 다시 sa_finish를 부르면 되살아난다."""
    cfg, led, _ = ctx()
    job = led.get(job_id)
    if "output" not in job["stages"]:
        return f"오류: {job['id']}에는 취소할 산출 기록이 없습니다."
    job["stages"].pop("output")
    job["counted"] = False
    job["withdrawn"] = {"at": store.now(), "reason": reason.strip(), "output": job.get("result", "")}
    job["result"] = ""
    store.write_job_note(cfg, job)
    monday = store.week_monday(dt.date.fromisoformat(job["date"]))
    wnote = store.write_weekly_note(cfg, led, monday)
    _save(cfg, led)
    w = store.week_summary(cfg, led, monday)
    return f"**{job['id']}** 산출 취소 · 1회에서 뺐습니다 ({reason.strip()}).\n이번 주 인정 {w['recognized']}/{w['cap']}회 · 주간 노트 [[{wnote.stem}]]"


STUDY_COLOR = "#5fb236"  # 공부 핵심 구절은 초록색(근거 찾기 인용문은 Zotero 기본 노란색)


class Highlight(BaseModel):
    paper: str = Field(description="근거 찾기: 후보 ID(예: 'P1'). 공부: 핵심 구절 ID(예: 'M1')")
    annotation_key: str = Field(description="Zotero MCP의 zotero_create_annotation이 돌려준 하이라이트(주석) 키")
    page: int | None = Field(default=None, description="하이라이트한 PDF 쪽(1부터)")


@mcp.tool(name="sa_highlight", annotations=RW)
@guarded
def sa_highlight(
    job_id: Annotated[str, Field(description="근거 찾기 작업 ID 또는 공부 작업 ID")],
    highlights: Annotated[list[Highlight], Field(description="만든 하이라이트. 비우면 하이라이트할 위치 목록만 돌려준다")] = [],
    all_quotes: Annotated[bool, Field(description="근거 찾기: 참이면 인용한 문헌뿐 아니라 인용문이 있는 모든 판정을 대상으로 한다(공부 작업은 늘 모든 핵심 구절)")] = False,
) -> str:
    """Zotero PDF에 인용문(근거 찾기)이나 핵심 구절(공부)을 하이라이트하는 일을 돕는다. 두 번 부른다.

    1) highlights 없이: 대상마다 Zotero 첨부 키 · 쪽 · 원문 그대로의 문장을 돌려준다.
       Claude는 그 값으로 Zotero MCP의 zotero_create_annotation(attachment_key, page, text, comment, color)을 부른다.
       공부 작업의 그림(figure) 구절은 캡션을 하이라이트하고, 그림 자체는 zotero_get_page_layout으로 영역을 찾아 rect로 표시할 수 있다.
    2) highlights와 함께: 만든 하이라이트 키를 기록하고, 노트의 '원문 열기' 링크가 그 하이라이트로 바로 열리게 한다.
    """
    cfg, led, zot = ctx()
    job = led.get(job_id)
    study = job["mode"] == "learn"
    _locate_job(cfg, zot, job, retry_zotero=not highlights)
    if highlights:
        done = []
        for h in highlights:
            pid = h.paper.strip().upper()
            j = (job.get("marks") or {}).get(pid) if study else job["judgments"].get(pid)
            if not j:
                done.append(f"- ❌ {pid}: {'핵심 구절' if study else '판정'}이 없습니다.")
                continue
            hs = [x for x in (j.get("highlights") or []) if x.get("key") != h.annotation_key.strip()]
            j["highlights"] = hs + [{"key": h.annotation_key.strip(), "page": h.page, "at": store.now()}]
            done.append(f"- ✅ {pid}: 하이라이트 {h.annotation_key.strip()} 기록")
        path = store.write_job_note(cfg, job)
        _save(cfg, led)
        return "\n".join([f"## {job['id']} · 하이라이트 기록", *done, f"{'작업' if study else '근거'} 노트 [[{path.stem}]]의 '원문 열기'가 이제 하이라이트로 바로 열립니다."])
    if study:
        targets = [(mid, c, m) for mid, c, m in _quote_items(job) if c and m.get("quote")]
        if not targets:
            return "하이라이트할 핵심 구절이 없습니다. sa_study_passages로 구절을 찾고 sa_mark로 먼저 기록하세요."
    else:
        keys = set(store.cited_keys(job))
        targets = [(pid, c, j) for pid, c, j in _quote_items(job) if c and j.get("quote") and (all_quotes or store.paper_key(c) in keys)]
        if not targets:
            return "하이라이트할 인용문이 없습니다. 인용한 문헌(sa_note의 citekeys)에 인용문이 있는 판정이 있어야 합니다. 모든 판정을 보려면 all_quotes=true."
    lines = [f"## {job['id']} · Zotero 하이라이트할 위치", f"문장: “{job['sentence']}”", ""]
    todo, figures = 0, []
    for pid, c, j in targets:
        src = j.get("src") or {}
        segs = (j.get("loc") or {}).get("segments") or []
        if study:
            role = store.ROLES.get(j.get("role", ""), ("", j.get("role", "")))[1]
            q = (job.get("questions") or {}).get(j.get("question", ""), "")
            head = f"### {pid} · {j.get('question', '')} {role} · {j['paper']} {store.cite_short(c)}"
            comment, color = f"SourceAnchor {job['id']} {pid} {j.get('question', '')} {role}: {q[:40]}", f", color='{STUDY_COLOR}'"
        else:
            head = f"### {pid} · {store.cite_short(c)}"
            comment, color = f"SourceAnchor {job['id']} {pid}: {job['sentence'][:50]}", ""
        if src.get("attachment") and segs and all(s.get("page") for s in segs):
            lines.append(head)
            for s in segs:
                todo += 1
                lines.append(f"- zotero_create_annotation(attachment_key='{src['attachment']}', page={s['page']}, text=“{s['text']}”, "
                             f"comment='{comment}'{color})")
            if study and j.get("role") == "figure":
                figures.append(f"- {pid}: zotero_get_page_layout(attachment_key='{src['attachment']}', page={segs[0]['page']})로 그림 영역을 찾아 "
                               f"zotero_create_annotation(attachment_key='{src['attachment']}', page={segs[0]['page']}, rect=[…], comment='{comment}'{color})")
        elif src.get("ocr_pdf") and c.get("zotero_key"):
            lines += [head, f"- 스캔 PDF를 OCR한 사본이 있습니다. 먼저 zotero_attach_file(item_key='{c['zotero_key']}', file_path='{src['ocr_pdf']}')로 붙인 뒤 sa_highlight를 다시 부르세요."]
        elif src.get("pdf_url") and c.get("zotero_key"):
            lines += [head, f"- Zotero에 PDF가 없습니다(공개 PDF로 읽음). zotero_attach_file(item_key='{c['zotero_key']}', url='{src['pdf_url']}')로 붙인 뒤 sa_highlight를 다시 부르세요."]
        elif j.get("level") in ("abstract", "snippet"):
            lines += [head, f"- {LEVEL_KO.get(j['level'])}에서 찾은 인용문이라 PDF 하이라이트를 할 수 없습니다. 근거 노트의 스크랩과 DOI 원문으로 확인하세요."]
        else:
            lines += [head, "- Zotero PDF 첨부를 찾지 못했습니다. Zotero에 PDF를 붙인 뒤 다시 부르세요."]
    if figures:
        lines += ["", "(선택) 그림 자체를 영역으로 표시:", *figures]
    if todo:
        lines += ["", f"하이라이트 {todo}개를 만든 뒤, 돌려받은 키로 sa_highlight(job_id='{job['id']}', highlights=[{{paper:'{'M1' if study else 'P1'}', annotation_key:'…', page:…}}, …])를 부르세요.",
                  "text는 PDF 글자층에서 찾으므로 위 문장을 그대로 넘깁니다. 찾지 못하면 그 하이라이트는 건너뛰고 사용자에게 알립니다."]
    _save(cfg, led)
    return "\n".join(lines)


@mcp.tool(name="sa_relink", annotations=RW)
@guarded
def sa_relink(
    job_id: Annotated[str, Field(description="개념을 고칠 근거 찾기 작업 ID(선택). 비우면 연결만 다시 만든다")] = "",
    concepts: Annotated[list[str], Field(description="그 작업의 개념 1~3개. job_id와 함께 준다")] = [],
    position: Annotated[str, Field(description="원고 노트에서 순서를 정할 위치(선택). 예: 'I장 첫째 문단 첫째 문장'. 일지에 적힌 위치(target)는 바꾸지 않는다")] = "",
) -> str:
    """기록에서 노트 사이 연결을 다시 만든다: 근거 노트 ↔ 논문 노트(Papers/) ↔ 원고 노트(Manuscripts/) ↔ 개념 노트(Concepts/).
    단계나 횟수는 바꾸지 않는다. job_id와 concepts를 주면 그 작업의 개념을 바꾼 뒤 다시 만든다."""
    cfg, led, zot = ctx()
    msg = []
    located = sum(_locate_job(cfg, zot, j) for j in led.jobs.values())
    if located:
        msg.append(f"원문 스크랩을 새로 만든 인용문: {located}개")
    flags = sum(_refresh_new_flags(zot, j) for j in led.jobs.values())
    if flags:
        msg.append(f"Zotero 신규·기존 표시를 바로잡은 문헌: {flags}개")
        for j in led.jobs.values():
            if j["status"] == "finished":
                store.write_weekly_note(cfg, led, store.week_monday(dt.date.fromisoformat(j["date"])))
    if job_id.strip():
        job = led.get(job_id)
        if job["mode"] != "find":
            return "오류: 공부 작업의 개념은 sa_learn에서 정해집니다."
        if concepts:
            job["concepts"] = _clean_concepts(concepts)
            msg.append(f"{job['id']} 개념: {', '.join(job['concepts'])}")
        if position.strip():
            job["position"] = " ".join(position.split())
            msg.append(f"{job['id']} 원고 위치: {job['position']}")
    r = _save(cfg, led)
    noconcept = [j["id"] for j in led.jobs.values() if j["mode"] == "find" and j.get("note") and not j.get("concepts")]
    lines = [*msg, graph.summary_line(cfg, r)]
    lines += [f"- [[{p.stem}]]" for p in r["manuscripts"] + r["concepts"]]
    if noconcept:
        lines.append(f"개념이 없는 작업: {', '.join(noconcept)} (sa_relink(job_id, concepts)로 정하면 개념 노트로 이어집니다)")
    return "\n".join(lines)


@mcp.tool(name="sa_jobs", annotations=RO)
@guarded
def sa_jobs(
    open_only: Annotated[bool, Field(description="끝내지 않은 작업만")] = False,
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> str:
    """최근 작업 목록과 단계별 진행을 보여 준다."""
    cfg, led, _ = ctx()
    jobs = [j for j in led.jobs.values() if not open_only or j["status"] == "open"][-limit:]
    if not jobs:
        return "작업이 없습니다."
    lines = ["| 작업 | 모드 | 문장 | 단계 | 상태 |", "| --- | --- | --- | --- | --- |"]
    for j in reversed(jobs):
        done = "".join("●" if j["stages"].get(s) else "○" for s in cfg.stage_ids)
        st = "인정" if j.get("counted") else ("산출 취소" if j.get("withdrawn") else ("닫음" if j["status"] == "finished" else "진행중"))
        lines.append(f"| {j['id']} | {'근거' if j['mode'] == 'find' else '공부'} | {store.md(j['sentence'][:40])} | {done} | {st} |")
    return "\n".join(lines)


@mcp.tool(name="sa_weekly_log", annotations=RW)
@guarded
def sa_weekly_log(
    date: Annotated[str, Field(description="그 주에 속한 날짜(YYYY-MM-DD). 비우면 이번 주")] = "",
    export_docx: Annotated[bool, Field(description="참이면 '주간 사용 일지 서식' docx를 채워 저장")] = False,
) -> str:
    """한 주의 작업을 일지 표로 보여 주고 주간 노트를 갱신한다. export_docx면 수업 서식 docx를 만든다(인정된 작업만)."""
    cfg, led, _ = ctx()
    monday = store.week_monday(dt.date.fromisoformat(date) if date else dt.date.today())
    w = store.week_summary(cfg, led, monday)
    note = store.write_weekly_note(cfg, led, monday)
    lines = [f"## 주간 사용 일지 · {monday:%Y-%m-%d} 주", f"끝까지 수행 {w['counted']}회 · 인정 {w['recognized']}/{w['cap']}회 · 노트 [[{note.stem}]]", "", "| 날짜 | 단계별 기록 | 인정 |", "| --- | --- | --- |"]
    for j in w["jobs"]:
        d = dt.date.fromisoformat(j["date"])
        lines.append(f"| {d.month}/{d.day} | {store.md(store.log_line(cfg, j).split(' · ', 1)[1])} | {'○' if j.get('counted') else '× ' + '; '.join(store.missing_stages(cfg, j))} |")
    if not w["jobs"]:
        lines.append("| - | 이 주의 작업이 없습니다. | - |")
    if export_docx:
        from .weekly import export_docx as _export

        lines += ["", f"docx 저장: `{_export(cfg, led, monday)}` (화면 캡쳐 1장은 직접 붙이세요)"]
    return "\n".join(lines)


# ======================================================================
# 원고 훑기
# ======================================================================
@mcp.tool(name="sa_scan", annotations=RO)
@guarded
def sa_scan(
    path: Annotated[str, Field(description="원고 파일 경로(.docx .md .txt .pdf .hwp .hwpx)")],
    limit: Annotated[int, Field(ge=1, le=100)] = 40,
) -> str:
    """원고에서 인용 없이 선행 연구·정의·일반적 사실을 말하는 것으로 보이는 문장을 고른다(서론부터 참고문헌 앞까지).

    규칙 기반 후보이므로 사람이 고른다. 고른 문장마다 sa_find를 따로 부른다. 이 도구만으로는 작업이 기록되지 않는다.
    """
    paras = docs.read_paragraphs(path)
    rows = docs.scan(paras, limit)
    if not rows:
        return f"`{Path(path).name}`: 인용이 필요해 보이는 문장을 찾지 못했습니다(문단 {len(paras)}개)."
    lines = [f"## `{Path(path).name}` · 인용이 필요해 보이는 문장 {len(rows)}개", "", "| # | 위치 | 문장 | 단서 |", "| --- | --- | --- | --- |"]
    for r in rows:
        lines.append(f"| {r['n']} | {store.md(r['section'][:20])} | {store.md(r['sentence'][:160])} | {r['cue']} |")
    lines.append("\n자기 결과를 말하는 문장이나 이미 상식인 문장은 빼고 고르세요.")
    return "\n".join(lines)


# ======================================================================
# 프롬프트
# ======================================================================
@mcp.prompt(name="cite_sentence", description="원고 문장 하나에 근거를 찾아 인용을 단다(집필 1회).")
def cite_sentence(sentence: str, manuscript: str = "") -> str:
    return f"""다음 문장의 근거를 SourceAnchor로 찾아 주세요: “{sentence}”
1. 문장의 핵심 주장을 한 줄로 쓰고, 영어 검색어 2~3개와 영어 번역 문장을 만든 뒤 sa_find를 부릅니다{f" (manuscript='{manuscript}')" if manuscript else ""}.
2. 후보 구절만 보고 논문마다 판정해 sa_judge로 기록합니다. 인용문은 구절에서 글자 그대로 옮기고, 초록만 있으면 세부 내용은 cannot_assess로 둡니다.
3. 판정 결과를 표로 보여 주고, 어떤 문헌을 인용할지 저에게 묻습니다. 뒷받침이 없으면 없다고 말하고 문장을 어떻게 고칠지 제안합니다.
4. 제가 고른 문헌만 Zotero MCP로 저장하고 sa_note(citekeys=…)를 부릅니다.
5. 인용 번호를 넣은 문장을 제안하고, 제가 원고에 넣었다고 하면 sa_finish로 마무리합니다."""


@mcp.prompt(name="study_sentence", description="이해가 안 되는 문장의 개념을 공부할 읽기 순서를 만든다(공부 1회).")
def study_sentence(sentence: str, reading: str = "", page: str = "") -> str:
    return f"""이 문장이 이해가 안 됩니다: “{sentence}”{f" (읽던 논문: {reading}, {page})" if reading else ""}
1. 이해하려면 알아야 할 개념 1~3개를 영어로 뽑아 sa_learn을 부릅니다{f" (reading='{reading}')" if reading else ""}.
2. 층별 후보에서 입문 → 원전 → 최신 순서로 3~5편을 골라, 각 문헌에서 읽을 부분과 이유를 제안하고 저에게 확인받습니다.
3. 제가 고른 문헌만 Zotero MCP로 저장하고 sa_path로 기록합니다.
4. 제가 읽고 정리한 내용을 sa_finish로 기록합니다. 문헌을 읽지 않은 채 개념을 지어내 설명하지 않습니다."""


@mcp.prompt(name="scan_manuscript", description="원고에서 인용이 필요한 문장을 골라 하나씩 근거를 찾는다.")
def scan_manuscript(path: str) -> str:
    return f"""원고 `{path}`에서 인용이 필요한 문장을 찾아 주세요.
1. sa_scan으로 후보를 받고, 자기 결과를 말하는 문장은 빼고 보여 줍니다.
2. 제가 고른 문장마다 cite_sentence 절차를 한 번씩 따로 돌립니다(문장 하나 = 작업 하나)."""


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
