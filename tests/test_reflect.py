"""주장 → 원고: 장부의 주장이 투고본에 반영됐는지 판정한다."""

from __future__ import annotations

from test_core import env  # noqa: F401

DRAFT = [
    "저궤도 무결성 감시를 위한 GPS 궤도 및 시계 오차 모델링",
    "Ⅰ. 서 론",
    "선행 연구 [1]에서는 SISRE의 overbounding 파라미터를 보호수준 계산에 사용하였다. 방송궤도력의 오차는 위성마다 다르다.",
    "Ⅲ. 분석 결과",
    "고도 500 km에서 SISRE 표준편차의 최댓값은 G15 위성의 0.940 m로 나타났다. 중앙값은 다른 문단에서 다룬다.",
    "2-1 추가 분석",
    "가장 큰 값은 여전히 G15에서 나왔으며 그 크기는 0.893 m였다.",
    "References",
    "[1] K. Wang, A. El-Mowafy, and C. Rizos, “Integrity monitoring for precise orbit determination of LEO satellites,” GPS Solutions, Vol. 26, No. 1, Article No: 32, Jan. 2022. DOI: https://doi.org/10.1007/s10291-021-01200-4",
    "[2] B. DeCleene, “Defining pseudorange integrity - overbounding,” in Proceedings of ION GPS 2000, Salt Lake City, UT, pp. 1916-1924, 2000.",
]


def test_sentence_matching_and_headings():
    from papertrail_mcp import manuscript as ms, reflect

    body, _ = ms.split_refs(DRAFT)
    sents = reflect.manuscript_sentences(body)
    assert all(s[0] != "Ⅰ. 서 론" for s in sents)                       # 제목은 문장으로 세지 않는다
    assert {sec for _, _, sec in sents} == {"", "Ⅰ. 서 론", "Ⅲ. 분석 결과", "2-1 추가 분석"}
    score, sent, sec = reflect.best_sentence("선행 연구는 SISRE의 overbounding 파라미터를 보호수준 계산에 사용하였다", sents)
    assert score >= reflect.STRONG and sec == "Ⅰ. 서 론" and sent.startswith("선행 연구 [1]")   # 인용 표시 [1]은 무시한다
    assert reflect.best_sentence("완전히 관계없는 문장으로 원고 어디에도 나오지 않는다", sents)[0] < reflect.WEAK


