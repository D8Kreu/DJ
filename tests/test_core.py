"""임시 볼트와 가짜 Zotero로 핵심 동작을 확인한다. 실제 볼트·Zotero는 건드리지 않는다."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ITEMS = [
    {
        "key": "AAAA1111",
        "data": {
            "key": "AAAA1111", "itemType": "journalArticle", "citationKey": "wangIntegrity2022",
            "title": "Integrity monitoring for precise orbit determination of LEO satellites",
            "creators": [
                {"creatorType": "author", "firstName": "Kan", "lastName": "Wang"},
                {"creatorType": "author", "firstName": "Ahmed", "lastName": "El-Mowafy"},
                {"creatorType": "author", "firstName": "Chris", "lastName": "Rizos"},
            ],
            "date": "2022-01", "publicationTitle": "GPS Solutions", "volume": "26", "pages": "32",
            "DOI": "10.1007/s10291-021-01200-4", "collections": [],
        },
    },
    {
        "key": "BBBB2222",
        "data": {
            "key": "BBBB2222", "itemType": "conferencePaper", "citationKey": "decleeneDefining2000",
            "title": "Defining pseudorange integrity - overbounding",
            "creators": [{"creatorType": "author", "firstName": "Bruce", "lastName": "DeCleene"}],
            "date": "2000", "proceedingsTitle": "Proceedings of the 13th International Technical Meeting of the Satellite Division of The Institute of Navigation (ION GPS 2000)",
            "place": "Salt Lake City, UT", "pages": "1916–1924", "collections": [],
        },
    },
    {
        "key": "CCCC3333",
        "data": {
            "key": "CCCC3333", "itemType": "journalArticle", "citationKey": "hanMethodology2018",
            "title": "Methodology for evaluating SBAS satellite correction",
            "creators": [{"creatorType": "author", "firstName": f, "lastName": l} for f, l in [
                ("Deok-Hwa", "Han"), ("Dong-Uk", "Kim"), ("Jung-Beom", "Kim"), ("Chang-Don", "Kee"), ("Kwang-Sik", "Choi"), ("Mi-Young", "Shin")]],
            "date": "2018", "publicationTitle": "Journal of Positioning, Navigation, and Timing", "volume": "7", "pages": "277-284",
            "DOI": "https://doi.org/10.11003/JPNT.2018.7.4.277", "collections": [],
        },
    },
]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    (vault / "1. Concept").mkdir(parents=True)
    (vault / "1. Concept" / "Overbounding.md").write_text("# Overbounding\n", encoding="utf-8")
    (vault / "2. Paper Review" / "서머리").mkdir(parents=True)
    (vault / "2. Paper Review" / "서머리" / "Wang et al. 2022.md").write_text(
        "---\ntitle: x\ndoi: 10.1007/s10291-021-01200-4\n---\n# Wang\n", encoding="utf-8")
    csv = tmp_path / "summary.csv"
    csv.write_text(
        "h_km,sigma_SISRE_max_m,sigma_SISRE_max_prn\n0,0.892490861601365,G15\n500,0.939744929756407,G15\n", encoding="utf-8")
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"vault": str(vault), "student_name": "테스트", "journal": "jant"}), encoding="utf-8")
    monkeypatch.setenv("PAPERTRAIL_CONFIG", str(cfg))
    monkeypatch.delenv("PAPERTRAIL_VAULT", raising=False)

    from papertrail_mcp import zotero

    monkeypatch.setattr(zotero.Zotero, "all_items", lambda self, max_age=30.0: ITEMS)
    monkeypatch.setattr(zotero.Zotero, "pdf_paths", lambda self, item: [])
    return {"vault": vault, "csv": csv, "tmp": tmp_path}


def test_jpnt_reference_format():
    from papertrail_mcp import jpnt

    abbrev = {"GPS Solutions": "GPS Solut.", "Journal of Positioning, Navigation, and Timing": "JPNT"}
    refs = jpnt.build_reference_list(ITEMS, abbrev)
    assert [r["citekey"] for r in refs] == ["decleeneDefining2000", "hanMethodology2018", "wangIntegrity2022"]  # 알파벳순
    by = {r["citekey"]: r for r in refs}
    assert by["wangIntegrity2022"]["reference"] == (
        "Wang, K., El-Mowafy, A., & Rizos, C. 2022, Integrity monitoring for precise orbit determination of LEO satellites, "
        "GPS Solut., 26, 32. https://doi.org/10.1007/s10291-021-01200-4")
    assert by["wangIntegrity2022"]["parenthetical"] == "(Wang et al. 2022)"
    assert by["decleeneDefining2000"]["reference"].endswith("Salt Lake City, UT, pp.1916-1924")
    assert ", in Proceedings of the 13th" in by["decleeneDefining2000"]["reference"]
    # 6명 이상: 5명 + et al., 하이픈 이름의 머리글자
    assert by["hanMethodology2018"]["reference"].startswith("Han, D.-H., Kim, D.-U., Kim, J.-B., Kee, C.-D., Choi, K.-S., et al. 2018,")
    assert "JPNT, 7, 277-284. https://doi.org/10.11003/JPNT.2018.7.4.277" in by["hanMethodology2018"]["reference"]


def test_number_matching():
    from papertrail_mcp.verify import number_matches

    assert number_matches("0.940", 0.939744929756407)[0]
    assert not number_matches("0.941", 0.939744929756407)[0]
    assert number_matches("94.0", 0.939744929756407, scale=100)[0]
    assert number_matches("10,080", 10080.0)[0]
    assert number_matches("1.2×10^-5", 1.24e-5)[0]
    assert not number_matches("1.2×10^-5", 1.3e-5)[0]


def test_run_counts_only_when_all_stages_verified(env):
    from papertrail_mcp import server as s

    out = s.pt_init_vault()
    assert "PaperTrail" in out
    out = s.pt_run_start(purpose="서론 근거: LEO POD 무결성 선행연구", manuscript="JPNT 테스트 원고", target="1. INTRODUCTION")
    rid = out.split("**")[1]
    s.pt_run_stage(run_id=rid, stage="search", summary="Semantic Scholar 검색 12편", artifacts=['query:"LEO POD integrity" 12편'])
    # 없는 citekey는 확인 실패 → 인정 불가
    out = s.pt_run_stage(run_id=rid, stage="collect", summary="Zotero 저장 1편", artifacts=["zotero:noSuchKey2020"])
    assert "❌" in out
    s.pt_run_stage(run_id=rid, stage="note", summary="개념 노트 연결", artifacts=["note:Overbounding"])
    out = s.pt_run_finish(run_id=rid)
    assert "인정할 수 없습니다" in out and "산출·검증" in out and "noSuchKey2020" in out

    # 보완: 올바른 citekey와 데이터 근거 주장
    out = s.pt_run_stage(run_id=rid, stage="collect", summary="Zotero 저장 1편", artifacts=["zotero:wangIntegrity2022"])
    assert "Wang et al. 2022" in out
    out = s.pt_claim_add(
        manuscript="JPNT 테스트 원고", statement="500 km에서 σ_SISRE 최댓값은 0.940 m이다.", source_kind="data",
        value="0.940", unit="m", section="3. RESULTS", concepts=["Overbounding"], run_id=rid,
        data_file=str(env["csv"]), column="sigma_SISRE_max_m", filter={"h_km": "500"})
    assert "C-001" in out and "검증됨" in out
    s.pt_run_stage(run_id=rid, stage="output", summary="결과 문장 반영·검증", artifacts=["claim:C-001", f"file:{env['csv']}"])
    # 실패했던 산출물이 남아 있으면 여전히 불인정이어야 한다
    out = s.pt_run_finish(run_id=rid)
    assert "인정할 수 없습니다" in out


def test_full_cycle_and_weekly(env):
    from papertrail_mcp import server as s
    from papertrail_mcp.config import load_config
    from papertrail_mcp.store import Ledger

    s.pt_init_vault()
    rid = s.pt_run_start(purpose="결과 수치 근거 등록", manuscript="JPNT 테스트 원고").split("**")[1]
    s.pt_run_stage(run_id=rid, stage="search", summary="OpenAlex 검색 5편", artifacts=["query:overbounding 5편"])
    s.pt_run_stage(run_id=rid, stage="collect", summary="Zotero 확인 1편", artifacts=["zotero:wangIntegrity2022"])
    out = s.pt_lit_note(citekey="wangIntegrity2022")
    assert "기존 문헌 노트" in out and "Wang et al. 2022" in out  # doi로 기존 노트를 찾는다
    out = s.pt_claim_add(manuscript="JPNT 테스트 원고", statement="틀린 값 0.950 m", source_kind="data", value="0.950",
                         data_file=str(env["csv"]), column="sigma_SISRE_max_m", filter={"h_km": "500"}, run_id=rid)
    assert "불일치" in out
    out = s.pt_claim_add(manuscript="JPNT 테스트 원고", statement="최대 위성은 G15", source_kind="data", value="G15",
                         data_file=str(env["csv"]), column="sigma_SISRE_max_prn", filter={"h_km": "500"}, run_id=rid)
    assert "검증됨" in out
    s.pt_run_stage(run_id=rid, stage="note", summary="주장 2건 등록", artifacts=["claim:C-001", "claim:C-002"])
    s.pt_run_stage(run_id=rid, stage="output", summary="결과 절 반영", artifacts=[f"file:{env['csv']}"])
    out = s.pt_run_finish(run_id=rid, result="테스트")
    assert "1회 인정" in out and "인정 1/10" in out
    assert "OpenAlex 검색 5편" in out and "→" in out

    led = Ledger(load_config())
    run = led.runs[rid]
    note = (env["vault"] / run["note"]).read_text(encoding="utf-8")
    assert "counted: true" in note and "[[JPNT 테스트 원고]]" in note and "[[C-001" in note
    claim_note = (env["vault"] / led.claims["C-001"]["note"]).read_text(encoding="utf-8")
    assert "status: 불일치" in claim_note and "[[JPNT 테스트 원고]]" in claim_note

    assert "불일치 1" in s.pt_claim_verify()
    assert "○" in s.pt_weekly_log()
    assert "C-001" in s.pt_claim_list(only_problems=True) and "C-002" not in s.pt_claim_list(only_problems=True)


def test_manuscript_audit_and_jpnt_check(env):
    from papertrail_mcp import server as s

    s.pt_init_vault()
    s.pt_claim_add(manuscript="JPNT 테스트 원고", statement="max is 0.940 m", source_kind="data", value="0.940", unit="m",
                   data_file=str(env["csv"]), column="sigma_SISRE_max_m", filter={"h_km": "500"})
    draft = env["tmp"] / "draft.md"
    draft.write_text(
        "\n".join([
            "ABSTRACT",
            "We derive overbounding parameters for 27 satellites.",
            "KEYWORDS: GPS, SISRE, overbounding",
            "1. INTRODUCTION",
            "Integrity monitoring of LEO POD was proposed by Wang et al. (2022) and overbounding by DeCleene (2000). "
            "Another study (Montenbruck et al. 2018, Wang et al. 2022) is relevant. Numbered style [1] is wrong.",
            "2. RESULTS",
            "The largest bound at 500 km is 0.940 m for G15, and the median is 0.696 m. See Figure 2 and Fig. 1. 27 satellites were used.",
            "3. CONCLUSIONS",
            "Done in August 2025.",
            "REFERENCES",
            "Wang, K., El-Mowafy, A., & Rizos, C. 2022, Integrity monitoring for precise orbit determination of LEO satellites, GPS Solut., 26, 32",
            "DeCleene, B. 2000, Defining pseudorange integrity - overbounding, in Proceedings of ION GPS 2000, pp.1916-1924",
            "Heng, L. 2011, Statistical characterization of GPS signal-in-space errors, in Proceedings of ION ITM 2011, pp.312-319",
        ]), encoding="utf-8")
    out = s.pt_manuscript_audit(path=str(draft), manuscript="JPNT 테스트 원고")
    assert "| 0.696 | m |" in out          # 근거 없는 수치
    assert "| 0.940 m |" in out            # 근거 있는 수치
    assert "- Montenbruck 2018" in out     # 참고문헌에 없는 인용
    assert "Heng, L. 2011" in out          # 인용되지 않은 참고문헌 (Zotero에도 없음)
    assert "- August 2025" not in out      # 날짜를 인용으로 오인하지 않는다
    assert "- Wang 2022" not in out

    out = s.pt_journal_check(path=str(draft), journal="jpnt")
    assert "번호식 인용" in out and "그림 인용 표기" in out and "참고문헌 순서" in out
    assert "AUTHOR CONTRIBUTIONS" in out and "AI 사용 선언" in out
