"""JANT(한국항행학회논문지) 스타일: 참고문헌 형식, 번호식 인용 대조, 작성 규정 점검."""

from __future__ import annotations

from test_core import ITEMS, env  # noqa: F401  (env 픽스처 재사용)

MANY = {
    "key": "DDDD4444",
    "data": {
        "key": "DDDD4444", "itemType": "conferencePaper", "citationKey": "keLightGBM2017",
        "title": "LightGBM: A highly efficient gradient boosting decision tree",
        "creators": [{"creatorType": "author", "firstName": f, "lastName": l} for f, l in [
            ("Guolin", "Ke"), ("Qi", "Meng"), ("Thomas", "Finley"), ("Taifeng", "Wang"), ("Wei", "Chen"),
            ("Weidong", "Ma"), ("Qiwei", "Ye"), ("Tie-Yan", "Liu")]],
        "date": "2017-12", "proceedingsTitle": "Advances in Neural Information Processing Systems 30",
        "place": "Long Beach: CA", "pages": "3146-3154", "url": "https://example.org/paper.pdf", "collections": [],
    },
}
ARTNO = {
    "key": "EEEE5555",
    "data": {
        "key": "EEEE5555", "itemType": "journalArticle", "citationKey": "montenbruck2024GPS2025",
        "title": "The 2024 GPS accuracy improvement initiative",
        "creators": [{"creatorType": "author", "firstName": "Oliver", "lastName": "Montenbruck"},
                     {"creatorType": "author", "firstName": "Peter", "lastName": "Steigenberger"}],
        "date": "2025", "publicationTitle": "GPS Solutions", "volume": "29", "issue": "1", "pages": "33",
        "DOI": "10.1007/s10291-024-01763-y", "collections": [],
    },
}


def test_jant_reference_format():
    from papertrail_mcp import jant, styles

    wang = dict(ITEMS[0]["data"], issue="1", pages="1-13")
    assert jant.format_reference(wang) == (
        "K. Wang, A. El-Mowafy, and C. Rizos, “Integrity monitoring for precise orbit determination of LEO satellites,” "
        "GPS Solutions, Vol. 26, No. 1, pp. 1-13, Jan. 2022. DOI: https://doi.org/10.1007/s10291-021-01200-4")
    # 학술대회, 한 명, 월 없음, DOI 없음
    assert jant.format_reference(ITEMS[1]["data"]) == (
        "B. DeCleene, “Defining pseudorange integrity - overbounding,” in Proceedings of the 13th International Technical Meeting "
        "of the Satellite Division of The Institute of Navigation (ION GPS 2000), Salt Lake City, UT, pp. 1916-1924, 2000.")
    # 8명 이상: 앞 6명 + … + 마지막 저자, 하이픈 이름
    ref = jant.format_reference(MANY["data"])
    assert ref.startswith("G. Ke, Q. Meng, T. Finley, T. Wang, W. Chen, W. Ma, …, T.-Y. Liu, “LightGBM:")
    assert ref.endswith("pp. 3146-3154, Dec. 2017. Retrieved from https://example.org/paper.pdf")
    # 쪽 대신 논문 번호, 저자 2명
    assert jant.format_reference(ARTNO["data"]) == (
        "O. Montenbruck and P. Steigenberger, “The 2024 GPS accuracy improvement initiative,” GPS Solutions, "
        "Vol. 29, No. 1, Article No: 33, 2025. DOI: https://doi.org/10.1007/s10291-024-01763-y")
    # 번호는 준 순서대로 (알파벳순으로 바꾸지 않는다)
    refs = styles.build_reference_list("jant", [ITEMS[0], ITEMS[1]])
    assert refs[0]["reference"].startswith("[1] K. Wang") and refs[1]["reference"].startswith("[2] B. DeCleene")
    assert refs[1]["narrative"] == "[2]"
    assert styles.build_reference_list("jpnt", [ITEMS[0], ITEMS[1]])[0]["citekey"] == "decleeneDefining2000"


