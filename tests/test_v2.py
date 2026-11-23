"""0.2: 참고문헌 검증, 외부 검증기 결과 결합(검증 등급), 학술지 프로필, CSL 스타일, 엑셀."""

from __future__ import annotations

from test_core import ITEMS, env  # noqa: F401

CROSSREF_WANG = {
    "message": {
        "DOI": "10.1007/s10291-021-01200-4", "title": ["Integrity monitoring for precise orbit determination of LEO satellites"],
        "author": [{"family": "Wang"}, {"family": "El-Mowafy"}, {"family": "Rizos"}], "container-title": ["GPS Solutions"],
        "volume": "26", "issue": "1", "article-number": "32",
        "published-print": {"date-parts": [[2022, 1]]}, "published-online": {"date-parts": [[2021, 12, 24]]}, "issued": {"date-parts": [[2021, 12, 24]]},
    }
}
OPENALEX_WANG = {"doi": "https://doi.org/10.1007/s10291-021-01200-4", "title": "Integrity monitoring for precise orbit determination of LEO satellites",
                 "publication_year": 2021, "is_retracted": False, "biblio": {"volume": "26", "issue": "1", "first_page": "32", "last_page": None},
                 "authorships": [{"author": {"display_name": "Kan Wang"}}], "primary_location": {"source": {"display_name": "GPS Solutions"}}}


def fake_get(responses):
    def _get(url, params=None):
        for key, val in responses.items():
            if key in url:
                return val(params) if callable(val) else val
        return None
    return _get


def test_refcheck_metadata_year_and_fill(monkeypatch):
    from papertrail_mcp import refcheck

    monkeypatch.setattr(refcheck, "_get", fake_get({"crossref.org/works/10.1007": CROSSREF_WANG, "openalex.org/works/doi:": OPENALEX_WANG}))
    wang = dict(ITEMS[0]["data"], date="2021-12-24", pages="")
    res = refcheck.check_item(wang)
    assert res["status"] == "ok" and res["sources"] == ["Crossref", "OpenAlex"]
    text = " ".join(t for _, t in res["issues"])
    assert "온라인 공개 연도" in text and "인쇄본 2022 (Jan. 2022)" in text  # 2021 vs 2022 를 설명한다
    assert res["suggest"]["pages"] == "32 (논문 번호)"                      # Zotero에 빠진 쪽을 찾아 준다

    # 연도가 어느 쪽과도 맞지 않으면 실패
    assert refcheck.check_item(dict(wang, date="2019"))["status"] == "fail"
    # 제목이 다른 논문의 DOI를 붙인 경우
    assert refcheck.check_item(dict(wang, title="A completely different paper about tomatoes"))["status"] == "fail"


def test_refcheck_not_found_and_retracted(monkeypatch):
    from papertrail_mcp import refcheck

    monkeypatch.setattr(refcheck, "_get", fake_get({"crossref.org/works": {"message": {"items": []}}, "openalex.org/works": {"results": []}}))
    ghost = {"itemType": "journalArticle", "title": "A paper that an LLM made up", "creators": [{"creatorType": "author", "lastName": "Nobody", "firstName": "A."}], "date": "2024"}
    res = refcheck.check_item(ghost)
    assert res["status"] == "fail" and "찾지 못했습니다" in res["issues"][0][1]
    # 학술대회 논문은 등록되지 않은 경우가 흔하므로 실패가 아니라 '등록 안 됨'
    assert refcheck.check_item(dict(ghost, itemType="conferencePaper"))["status"] == "unknown"

    retracted = {"message": dict(CROSSREF_WANG["message"], **{"update-to": [{"type": "retraction"}]})}
    monkeypatch.setattr(refcheck, "_get", fake_get({"crossref.org/works/10.1007": retracted, "openalex.org/works/doi:": OPENALEX_WANG}))
    res = refcheck.check_item(dict(ITEMS[0]["data"], date="2022"))
    assert res["status"] == "fail" and res["retracted"]