def test_reflection_statuses_recorded_in_notes(env):  # noqa: F811
    from papertrail_mcp import server as s
    from papertrail_mcp.config import load_config
    from papertrail_mcp.store import Ledger

    s.pt_init_vault()
    draft = env["tmp"] / "final.md"
    draft.write_text("\n".join(DRAFT), encoding="utf-8")
    csv = str(env["csv"])
    M = "JANT 원고"

    # C-001 반영됨: 값과 문장이 모두 원고에 있다
    s.pt_claim_add(manuscript=M, statement="고도 500 km에서 SISRE 표준편차의 최댓값은 G15 위성의 0.940 m로 나타났다.", source_kind="data",
                   value="0.940", unit="m", section="Ⅲ. 분석 결과", data_file=csv, column="sigma_SISRE_max_m", filter={"h_km": "500"})
    # C-002 문장 바뀜: 값은 있으나 등록 당시 문장과 다르다
    s.pt_claim_add(manuscript=M, statement="가장 큰 값은 G15에서 나왔으며 지상 사용자 기준으로 그 크기는 0.893 m였다.", source_kind="data",
                   value="0.893", unit="m", data_file=csv, column="sigma_SISRE_max_m", filter={"h_km": "0"})
    # C-003 반영 안 됨: 원고에서 뺐다
    s.pt_claim_add(manuscript=M, statement="고도 2000 km에서는 1.083 m까지 증가한다.", source_kind="data", value="1.083",
                   data_file=csv, column="sigma_SISRE_max_m", filter={"h_km": "500"})
    # C-004 반영됨(문헌): 문장이 있고, 그 문헌이 참고문헌 [1]로 인용된다. Zotero 연도(2022-01)와 목록의 연도가 같다
    s.pt_claim_add(manuscript=M, statement="선행 연구에서는 SISRE의 overbounding 파라미터를 보호수준 계산에 사용하였다.", source_kind="literature",
                   citekey="wangIntegrity2022", quote="x")
    # C-005 반영 안 됨(문헌): 문장이 없고, 참고문헌 [2]로 목록에만 남아 있다(본문에서 인용하지 않음)
    s.pt_claim_add(manuscript=M, statement="DeCleene은 overbounding 개념을 정의하였다.", source_kind="literature", citekey="decleeneDefining2000", quote="x")
    # C-006 반영 안 됨(문헌): 참고문헌 목록에 없다
    s.pt_claim_add(manuscript=M, statement="Han 등은 SBAS 보정정보 평가 방법을 제시하였다.", source_kind="literature", citekey="hanMethodology2018", quote="x")

    out = s.pt_manuscript_audit(path=str(draft))  # 장부에 원고가 하나뿐이면 이름을 주지 않아도 된다
    assert "주장 6건 중 반영됨 2, 문장 바뀜 1, 반영 안 됨 3" in out and "`final.md`" in out
    row = {ln.split("|")[1].strip()[2:7]: ln for ln in out.splitlines() if ln.startswith("| [[C-")}
    assert "✅ 반영됨" in row["C-001"] and "Ⅲ. 분석 결과" in row["C-001"]
    assert "⚠️ 문장 바뀜" in row["C-002"] and "등록 당시와 다름" in row["C-002"] and "2-1 추가 분석" in row["C-002"]
    assert "❌ 반영 안 됨" in row["C-003"] and "값 1.083가 원고에 없음" in row["C-003"]
    assert "✅ 반영됨" in row["C-004"] and "참고문헌 [1]" in row["C-004"] and "Ⅰ. 서 론" in row["C-004"]
    assert "❌ 반영 안 됨" in row["C-005"] and "목록에는 있으나 본문에서 인용되지 않음" in row["C-005"]
    assert "❌ 반영 안 됨" in row["C-006"] and "참고문헌 목록에 없음" in row["C-006"]

    led = Ledger(load_config())
    note = (env["vault"] / led.claims["C-001"]["note"]).read_text(encoding="utf-8")
    assert "reflected: 반영됨" in note and "**투고본 반영**: ✅ 반영됨 · `final.md`" in note and "원고에서 찾은 문장" in note
    assert "reflected: 반영 안 됨" in (env["vault"] / led.claims["C-003"]["note"]).read_text(encoding="utf-8")
    listing = s.pt_claim_list()
    assert "| 투고본 |" in listing and "⚠️ 문장 바뀜" in listing
    dash = (env["vault"] / "13. PaperTrail" / "PaperTrail 대시보드.md").read_text(encoding="utf-8")
    assert "투고본 반영 현황" in dash and "GROUP BY reflected" in dash

    # 원고를 고쳐 다시 점검하면 판정이 바뀐다 (값이 달라진 것을 잡는다)
    draft.write_text("\n".join(DRAFT).replace("0.940 m", "0.950 m"), encoding="utf-8")
    out = s.pt_manuscript_audit(path=str(draft), manuscript=M)
    line = next(ln for ln in out.splitlines() if ln.startswith("| [[C-001"))
    assert "⚠️ 문장 바뀜" in line and "값 0.940가 원고에 없음" in line


def test_reflection_needs_manuscript_name_when_several(env):  # noqa: F811
    from papertrail_mcp import server as s

    s.pt_init_vault()
    draft = env["tmp"] / "d.md"
    draft.write_text("\n".join(DRAFT), encoding="utf-8")
    for m in ("원고 A", "원고 B"):
        s.pt_claim_add(manuscript=m, statement="최댓값 0.940 m이다", source_kind="data", value="0.940",
                       data_file=str(env["csv"]), column="sigma_SISRE_max_m", filter={"h_km": "500"})
    out = s.pt_manuscript_audit(path=str(draft))
    assert "원고가 여러 개" in out and "원고 A" in out and "미확인" in s.pt_claim_list()
    out = s.pt_manuscript_audit(path=str(draft), manuscript="원고 B")
    assert "원고 '원고 B'의 주장 1건" in out
    assert s.pt_claim_list().count("미확인") == 1  # 원고 A의 주장은 건드리지 않는다
