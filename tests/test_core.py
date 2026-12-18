"""네트워크 없이 핵심 동작을 확인한다. 검색 출처와 Zotero는 가짜로 바꾸고, 볼트는 임시 폴더를 쓴다."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sourceanchor import docs, fulltext, search, server, sources
from sourceanchor.text import expand_query, find_quote, load_profile, looks_like_references, rank_passages, tokens

PAGES = [
    {"page": 1, "label": "419", "text": "Abstract\n\nPrecise orbit determination of low Earth orbit (LEO) satellites is a key requirement.\n\nWe use a Kalman filter."},
    {"page": 2, "label": "420", "text": "In the interest of a technically lean solution we revisit the use of broad-\ncast ephemerides as the sole source of GNSS orbit and clock information of precise real-time orbit determination.\n\nThe signal-in-space range error of Galileo is at the 10 to 20 cm level."},
    {"page": 3, "label": "421", "text": "Results show a one-decimeter accuracy.\n\nR E F E R E N C E S\nMontenbruck, O., & Steigenberger, P. (2018). Multi-GNSS. Adv. Space Res., 61(12), 3020-3038."},
]


# ---------- 인용문 ----------
def test_quote_found_across_hyphenation_and_case():
    r = find_quote("we revisit the use of broadcast ephemerides as the sole source of GNSS orbit and clock information", PAGES)
    assert r["found"] and r["page"] == 2 and r["label"] == "420"


def test_quote_with_ellipsis_in_order():
    assert find_quote("we revisit the use of broadcast ephemerides … precise real-time orbit determination", PAGES)["found"]
    # 순서가 바뀌면 거부
    assert not find_quote("precise real-time orbit determination … we revisit the use of broadcast ephemerides", PAGES)["found"]


def test_fabricated_quote_rejected():
    r = find_quote("LEO satellites can determine their orbits in real time using only GPS", PAGES)
    assert not r["found"] and "원문에 없는" in r["reason"]


def test_short_quote_rejected():
    assert not find_quote("Kalman filter", PAGES)["found"]


# ---------- 원문 처리 ----------
def test_cut_references_spaced_heading():
    pages = [{"page": i, "label": "", "text": "body text " * 50} for i in range(1, 4)] + [PAGES[2]]
    cut = fulltext.cut_references(pages)
    assert "Montenbruck, O." not in cut[-1]["text"] and "one-decimeter" in cut[-1]["text"]


def test_reference_like_window_detected():
    refs = "Kim, J., & Kim, M. (2018). Orbit determination. GPS Solut., 22, 1-10. Wang, K., El-Mowafy, A. (2022). URE and URA. Adv. Space Res., 70, 2412. Blanch, J. (2018). Gaussian bounds. IEEE TAES. Hauschild, A. (2021). Precise real-time. NAVIGATION, 68."
    assert looks_like_references(refs)
    assert not looks_like_references(PAGES[1]["text"])


def test_synonym_expansion_finds_long_form():
    prof = load_profile("navigation")
    words = expand_query(tokens("SISRE Galileo"), prof["synonyms"])
    top = rank_passages(PAGES, words, 1)
    assert top and "signal-in-space range error" in top[0]["text"]


# ---------- 원고 훑기 ----------
def test_scan_picks_uncited_background_sentences(tmp_path):
    f = tmp_path / "draft.md"
    f.write_text(
        "Ⅰ. 서 론\n"
        "최근 LEO 위성군을 PNT 보강에 활용하는 방안이 제안되고 있다 [1]. 위성 기반 측위의 무결성 감시는 안전 필수 응용에서 반드시 필요하다.\n"
        "본 논문에서는 위성별 통계치를 도출한다. 그림 3은 결과를 보여 준다.\n"
        "참고문헌\n[1] A. B, \"x,\" 2020.\n",
        encoding="utf-8",
    )
    rows = docs.scan(docs.read_paragraphs(str(f)))
    sents = [r["sentence"] for r in rows]
    assert sents == ["위성 기반 측위의 무결성 감시는 안전 필수 응용에서 반드시 필요하다."]


def test_merge_broken_pdf_lines():
    assert docs.merge_broken(["무결성 감시에서는 보호수준을", "계산한다.", "Ⅱ. 방법"]) == ["무결성 감시에서는 보호수준을 계산한다.", "Ⅱ. 방법"]


# ---------- 전체 흐름 ----------
class FakeZotero:
    ITEM = {"key": "AAAA1111", "data": {"key": "AAAA1111", "itemType": "journalArticle", "citationKey": "hauschildPrecise2021",
                                         "title": "Precise real-time navigation of LEO satellites using GNSS broadcast ephemerides",
                                         "creators": [{"creatorType": "author", "lastName": "Hauschild"}, {"creatorType": "author", "lastName": "Montenbruck"}],
                                         "date": "2021", "DOI": "10.1002/navi.416"}}

    def __init__(self, *a, **k):
        pass

    def search(self, q, limit=10):
        return []

    def all_items(self):
        return [self.ITEM]

    def by_doi(self):
        return {"10.1002/navi.416": self.ITEM}

    def by_title(self):
        return {}

    def find(self, ref):
        return self.ITEM if ref in ("hauschildPrecise2021", "10.1002/navi.416") else None

    def suggest(self, ref, n=5):
        return ["hauschildPrecise2021"]

    def to_paper(self, item):
        return sources.Zotero.to_paper(sources.Zotero(), item)

    citekey_of = staticmethod(sources.Zotero.citekey_of)

    def pdf_paths(self, key, citekey=""):
        return []

    def ping(self):
        return {"ok": True, "items": 1}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    vault.mkdir()
    cfgf = tmp_path / "cfg.json"
    cfgf.write_text(json.dumps({"vault": str(vault), "student_name": "테스트"}), encoding="utf-8")
    monkeypatch.setenv("SOURCEANCHOR_CONFIG", str(cfgf))
    monkeypatch.setattr(server, "Zotero", FakeZotero)
    paper = {"doi": "10.1002/navi.416", "title": "Precise real-time navigation of LEO satellites using GNSS broadcast ephemerides",
             "authors": ["Hauschild", "Montenbruck"], "year": 2021, "venue": "NAVIGATION", "abstract": "", "citations": 50,
             "type": "article", "pdf_urls": [], "openalex_id": "W1", "snippets": []}
    monkeypatch.setattr(sources, "oa_search", lambda *a, **k: [dict(paper)])
    monkeypatch.setattr(sources, "s2_search", lambda *a, **k: [])
    monkeypatch.setattr(sources, "s2_snippets", lambda *a, **k: [])

    def fake_acquire(p, cache_dir, zot, email="", max_mb=40, refresh=False):
        res = {"level": "fulltext", "origin": "test", "pages": PAGES}
        path = cache_dir / "texts" / f"{fulltext.paper_key(p)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(res), encoding="utf-8")
        return res

    monkeypatch.setattr(fulltext, "acquire", fake_acquire)
    return vault


def test_find_judge_note_finish(env):
    out = server.sa_find(sentence="LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다.", queries=["real-time LEO orbit determination broadcast ephemerides"],
                         sentence_en="LEO satellites determine orbits in real time with broadcast ephemerides.")
    assert "P1" in out and "전문" in out
    jid = out.split("## ")[1].split(" ·")[0]
    J = server.Judgment
    r = server.sa_judge(jid, [J(paper="P1", verdict="supports", quote="we revisit the use of broadcast ephemerides as the sole source of GNSS orbit and clock information"),
                              J(paper="P1", verdict="partial", quote="this sentence is not in the paper at all, really")])
    assert "거부된 판정" in r
    # 거부된 두 번째 판정은 첫 판정을 덮어쓰지 않는다
    led = server.Ledger(server.load_config())
    assert led.jobs[jid]["judgments"]["P1"]["verdict"] == "supports"
    assert led.jobs[jid]["judgments"]["P1"]["where"] == "p. 420 (PDF 2쪽)"
    r = server.sa_note(jid, ["hauschildPrecise2021"])
    assert "✅ hauschildPrecise2021" in r and "↔ P1" in r
    r = server.sa_finish(jid, "LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다 [3].")
    assert "1회 인정" in r
    note = next((env / "14. SourceAnchor" / "Evidence").glob("*.md")).read_text(encoding="utf-8")
    assert "we revisit the use of broadcast ephemerides" in note and "counted: true" in note
    # 같은 문장으로 새 작업을 만들려 하면 경고
    assert "이미 있습니다" in server.sa_find(sentence="LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다", queries=["x y"])


def test_missing_collect_not_counted(env):
    out = server.sa_find(sentence="GNSS 무결성 감시는 보호수준을 계산한다.", queries=["GNSS integrity protection level"])
    jid = out.split("## ")[1].split(" ·")[0]
    server.sa_judge(jid, [server.Judgment(paper="P1", verdict="related", reason="다른 주제")])
    server.sa_note(jid, [])
    r = server.sa_finish(jid, "문장을 고쳤다.")
    assert "인정할 수 없습니다" in r and "Zotero 수집" in r
    r = server.sa_note(jid, ["noSuchKey"])
    assert "❌ noSuchKey" in r
    assert "인정할 수 없습니다" in server.sa_finish(jid, "문장을 고쳤다.")


def test_judge_requires_quote(env):
    out = server.sa_find(sentence="방송궤도력의 SISRE는 위성마다 다르다고 알려져 있다.", queries=["broadcast SISRE per satellite"])
    jid = out.split("## ")[1].split(" ·")[0]
    r = server.sa_judge(jid, [server.Judgment(paper="P1", verdict="supports", quote="")])
    assert "인용문이 필요합니다" in r


def test_pool_merges_by_doi_and_title():
    pool = search.Pool()
    a = pool.add({"doi": "10.1/x", "title": "A long enough title for matching", "authors": ["Kim"], "pdf_urls": [], "snippets": []}, "openalex", 0)
    b = pool.add({"doi": "", "title": "A long enough title for matching", "authors": ["Kim", "Lee"], "pdf_urls": ["u"], "snippets": []}, "s2", 3)
    assert a is b and len(pool.items) == 1 and a["hits"] == {"openalex": 0, "s2": 3} and a["pdf_urls"] == ["u"]


# ---------- 한국어 · 외부 MCP 결과 ----------
KO_PAGES = [
    {"page": 1, "label": "421", "text": "요약\n\n본 논문에서는 방송궤도력으로 계산한 위성궤도 및 시계와의 차이를 계산하였다. Block IIA와 IIF의 SISRE 오차가 2.8배 차이가 나는 것을 확인하였다."},
    {"page": 2, "label": "422", "text": "서론\n\nIGS는 정밀한 GNSS 궤도력을 제공하기 위해 전 세계 기관이 연합한 단체이다."},
]


def test_korean_particles_match_by_bigrams():
    top = rank_passages(KO_PAGES, tokens("방송궤도력의 SISRE 차이"), 1)
    assert top and top[0]["page"] == 1


def test_korean_quote_verified():
    r = find_quote("Block IIA와 IIF의 SISRE 오차가 2.8배 차이가 나는 것을 확인하였다", KO_PAGES)
    assert r["found"] and r["label"] == "421"


def test_sa_add_imports_external_paper(env, monkeypatch):
    def fake_acquire(p, cache_dir, zot, email="", max_mb=40, refresh=False):
        assert "https://koreascience.kr/article/JAKO201433150758892.pdf" in p["pdf_urls"]
        res = {"level": "fulltext", "origin": "test", "pages": KO_PAGES}
        path = cache_dir / "texts" / f"{fulltext.paper_key(p)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        return res

    monkeypatch.setattr(fulltext, "acquire", fake_acquire)
    E = server.ExtPaper
    out = server.sa_add(papers=[E(title="GPS 방송궤도력 오차의 장기간 변화 분석", doi="10.12673/jant.2014.18.5.421", authors=["김민규", "김정래"], year=2014,
                                  venue="한국항행학회논문지", source_id="JAKO201433150758892")],
                        source="KISTI ScienceON", sentence="GPS 방송궤도력의 SISRE는 위성 종류에 따라 다르다.", queries=["GPS 방송궤도력 SISRE"], enrich=False)
    assert "후보 1편 추가" in out and "김민규, 김정래 2014" in out and "전문" in out
    jid = out.split("## ")[1].split(" ·")[0]
    # 같은 논문을 다시 넣으면 중복으로 건너뛴다
    again = server.sa_add(job_id=jid, papers=[E(title="GPS 방송궤도력 오차의 장기간 변화 분석", doi="10.12673/JANT.2014.18.5.421")], source="KISTI ScienceON", enrich=False)
    assert "후보 0편 추가 (중복 1편 제외)" in again
    r = server.sa_judge(jid, [server.Judgment(paper="P1", verdict="supports", quote="Block IIA와 IIF의 SISRE 오차가 2.8배 차이가 나는 것을 확인하였다")])
    assert "✅ P1" in r and "p. 421" in r
    led = server.Ledger(server.load_config())
    assert 'KISTI ScienceON "GPS 방송궤도력 SISRE"' in [a["label"] for a in led.jobs[jid]["stages"]["search"]["artifacts"]]


def test_log_line_reads_as_stage_and_output(env):
    out = server.sa_find(sentence="LEO 위성 궤도 결정은 방송궤도력만으로도 가능하다고 알려져 있다.", queries=["LEO orbit determination broadcast ephemerides"],
                         manuscript="JANT 2026", target="Ⅰ장")
    jid = out.split("## ")[1].split(" ·")[0]
    server.sa_judge(jid, [server.Judgment(paper="P1", verdict="supports", quote="we revisit the use of broadcast ephemerides as the sole source of GNSS orbit and clock information")])
    server.sa_note(jid, ["hauschildPrecise2021"])
    server.sa_finish(jid, "LEO 위성 궤도 결정은 방송궤도력만으로도 가능하다 [3].")
    cfg = server.load_config()
    line = server.store.log_line(cfg, server.Ledger(cfg).jobs[jid])
    assert "검색: OpenAlex → 후보 1편 원문 확인(전문 1편)" in line
    assert "Zotero 수집: Hauschild and Montenbruck 2021 (1편)" in line
    assert "Obsidian 정리: 근거 노트 「" in line and "(판정 1편: 뒷받침 1)" in line
    assert '산출: JANT 2026 Ⅰ장에 "LEO 위성 궤도 결정은 방송궤도력만으로도 가능하다 [3]." 반영' in line


# ---------- 노트 사이 연결 ----------
def _run_job(sentence, target, output, concepts):
    out = server.sa_find(sentence=sentence, queries=["LEO orbit determination broadcast ephemerides"], manuscript="JANT 2026", target=target)
    jid = out.split("## ")[1].split(" ·")[0]
    server.sa_judge(jid, [server.Judgment(paper="P1", verdict="supports", quote="we revisit the use of broadcast ephemerides as the sole source of GNSS orbit and clock information")])
    r = server.sa_note(jid, ["hauschildPrecise2021"], concepts=concepts)
    server.sa_finish(jid, output)
    return jid, r


def test_paper_manuscript_concept_notes_link_jobs(env):
    j1, r = _run_job("LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다고 알려져 있다.", "I장 첫째 문단 셋째 문장",
                     "LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다 [6].", ["LEO 정밀궤도결정"])
    assert "연결 노트: 논문 1개 · 원고 1개 · 개념 1개" in r
    j2, _ = _run_job("방송궤도력 기반 궤도 결정 결과에도 무결성 감시가 필요하다는 주장이 있다.", "I장 둘째 문단 첫째 문장",
                     "방송궤도력 기반 궤도 결정에도 무결성 감시가 필요하다 [7].", ["무결성 감시", "LEO 정밀궤도결정"])
    base = env / "14. SourceAnchor"
    paper = (base / "Papers" / "@hauschildPrecise2021.md").read_text(encoding="utf-8")
    # 같은 논문을 쓴 두 작업이 한 논문 노트로 모인다
    assert paper.count("인용함 · ⬜ 원문 미확인 · [[") == 2 and "type: sa-paper" in paper and "zotero://select/library/items/AAAA1111" in paper
    assert "topic/LEO-정밀궤도결정" in paper and "[[무결성 감시]]" in paper
    names = sorted(p.name for p in (base / "Evidence").glob("*.md"))
    assert len(names) == 2 and all(n.startswith("근거 노트_") for n in names)
    assert names[0].endswith("_1.md") and names[1].endswith("_2.md")
    ev = (base / "Evidence" / names[1]).read_text(encoding="utf-8")
    assert 'manuscript: "[[JANT 2026]]"' in ev and '- "[[@hauschildPrecise2021]]"' in ev and "[[@hauschildPrecise2021|📄]]" in ev
    ms = (base / "Manuscripts" / "JANT 2026.md").read_text(encoding="utf-8")
    assert ms.index("## I장 첫째 문단") < ms.index("## I장 둘째 문단") and "[[@hauschildPrecise2021]]" in ms
    con = (base / "Concepts" / "LEO 정밀궤도결정.md").read_text(encoding="utf-8")
    assert con.count("\n- [[") == 2 and "%% sa:begin evidence %%" in con
    graph_json = json.loads((env / ".obsidian" / "graph.json").read_text(encoding="utf-8"))
    assert graph_json["colorGroups"][0]["query"] == 'path:"14. SourceAnchor/Evidence"'


def test_withdraw_uncounts_and_marks_notes(env):
    j1, _ = _run_job("LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다고 알려져 있다.", "I장 첫째 문단 셋째 문장",
                     "LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다 [6].", ["LEO 정밀궤도결정"])
    r = server.sa_withdraw(j1, "원고에서 인용을 뺌")
    assert "산출 취소" in r and "인정 0/10회" in r
    cfg = server.load_config()
    job = server.Ledger(cfg).jobs[j1]
    assert not job["counted"] and "output" not in job["stages"] and job["withdrawn"]["output"].endswith("[6].")
    ms = (env / "14. SourceAnchor" / "Manuscripts" / "JANT 2026.md").read_text(encoding="utf-8")
    assert "원고 반영 취소" in ms
    # 다시 원고에 넣으면 되살아난다
    assert "1회 인정" in server.sa_finish(j1, "LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다 [6].")


def test_target_order():
    from sourceanchor.graph import target_key
    ts = ["I장 둘째 문단 첫째 문장", "Ⅰ장 첫째 문단 셋째 문장", "I장 첫째 문단 둘째 문장", "II장"]
    assert sorted(ts, key=target_key) == ["I장 첫째 문단 둘째 문장", "Ⅰ장 첫째 문단 셋째 문장", "I장 둘째 문단 첫째 문장", "II장"]


def test_stale_paper_notes_removed_unless_memo(env):
    _run_job("LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다고 알려져 있다.", "I장 첫째 문단 셋째 문장",
             "LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다 [6].", ["LEO 정밀궤도결정"])
    papers = env / "14. SourceAnchor" / "Papers"
    mark = server.store.USER_MARK
    (papers / "@oldKey.md").write_text("---\ntype: sa-paper\n---\n# old\n\n" + mark + "\n", encoding="utf-8")
    (papers / "@kept.md").write_text("---\ntype: sa-paper\n---\n# kept\n\n" + mark + "\n내 메모\n", encoding="utf-8")
    r = server.sa_relink()
    assert "지난 논문 노트 1개 정리" in r
    assert not (papers / "@oldKey.md").exists() and (papers / "@kept.md").exists() and (papers / "@hauschildPrecise2021.md").exists()


def test_log_line_keeps_full_output_sentence(env):
    long = ("실시간으로 결정된 궤도가 항법 서비스에 직접 사용되므로, 궤도 결정 결과의 안전성과 신뢰성을 보장하는 무결성 감시가 필요하며, "
            "이 문장은 일부러 길게 써서 일지에서 잘리지 않는지 확인한다 [8]-[10].")
    jid, _ = _run_job("LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다고 알려져 있다.", "I장 둘째 문단 첫째 문장", long, ["무결성 감시"])
    cfg = server.load_config()
    line = server.store.log_line(cfg, server.Ledger(cfg).jobs[jid])
    assert f'"{long}" 반영' in line and "…" not in line.split("산출:")[1]


# ---------- 원문 확인(스크랩·체크·하이라이트·OCR) ----------
def test_locate_quote_gives_original_text_page_and_context():
    from sourceanchor.text import locate_quote
    r = locate_quote("we revisit the use of broadcast ephemerides as the sole source of GNSS orbit and clock information", PAGES)
    seg = r["segments"][0]
    assert seg["page"] == 2 and "broadcast ephemerides as the sole source" in seg["text"] and "\n" not in seg["text"]
    assert "==we revisit the use of broadcast ephemerides" in r["context"] and "technically lean" in r["context"]


def test_scrap_checkbox_roundtrip_and_highlight(env):
    jid, _ = _run_job("LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다고 알려져 있다.", "I장 첫째 문단 셋째 문장",
                      "LEO 위성은 방송궤도력으로 실시간 궤도를 결정할 수 있다 [6].", ["LEO 정밀궤도결정"])
    base = env / "14. SourceAnchor"
    ev = next((base / "Evidence").glob("*.md"))
    text = ev.read_text(encoding="utf-8")
    assert "[!quote] 원문 스크랩 · p. 420 (PDF 2쪽)" in text and "==we revisit" in text
    assert "- [ ] 원문에서 이 문장을 직접 확인함 ^check-p1" in text and 'quotes_checked: "0/1"' in text
    # 사용자가 Obsidian에서 체크한다
    ev.write_text(text.replace("- [ ] 원문에서 이 문장을 직접 확인함", "- [x] 원문에서 이 문장을 직접 확인함"), encoding="utf-8")
    server.sa_relink()
    cfg = server.load_config()
    job = server.Ledger(cfg).jobs[jid]
    assert job["judgments"]["P1"]["checked"] is True
    text = ev.read_text(encoding="utf-8")
    assert "- [x] 원문에서 이 문장을 직접 확인함" in text and 'quotes_checked: "1/1"' in text
    assert "✅ 원문 확인 1/1" in (base / "Manuscripts" / "JANT 2026.md").read_text(encoding="utf-8")
    # 하이라이트: 첨부가 없으면 위치 대신 안내, 첨부가 있으면 위치와 기록
    assert "Zotero PDF 첨부를 찾지 못했습니다" in server.sa_highlight(jid)
    led = server.Ledger(cfg)
    led.jobs[jid]["judgments"]["P1"]["src"]["attachment"] = "ATT12345"
    led.save()
    plan = server.sa_highlight(jid)
    assert "attachment_key='ATT12345', page=2" in plan and "broadcast ephemerides as the sole source" in plan
    server.sa_highlight(jid, [server.Highlight(paper="P1", annotation_key="ANN99999", page=2)])
    text = ev.read_text(encoding="utf-8")
    assert "zotero://open-pdf/library/items/ATT12345?page=2&annotation=ANN99999" in text and "- [x]" in text


def test_scanned_pdf_marked_or_ocred(tmp_path, monkeypatch):
    blank = [{"page": i, "label": "", "text": ""} for i in range(1, 4)]
    monkeypatch.setattr(fulltext, "pdf_pages", lambda p: blank if str(p).endswith("scan.pdf") else PAGES * 2)
    monkeypatch.setattr(fulltext, "ocr_available", lambda: "")
    pages, extra = fulltext._read_pdf(tmp_path / "scan.pdf", tmp_path)
    assert extra == {"scanned": str(tmp_path / "scan.pdf")}
    monkeypatch.setattr(fulltext, "ocr_pdf", lambda p, c: tmp_path / "scan_ocr.pdf")
    pages, extra = fulltext._read_pdf(tmp_path / "scan.pdf", tmp_path)
    assert extra == {"ocr_pdf": str(tmp_path / "scan_ocr.pdf")} and pages == PAGES * 2


def test_new_vs_existing_uses_job_start_time_in_local_time():
    import datetime as dt
    item = {"data": {"dateAdded": "2026-11-24T23:10:05Z"}}
    local = server._local_added(item)
    expect = dt.datetime(2026, 11, 24, 23, 10, 5, tzinfo=dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    assert local == expect
    job = {"date": local[:10], "created_at": local}
    assert server._is_new(local, job) is True
    # 같은 날이라도 작업을 시작하기 전에 저장된 문헌은 기존
    later = {"date": local[:10], "created_at": local[:11] + "23:59"}
    assert server._is_new(local, later) is False
    assert server._is_new("", job) is None


def test_note_names_by_kind(env):
    from sourceanchor import store
    cfg = server.load_config()
    find = {"mode": "find", "date": "2026-12-03", "sentence": "문장", "id": "J-20261203-01"}
    learn = {"mode": "learn", "date": "2026-12-03", "sentence": "T-RAIM의 개념", "id": "J-20261203-02",
             "concepts": ["timing receiver autonomous integrity monitoring", "T-RAIM"]}
    assert store.job_note_path(cfg, find).name == "근거 노트_2026-12-03_1.md"
    assert store.job_note_path(cfg, learn).name == "작업 노트(T-RAIM)_2026-12-03_1.md"
    assert store.job_note_path(cfg, {**learn, "keyword": "RAIM 기초"}).name == "작업 노트(RAIM 기초)_2026-12-03_1.md"
    p = store.job_note_path(cfg, find)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x", encoding="utf-8")
    assert store.job_note_path(cfg, find).name == "근거 노트_2026-12-03_2.md"
    # 다른 날짜 번호는 따로 센다
    assert store.job_note_path(cfg, {**find, "date": "2026-12-04"}).name == "근거 노트_2026-12-04_1.md"
    # 공부 작업: 작업 노트는 '키워드_날짜_n' 폴더 안에, 공부 노트(산출물)는 그 폴더(작업 노트 아래)에
    w = store.job_note_path(cfg, learn)
    assert (w.parent.name, w.name) == ("T-RAIM_2026-12-03_1", "작업 노트(T-RAIM)_2026-12-03_1.md")
    out = store.study_output_path(cfg, learn)
    assert (out.parent, out.name) == (w.parent, "공부 노트(T-RAIM)_2026-12-03_1.md")
    w.parent.mkdir(parents=True, exist_ok=True)
    w.write_text("x", encoding="utf-8")
    assert store.job_note_path(cfg, learn).name == "작업 노트(T-RAIM)_2026-12-03_2.md"
    # 기록에 작업 노트 경로가 있으면 그 폴더·번호를 따른다
    job = {**learn, "note": store.rel(cfg, w)}
    assert store.study_output_path(cfg, job) == w.parent / "공부 노트(T-RAIM)_2026-12-03_1.md"


def test_study_marks_highlight_and_outside_paper(env, monkeypatch):
    other = {"doi": "10.9999/other", "title": "A different survey of satellite orbit determination methods", "authors": ["Kim"], "year": 2020,
             "venue": "X", "abstract": "", "citations": 5, "type": "article", "pdf_urls": [], "openalex_id": "W2", "snippets": []}
    monkeypatch.setattr(sources, "oa_search", lambda *a, **k: [dict(other)])
    out = server.sa_learn(sentence="방송궤도력으로 LEO 실시간 궤도결정이 가능한 이유를 모르겠다.", concepts=["broadcast ephemerides"], keyword="BRDC")
    jid = out.split("## ")[1].split(" ·")[0]
    # 후보 목록에 없는 Zotero 문헌도 citekey로 단계가 된다(X1)
    assert "Zotero에도 없습니다" in server.sa_path(jid, [server.Step(id="noSuchKey")])
    r = server.sa_path(jid, [server.Step(id="C1-I1"), server.Step(id="hauschildPrecise2021", read="p. 420")], ["hauschildPrecise2021"])
    assert "X1 · **Precise real-time navigation" in r
    # 질문으로 원문 구절 찾기
    r = server.sa_study_passages(jid, "hauschildPrecise2021", "방송궤도력만으로 실시간 궤도결정을 하는가", ["broadcast ephemerides", "real-time"])
    assert "Q1" in r and "p. 420 (PDF 2쪽)" in r and "X1" in r
    M = server.Mark
    r = server.sa_mark(jid, [M(paper="X1", question="Q1", role="method", quote="we revisit the use of broadcast ephemerides as the sole source of GNSS orbit and clock information"),
                             M(paper="X1", question="Q1", role="result", quote="this sentence is not in the paper at all, really")])
    assert "M1 · Q1 방법" in r and "거부" in r
    base = env / "14. SourceAnchor"
    note = next((base / "Study").rglob("작업 노트(BRDC)_*.md"))
    text = note.read_text(encoding="utf-8")
    assert "## 핵심 구절" in text and "### Q1 · 방송궤도력만으로" in text and "^check-m1" in text and "key_passages: 1" in text
    assert "### 추가로 찾은 문헌" in text
    # 논문별로 묶어 논문 정보는 한 번만, 검색 후보는 접힌 칸에
    assert "| 논문 | 구절 | 질문 |" in text and "#### 📄 " in text and "· X1 · 구절 1개" in text and "##### 🛠️ 방법 · M1" in text
    assert "> [!note]- 검색 후보 " in text and "> ### broadcast ephemerides" in text
    # 체크박스 왕복
    note.write_text(text.replace("- [ ] 원문에서 이 문장을 직접 확인함", "- [x] 원문에서 이 문장을 직접 확인함"), encoding="utf-8")
    server.sa_relink()
    cfg = server.load_config()
    assert server.Ledger(cfg).jobs[jid]["marks"]["M1"]["checked"] is True
    # 하이라이트: 첨부가 없으면 안내, 있으면 초록색으로 위치를 주고 키를 기록한다
    assert "Zotero PDF 첨부를 찾지 못했습니다" in server.sa_highlight(jid)
    led = server.Ledger(cfg)
    led.jobs[jid]["marks"]["M1"]["src"]["attachment"] = "ATT12345"
    led.save()
    plan = server.sa_highlight(jid)
    assert "attachment_key='ATT12345', page=2" in plan and "color='#5fb236'" in plan and "M1 Q1 방법" in plan
    server.sa_highlight(jid, [server.Highlight(paper="M1", annotation_key="ANN77777", page=2)])
    text = note.read_text(encoding="utf-8")
    assert "annotation=ANN77777" in text and "- [x]" in text
    # 같은 인용문을 다시 기록해도 확인·하이라이트는 유지, 지우기도 된다
    server.sa_mark(jid, [M(paper="X1", question="Q1", role="method", quote="we revisit the use of broadcast ephemerides as the sole source of GNSS orbit and clock information", note="핵심")])
    m1 = server.Ledger(cfg).jobs[jid]["marks"]["M1"]
    assert m1["checked"] is True and m1["highlights"][0]["key"] == "ANN77777" and m1["note"] == "핵심"
    r = server.sa_finish(jid, "방송궤도력만으로도 실시간 궤도결정을 한다는 것을 이해했다.")
    assert "1회 인정" in r and "핵심 구절 1개(Zotero 하이라이트 1개)" in r
    # 일지 줄에 개념 이름이 들어가고, 목록 밖에서 더 찾은 문헌(X1)은 층별 후보 수와 따로 센다
    assert "OpenAlex 층별 검색(개념 1개: broadcast ephemerides) → 후보 1편 + 추가로 찾은 문헌 1편" in r
    assert "M1 지움" in server.sa_mark(jid, remove=["M1"])


def test_summary_image_saved_rendered_and_embedded(env, monkeypatch):
    from sourceanchor import summary
    out = server.sa_learn(sentence="T-RAIM의 개념에 대해 공부하고 싶다.", concepts=["T-RAIM"], keyword="T-RAIM")
    jid = out.split("## ")[1].split(" ·")[0]
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1120"><rect width="1600" height="1120" fill="#fff"/><text x="10" y="30">T-RAIM 한 장 요약</text></svg>'
    # 안전 검사: 스크립트·외부 링크·SVG가 아닌 것은 거부
    assert "오류" in server.sa_summary_image(jid, svg.replace("<text", "<script>x</script><text"))
    assert "오류" in server.sa_summary_image(jid, svg.replace("<rect", '<image href="https://e.com/a.png"/><rect'))
    assert "오류" in server.sa_summary_image(jid, "<html><body>" + "x" * 60 + "</body></html>")
    # 공부 노트가 없으면 파일만 만들고 넣을 줄을 알려 준다. 브라우저가 없으면 SVG를 쓴다
    monkeypatch.setattr(summary, "browser_path", lambda cfg: "")
    r = server.sa_summary_image(jid, svg)
    assert "T-RAIM 한 장 요약.svg" in r and "Edge/Chrome을 찾지 못했습니다" in r and "공부 노트가 아직 없습니다" in r
    cfg = server.load_config()
    job = server.Ledger(cfg).jobs[jid]
    note = server.store.study_output_path(cfg, job)
    note.write_text("# 공부 노트\n\n> [!abstract] 한눈에 보기\n> - 요점\n\n**약어**\n", encoding="utf-8")
    # 브라우저가 PNG를 만들면 PNG를 '한눈에 보기' 바로 아래에 넣는다. 다시 불러도 한 번만 들어간다
    def fake_render(cfg, svg_path, png_path, size, scale=2):
        png_path.write_bytes(b"\x89PNG" + b"0" * 2000)
        return ""
    monkeypatch.setattr(summary, "render_png", fake_render)
    r = server.sa_summary_image(jid, svg)
    assert "PNG로 렌더링" in r and "넣었습니다" in r
    text = note.read_text(encoding="utf-8")
    assert text.index("![[T-RAIM 한 장 요약.png]]") > text.index("> - 요점") and text.index("![[T-RAIM 한 장 요약.png]]") < text.index("**약어**")
    assert "이미 들어 있어" in server.sa_summary_image(jid, svg)
    assert note.read_text(encoding="utf-8").count("![[T-RAIM 한 장 요약.png]]") == 1
    work = next(note.parent.glob("작업 노트*.md")).read_text(encoding="utf-8")
    assert "> ![[T-RAIM 한 장 요약.png]]" in work
    server.sa_finish(jid, "T-RAIM은 수신기가 시각해의 무결성을 스스로 검사하는 방법이다.", file=str(note))
    cfg = server.load_config()
    line = server.store.log_line(cfg, server.Ledger(cfg).jobs[jid])
    assert "· 한 장 요약 그림 「T-RAIM 한 장 요약」 · 이해한 내용" in line


def test_study_mark_limit_per_question_and_paper(env):
    out = server.sa_learn(sentence="LEO 정밀궤도결정 개념을 정리하고 싶다.", concepts=["precise orbit determination"])
    jid = out.split("## ")[1].split(" ·")[0]
    server.sa_study_passages(jid, "C1-I1", "무엇을 다루는가", ["orbit"])
    q = ["Precise orbit determination of low Earth orbit (LEO) satellites is a key requirement", "the sole source of GNSS orbit and clock information of precise real-time orbit determination",
         "The signal-in-space range error of Galileo is at the 10 to 20 cm level", "Results show a one-decimeter accuracy",
         "we revisit the use of broadcast ephemerides as the sole source"]
    r = server.sa_mark(jid, [server.Mark(paper="C1-I1", question="Q1", role="result", quote=x) for x in q])
    assert "📊 M4 ·" in r and "📊 M5 ·" not in r and "4개까지" in r
    assert "오류" in server.sa_mark(jid)
    assert "공부 작업에는 판정을" in server.sa_judge(jid, [server.Judgment(paper="C1-I1", verdict="related")])