def test_layers_combine_into_grade(env, monkeypatch):  # noqa: F811
    """PaperTrail 대조 + 외부 검증기 + 서지 검증이 하나의 등급으로 합쳐진다."""
    from papertrail_mcp import refcheck, server as s
    from papertrail_mcp.config import load_config
    from papertrail_mcp.store import Ledger

    s.pt_init_vault()
    s.pt_claim_add(manuscript="원고", statement="최댓값 0.940 m", source_kind="data", value="0.940",
                   data_file=str(env["csv"]), column="sigma_SISRE_max_m", filter={"h_km": "500"})
    assert "✅ 검증됨 (1)" in s.pt_claim_list()
    out = s.pt_external_check(target="C-001", checker="Starbuck", verdict="pass", detail="Supported")
    assert "이중 검증" in out and "검증 층 2개" in out
    out = s.pt_external_check(target="c-001", checker="Scite", verdict="fail", detail="contrasting 3")
    assert "충돌" in out and "원문을 직접 읽고" in out
    assert "C-001" in s.pt_claim_list(only_problems=True)
    led = Ledger(load_config())
    note = (env["vault"] / led.claims["C-001"]["note"]).read_text(encoding="utf-8")
    assert "grade: 충돌" in note and "| 주장 외부 검증 | Starbuck | ✅ pass |" in note and "| 주장 외부 검증 | Scite | ❌ fail |" in note
    # 같은 검증기의 결과는 덮어쓴다
    assert "이중 검증" in s.pt_external_check(target="C-001", checker="scite", verdict="pass")
    assert "오류" in s.pt_external_check(target="C-001", checker="x", verdict="maybe")
    assert "오류" in s.pt_external_check(target="nope", checker="x", verdict="pass")

    # 서지 검증 결과가 그 문헌을 쓰는 주장의 검증 층에 나타난다
    s.pt_claim_add(manuscript="원고", statement="Wang이 PL을 제안", source_kind="literature", citekey="wangIntegrity2022", quote="x")
    monkeypatch.setattr(refcheck, "check_item", lambda d: {"status": "fail", "sources": ["Crossref"], "issues": [("fail", "철회(retracted)된 논문")], "suggest": {"pages": "32"}, "retracted": True})
    out = s.pt_ref_verify(manuscript="원고")
    assert "문제 있음 1" in out and "철회" in out and "pages: 32" in out
    note = (env["vault"] / Ledger(load_config()).claims["C-002"]["note"]).read_text(encoding="utf-8")
    assert "| 서지 존재·철회 | Crossref | ❌ 문제 있음 |" in note
    assert "문제 있음" in s.pt_references(citekeys=["wangIntegrity2022"])
    out = s.pt_external_check(target="wangIntegrity2022", checker="Scite", verdict="warn", detail="mentioning only")
    assert "주장 1건" in out


GENERIC_DRAFT = [
    "Abstract",
    "We study things with seven words here.",
    "Keywords: alpha, beta",
    "1. Introduction",
    "Prior work [1] and [3] exist. See Fig. 2.",
    "Fig. 1. A figure nobody mentions.",
    "References",
    "[1] A. Author, “Title one,” Journal, vol. 1, no. 1, pp. 1-2, 2020.",
    "[2] B. Author, “Title two,” Journal, vol. 2, no. 1, pp. 3-4, 2021.",
]