def test_numeric_citation_parsing():
    from papertrail_mcp import manuscript as ms

    cit = ms.extract_numeric_citations(["앞선 연구 [1]. 그리고 [2], [4] 및 [5]-[7]. 비표준 [8,9]와 [10-12]."])
    assert cit["order"] == [1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    assert "[8,9]" in cit["nonstandard"] and "[10-12]" in cit["nonstandard"]
    refs = ms.parse_references([
        "[1] K. Wang, A. El-Mowafy, and C. Rizos, “Integrity monitoring 2020 edition,” GPS Solutions, Vol. 26, No. 1, pp. 1-13, Jan. 2022. DOI: https://doi.org/10.1007/s10291-021-01200-4",
        "[2] O. Montenbruck and P. Steigenberger, “The 2024 GPS accuracy improvement initiative,” GPS Solutions, Vol. 29, No. 1, Article No: 33, 2025.",
        "[3] Bureau of Transportation Statistics. Reporting carrier on-time performance [Internet]. Available: https://example.org",
    ])
    assert [(r["num"], r["first"], r["year"]) for r in refs] == [(1, "Wang", "2022"), (2, "Montenbruck", "2025"), (3, "Bureau of Transportation Statistics", "")]


JANT_DRAFT = [
    "저궤도 무결성 감시를 위한 GPS 궤도 및 시계 오차 모델링",
    "[요 약]",
    "저궤도 위성의 무결성 감시에는 신호공간거리오차의 보수적 한계가 필요하다 [1].",
    "[Abstract]",
    "Integrity monitoring of low Earth orbit satellites requires a conservative bound on the signal-in-space range error.",
    "Key words : Integrity monitoring, overbounding, Low Earth orbit",
    "1. 서 론",
    "선행 연구 [1]에서는 SISRE의 overbounding 파라미터를 사용하였다. 방송궤도력의 위상중심 기준은 [3]을 따른다. 고도 500km에서 최댓값은 0.940 m이고 중앙값은 0.696 m이다 (Wang et al. 2022).",
    "2.1 방송궤도력 오차 산출",
    "Gaussian overbounding [2]을 적용하였다. 또한 [1,3]과 [5]를 참고하였다.",
    "표 1. 위성별 표준편차",
    "그림 1. 위성별 1-CDF",
    "Fig. 1. 1-CDF of each satellite.",
    "Ⅳ. 결 론",
    "위성별 표준편차를 도출하였다.",
    "References",
    "[1] K. Wang, A. El-Mowafy, and C. Rizos, “Integrity monitoring for precise orbit determination of LEO satellites,” GPS Solutions, vol. 26, no. 1, pp. 1–13, Jan. 2022. doi: 10.1007/s10291-021-01200-4",
    "[2] B. DeCleene, “Defining pseudorange integrity - overbounding,” in Proceedings of ION GPS 2000, Salt Lake City, UT, pp. 1916-1924, 2000.",
    "[3] O. Montenbruck et al., “The 2024 GPS accuracy improvement initiative,” GPS Solutions, Vol. 29, No. 1, Article No: 33, 2025. DOI: https://doi.org/10.1007/s10291-024-01763-y",
    "[4] 김민규, 김정래, “GPS 방송궤도력 오차 분석,” 한국항행학회논문지, Vol. 20, No. 5, pp. 1-8, Oct. 2016.",
]


def test_jant_check_and_audit(env):  # noqa: F811
    from papertrail_mcp import server as s

    s.pt_init_vault()
    draft = env["tmp"] / "jant_draft.md"
    draft.write_text("\n".join(JANT_DRAFT), encoding="utf-8")

    out = s.pt_journal_check(path=str(draft))  # 기본 스타일 = jant
    assert "JANT" in out
    for rule in ["장 번호", "절 번호", "국문 요약의 인용 표시", "Key words 개수", "Key words 대문자", "저자-연도 인용",
                 "인용 표기", "인용 순서", "목록에 없는 인용", "인용되지 않은 참고문헌", "참고문헌 언어", "참고문헌의 et al.",
                 "Vol./No. 표기", "DOI 표기", "표 캡션", "수치와 단위 사이 띄어쓰기", "쪽 범위 기호"]:
        assert f"**{rule}**" in out, rule
    assert "[3]이 [2]보다 먼저 인용됨" in out
    assert "[5]" in out and "[4]" in out
    assert "그림 캡션" not in out  # 그림은 국·영문 짝이 맞음

    out = s.pt_manuscript_audit(path=str(draft))
    assert "번호식 [n]" in out
    assert "- [5]" in out                       # 참고문헌에 없는 인용
    assert "[4] 김민규" in out                  # 인용되지 않은 참고문헌
    assert "| 0.696 | m |" in out               # 근거 없는 수치
    assert "| 500 | km |" in out

    out = s.pt_references(citekeys=["wangIntegrity2022", "decleeneDefining2000"])
    assert "[1] K. Wang, A. El-Mowafy, and C. Rizos, “Integrity monitoring" in out
    assert "[2] B. DeCleene" in out and "발행 월" in out
    assert "제1저자 성 알파벳순" in s.pt_references(citekeys=["wangIntegrity2022"], style="jpnt")
    assert "JANT의 논문투고요령" in s.pt_ai_declaration()