def test_generic_profile_and_custom_profile(env):  # noqa: F811
    from papertrail_mcp import server as s

    s.pt_init_vault()
    draft = env["tmp"] / "generic.md"
    draft.write_text("\n".join(GENERIC_DRAFT), encoding="utf-8")

    out = s.pt_journal_check(path=str(draft), journal="generic")  # 학술지를 몰라도 되는 공통 점검
    for rule in ["목록에 없는 인용", "인용되지 않은 참고문헌", "인용 순서", "본문에서 언급되지 않은 그림", "캡션이 없는 그림", "Abstract 길이"]:
        assert f"**{rule}**" in out, rule
    assert "[3]" in out and "Vol./No. 표기" not in out and "장 번호" not in out  # 특정 학술지 규칙은 적용하지 않는다

    # 새 학술지: 투고 규정을 값으로 옮겨 적으면 같은 엔진이 점검한다
    out = s.pt_journal_profile(action="save", name="my-journal", settings={
        "label": "My Journal", "citation": "numbered", "reference": {"formatter": "csl", "csl": "ieee", "order": "citation"},
        "abstract": {"max_words": 5}, "keywords": {"min": 3, "max": 6},
        "wording": [{"rule": "금지 표기", "pattern": r"Prior work", "message": "쓰지 않습니다.", "level": "error"}],
    })
    assert "my-journal" in out and "Journals/my-journal.json" in out
    assert "my-journal" in s.pt_journal_profile(action="list")
    assert '"max_words": 5' in s.pt_journal_profile(action="show", name="my-journal")
    out = s.pt_journal_check(path=str(draft), journal="my-journal")
    assert "❌ **Abstract 길이**: 7단어. 5단어 이내" in out and "⚠️ **키워드 개수**" in out and "❌ **금지 표기**" in out and "My Journal" in out

    assert "알 수 없는 설정 키" in s.pt_journal_profile(action="save", name="bad-one", settings={"nope": 1})
    assert "내장 프로필" in s.pt_journal_profile(action="save", name="jant", settings={})
    assert "정규식 오류" in s.pt_journal_profile(action="save", name="bad-two", settings={"wording": [{"rule": "r", "pattern": "(", "message": "m"}]})
    assert "프로필 'zzz'이 없습니다" in s.pt_journal_check(path=str(draft), journal="zzz")


def test_any_csl_style_through_zotero(env, monkeypatch):  # noqa: F811
    from papertrail_mcp import server as s, zotero

    s.pt_init_vault()

    def fake_bib(self, key, style, locale="en-US"):
        d = next(it["data"] for it in ITEMS if it["key"] == key)
        last = d["creators"][0]["lastName"]
        if style == "ieee":
            return f"[1]{last[0]}. {last}, “{d['title']},” 2020."
        if style == "apa":
            return f"{last}, X. ({d['date'][:4]}). {d['title']}."
        raise zotero.ZoteroError("CSL 스타일 'nope'을 쓸 수 없습니다.")

    monkeypatch.setattr(zotero.Zotero, "bib", fake_bib)
    out = s.pt_references(citekeys=["wangIntegrity2022", "decleeneDefining2000"], style="ieee")
    assert "CSL 'ieee'" in out and "[1] W. Wang, “Integrity" in out and "[2] D. DeCleene" in out  # 준 순서대로 번호를 다시 매긴다
    out = s.pt_references(citekeys=["wangIntegrity2022", "decleeneDefining2000"], style="apa")
    assert out.index("DeCleene, X.") < out.index("Wang, X.") and "알파벳순" in out                    # 저자-연도식은 알파벳순
    assert "오류" in s.pt_references(citekeys=["wangIntegrity2022"], style="nope")
    # 프로필이 CSL을 쓰도록 되어 있으면 style 없이도 그 스타일을 쓴다
    s.pt_journal_profile(action="save", name="ieee-like", settings={"reference": {"formatter": "csl", "csl": "ieee"}})
    monkeypatch.setenv("PAPERTRAIL_JOURNAL", "ieee-like")
    assert "CSL 'ieee'" in s.pt_references(citekeys=["wangIntegrity2022"])


def test_excel_results(env):  # noqa: F811
    import openpyxl

    from papertrail_mcp import server as s

    x = env["tmp"] / "results.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "summary"
    ws.append(["h_km", "sigma"])
    ws.append([0, 0.8925])
    ws.append([500, 0.9397])
    wb.create_sheet("other").append(["a"])
    wb.save(x)
    assert "**0.9397**" in s.pt_data_lookup(file=str(x), column="sigma", filter={"h_km": "500"})
    assert "**0.9397**" in s.pt_data_lookup(file=f"{x}#summary", column="sigma", stat="max")
    assert "있는 시트: summary, other" in s.pt_data_lookup(file=f"{x}#none", column="sigma")
    s.pt_init_vault()
    assert "검증됨" in s.pt_claim_add(manuscript="원고", statement="0.94 m", source_kind="data", value="0.94", data_file=f"{x}#summary", column="sigma", filter={"h_km": "500"})


def test_refcheck_openalex_only_family_first_name(monkeypatch):
    """Crossref에 없는 DOI(다른 등록기관)이고 OpenAlex가 '성 이름' 순서로 저자를 적은 경우를 오류로 보지 않는다."""
    from papertrail_mcp import refcheck

    oa = {"doi": "https://doi.org/10.11947/j.agcs.2019.20190176", "title": "Review of the development of LEO navigation-augmented GNSS",
          "publication_year": 2019, "is_retracted": False, "biblio": {"volume": "48", "issue": "9", "first_page": "1073", "last_page": "1087"},
          "authorships": [{"author": {"display_name": "Zhang Xiaohong"}}, {"author": {"display_name": "Ma Fujian"}}],
          "primary_location": {"source": {"display_name": "DOAJ (DOAJ: Directory of Open Access Journals)"}}}
    monkeypatch.setattr(refcheck, "_get", fake_get({"openalex.org/works/doi:": oa}))
    item = {"itemType": "journalArticle", "title": "Review of the development of LEO navigation-augmented GNSS", "date": "2019",
            "DOI": "10.11947/j.agcs.2019.20190176", "publicationTitle": "Acta Geodaetica et Cartographica Sinica", "volume": "48", "pages": "1073-1087",
            "creators": [{"creatorType": "author", "lastName": "Zhang", "firstName": "Xiaohong"}, {"creatorType": "author", "lastName": "Ma", "firstName": "Fujian"}]}
    res = refcheck.check_item(item)
    assert res["status"] == "ok" and res["sources"] == ["OpenAlex"]
    assert [lv for lv, _ in res["issues"]] == ["info"]


def test_refcheck_korean_vs_romanized_is_not_a_failure(monkeypatch):
    """Zotero에는 한글로, Crossref에는 영문으로 적힌 국내 논문을 불일치로 판정하지 않는다."""
    from papertrail_mcp import refcheck

    cr = {"message": {"DOI": "10.12673/jant.2016.20.5.432", "title": ["Analysis of GPS broadcast ephemeris errors"],
                      "author": [{"family": "Kim"}, {"family": "Kim"}], "container-title": ["Journal of Advanced Navigation Technology"],
                      "volume": "20", "issue": "5", "page": "432-438", "published-print": {"date-parts": [[2016, 10]]}, "issued": {"date-parts": [[2016, 10]]}}}
    monkeypatch.setattr(refcheck, "_get", fake_get({"crossref.org/works/10.12673": cr, "openalex.org": None}))
    item = {"itemType": "journalArticle", "title": "GPS 방송궤도력 오차 분석", "date": "2016", "DOI": "10.12673/jant.2016.20.5.432",
            "publicationTitle": "한국항행학회논문지", "creators": [{"creatorType": "author", "lastName": "김", "firstName": "민규"}, {"creatorType": "author", "lastName": "김", "firstName": "정래"}]}
    res = refcheck.check_item(item)
    assert res["status"] in ("ok", "warn") and not any(lv == "fail" for lv, _ in res["issues"])
    assert sum("표기 언어가 달라" in t for _, t in res["issues"]) == 2
    assert res["suggest"]["pages"] == "432-438"

    # DOI 없는 한글 제목 문헌은 '없는 문헌'이 아니라 '등록 안 됨'
    monkeypatch.setattr(refcheck, "_get", fake_get({"crossref.org/works": {"message": {"items": []}}, "openalex.org/works": {"results": []}}))
    assert refcheck.check_item(dict(item, DOI=""))["status"] == "unknown"


def test_builtin_ieee_profile(env):  # noqa: F811
    from papertrail_mcp import server as s

    draft = env["tmp"] / "ieee.md"
    draft.write_text("\n".join([
        "Abstract—We present a short abstract that cites prior work [1].",
        "Index Terms—GNSS, integrity monitoring, overbounding",
        "1. Introduction",
        "Prior work [1] exists.",
        "References",
        "[1] A. Author, “Title one,” Journal, vol. 1, no. 1, pp. 1-2, 2020.",
    ]), encoding="utf-8")
    out = s.pt_journal_check(path=str(draft), journal="ieee")
    assert "IEEE Transactions" in out
    assert "⚠️ **Abstract 길이**: 10단어. 150~250단어여야 합니다." in out
    assert "**Abstract의 인용 표시**" in out and "**장 번호**" in out
    assert "ℹ️ **Index Terms 개수**: 3개" in out
    assert "`ieee`" in s.pt_journal_profile(action="list")

