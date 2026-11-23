# PaperTrail MCP 제작 프롬프트

이 문서는 PaperTrail MCP를 만들 때 Claude에게 준 프롬프트 전문이다. 같은 프롬프트를 자기 연구 환경에 맞게 고쳐 쓰면 다른 사람도 같은 서버를 다시 만들 수 있다. 꺾쇠 `<...>` 안의 값만 자기 환경으로 바꾸면 된다.

---

## 1. 배경: 누가, 왜 쓰는가

나는 GNSS 무결성 감시를 연구하는 대학원생이고, 수업 "AI기반 연구지식관리 PBL"의 텀프로젝트로 내 연구용 AI 워크플로우를 만들어 실제로 운영해야 한다. 동시에 학회 프로시딩("저궤도 무결성 감시를 위한 GPS 궤도 및 시계 오차 모델링")을 확장한 논문을 <2026-11-30>까지 JANT(한국항행학회논문지, Journal of Advanced Navigation Technology)에 투고한다.

이미 쓰고 있는 MCP는 Semantic Scholar(`aira-semanticscholar`), OpenAlex, Zotero, Obsidian(`mcp-obsidian`), Notion, Google Drive다. 이 도구들은 검색·저장·노트 작성은 해 주지만 아래 세 가지는 해 주지 않는다. 지금 만들 MCP는 이 빈자리만 채운다. 기존 MCP가 하는 일(검색, Zotero 저장, 노트 본문 작성)을 다시 구현하지 않는다.

1. **수치와 인용의 근거 추적.** 9주차 실습에서 AI 요약이 "기여분"을 "전체 값"으로 바꿔 쓰는 오류와, 원문 표와 본문 값이 서로 다른 경우를 직접 겪었다. 논문 원고의 수치 하나하나가 (a) 어느 문헌의 몇 쪽·어느 표에서 왔는지, (b) 내 계산 결과 CSV의 어느 행·열에서 왔는지 기록되어야 하고, 그 기록이 원문·원자료와 실제로 일치하는지 기계적으로 다시 확인할 수 있어야 한다.
2. **워크플로우 실행 기록.** 수업 평가는 "주간 사용 일지에 기록된 사용 횟수"로 활용도를 매긴다. 한 가지 목적으로 워크플로우를 처음부터 끝까지 돌린 것이 1회이고, 단계마다 산출물 이름과 날짜가 있어야 인정된다. 주당 최대 10회까지만 인정된다. 실행할 때마다 단계별 산출물을 남기고, 산출물이 실제로 존재하는지 확인한 뒤 일지 한 줄을 만들어 주는 기록 장치가 필요하다.
3. **투고 규정 점검.** JANT는 인용 순서대로 번호를 매기는 `[1]` 방식, 영문으로만 쓰는 IEEE식 참고문헌, 국문 요약 1,000자·Abstract 200단어 제한, 국·영문 캡션을 요구한다. Zotero 서지 정보를 JANT 형식 참고문헌으로 바꾸고, 원고가 규정을 지키는지 점검해야 한다. 학술지가 바뀌어도 쓸 수 있게 스타일을 고를 수 있어야 한다(처음에는 대상 학술지를 JPNT로 잘못 알고 만들었고, 그 스타일도 남겨 두었다).

## 2. 지켜야 할 원칙

- **AI는 과학적 내용을 만들지 않는다.** JANT 규정에는 생성형 AI 조항이 없지만 위조·변조·표절은 금지되고, JPNT처럼 AI를 문장 다듬기에만 허용하는 학술지도 있다. 가장 엄격한 기준에 맞춘다. 그래서 이 서버의 도구는 수치를 "만들지" 않고 내 결과 파일에서 "읽어 오고", 문헌 내용을 "요약해 주장하지" 않고 원문에 그 문장이 "있는지 확인"한다. 검증에 실패하면 실패했다고 그대로 알린다.
- **기록은 사실만 남긴다.** 실행 기록의 산출물은 서버가 존재를 확인한다(Zotero 항목, Obsidian 노트, 파일). 확인되지 않는 산출물이 있는 단계는 완료로 치지 않는다. 같은 날 같은 목적의 실행이 겹치면 경고한다. 횟수를 부풀리는 기능은 넣지 않는다.
- **Obsidian 노트가 곧 지식 그래프다.** 서버가 만드는 모든 노트는 같은 속성 체계(type, 날짜, 상태, 태그)를 쓰고, 주장 노트는 원고 노트·문헌 노트·개념 노트·실행 노트에 링크한다. 문헌 노트에는 Zotero 항목 링크를 넣는다. 그래프 뷰에서 "원고 ← 주장 → 문헌(Zotero)" 구조가 보여야 한다.
- **비밀값이 없다.** Zotero는 로컬 API(`http://localhost:23119`)만 쓰고 Obsidian은 볼트 폴더를 직접 읽고 쓴다. API 키가 필요 없으므로 설정 파일을 그대로 공개할 수 있다.
- **다른 사람이 쓸 수 있어야 한다.** 내 경로와 폴더 이름은 모두 설정 파일로 뺀다. 단계 이름, 주당 인정 상한, 학술지 약어표도 설정으로 바꿀 수 있게 한다.

## 3. 환경

- Windows 11, Python 3.10 이상, `uv`. MCP Python SDK의 FastMCP, stdio 전송.
- Obsidian 볼트: `<D:\Obsidian\PBL>`. 기존 폴더: `1. Concept`(개념), `2. Paper Review/서머리`(논문 서머리, 속성에 `doi`), `3. Zotero`(문헌 노트 자리, 비어 있음), `7. Paper Work`(원고 계획 노트). Dataview 플러그인 설치됨.
- Zotero 10 실행 중, 로컬 API 켜짐, Better BibTeX 설치됨. 항목 데이터에 `citationKey` 필드가 있다. PDF 경로는 Better BibTeX JSON-RPC `item.attachments(citekey)`로 얻고, 실패하면 로컬 API의 children → `file/view/url`로 얻는다.
- 내 결과 자료: CSV 파일. 예: `altitude_sigma_matlab_summary.csv`(열 `h_km, sigma_SISRE_max_m, sigma_SISRE_max_prn, ...`).
- 원고: `.docx` 또는 `.md`/`.txt`/`.pdf`. (`.hwp`는 직접 읽지 못하므로 PDF나 docx로 내보내 쓰라고 안내한다.)
- 주간 일지 서식: `<주간 사용 일지 서식-1.docx>`. 표 2개(이름·주차 표, 날짜·단계별 기록 표).

## 4. 워크플로우 정의 (이 한 바퀴가 "1회")

한 가지 목적(예: "서론 둘째 문단의 SISRE 선행연구 근거 확보")으로 아래 네 단계를 끝까지 수행한다.

| 단계 | id | 하는 일 | 쓰는 도구 | 산출물 |
|---|---|---|---|---|
| ① 검색 | `search` | 질문에 맞는 문헌 찾기 | Semantic Scholar · OpenAlex · KISTI | 검색어와 결과 편수 |
| ② 수집 | `collect` | 쓸 문헌을 Zotero에 저장 | Zotero MCP | Zotero 항목(citekey) |
| ③ 정리 | `note` | 문헌 노트와 주장(근거) 노트 작성 | Obsidian MCP + PaperTrail | 노트 이름 |
| ④ 산출·검증 | `output` | 원고에 반영하고 원문·원자료와 대조 | PaperTrail | 원고 파일, 검증된 주장 ID |

## 5. 만들 도구 (접두사 `pt_`)

응답은 모두 한국어 마크다운으로 하고, 오류는 "무엇이 잘못됐고 다음에 무엇을 하면 되는지"를 한 문장씩 적는다.

**설정·초기화**
- `pt_status`: 볼트 경로, Zotero 연결, Better BibTeX, 기록 건수, 이번 주 인정 횟수를 보여 준다. 읽기 전용.
- `pt_init_vault`: PaperTrail 폴더(Runs, Claims, Weekly, Audits)와 Dataview 대시보드 노트를 만든다. 여러 번 실행해도 결과가 같다.

**실행 기록**
- `pt_run_start(purpose, manuscript, target)`: 실행 ID(`R-YYYYMMDD-NN`)를 만들고 실행 노트를 쓴다. 같은 날 같은 목적이 이미 있으면 경고한다.
- `pt_run_stage(run_id, stage, summary, artifacts)`: 단계 하나를 기록한다. `artifacts`는 `"zotero:<citekey>"`, `"note:<노트 이름 또는 경로>"`, `"file:<경로>"`, `"claim:<C-001>"`, `"query:<검색어와 결과 수>"` 형식의 문자열 목록이다. zotero·note·file·claim은 존재를 확인하고 결과를 함께 저장한다.
- `pt_run_finish(run_id, result)`: 필수 단계가 모두 있고 확인 실패 산출물이 없으면 "인정"으로 표시한다. 일지용 한 줄(`11/23 · 검색 …(…) → Zotero 수집 …(…) → …`)을 만들어 돌려주고 주간 노트를 갱신한다. 빠진 단계가 있으면 무엇이 빠졌는지 알려 주고 인정하지 않는다.
- `pt_weekly_log(date, export_docx)`: 그 주(월~일)의 실행을 표로 보여 주고, 인정 횟수와 상한(기본 10)을 알려 준다. `export_docx`가 참이면 일지 서식 docx의 표를 채워 저장한다.

**근거 추적**
- `pt_lit_note(citekey)`: 그 문헌의 Obsidian 노트를 찾는다(속성 `citekey` 또는 `doi` 일치, 파일 이름 일치). 없으면 Zotero 서지 정보로 문헌 노트를 만든다. 노트에는 Zotero 링크, DOI, 투고 학술지 형식의 참고문헌 한 줄을 넣는다.
- `pt_data_lookup(file, column, stat, filter)`: CSV에서 값을 읽는다. `stat`은 value, mean, median, min, max, rms, std, count, sum, max_abs, mean_abs, p95, p95_abs, p99_abs. 읽기 전용.
- `pt_claim_add(...)`: 주장 하나를 등록한다. 원고 이름, 절, 원고 문장, 값·단위, 관련 개념 노트, 그리고 출처를 받는다. 출처는 문헌(citekey, 위치, 원문 인용문) 또는 데이터(file, column, stat, filter, scale)다. 등록하면서 바로 검증하고 주장 노트를 쓴다.
- `pt_claim_verify(claim_id)`: 한 건 또는 전부(`all`)를 다시 검증한다. 문헌 출처는 Zotero PDF 본문에서 인용문과 값을 찾아 쪽 번호를 알려 준다(공백·하이픈·줄바꿈 차이는 무시). 데이터 출처는 CSV를 다시 읽어 원고에 쓴 자릿수로 반올림해 비교한다.
- `pt_claim_list(manuscript, status)`: 주장 목록과 검증 상태.

**원고 점검**
- `pt_manuscript_audit(path, manuscript)`: 원고에서 수치(소수, 단위 붙은 수, 천 단위 쉼표 수)를 뽑아 등록된 주장과 대조하고, 근거가 없는 수치를 문장과 함께 나열한다. 본문 인용과 참고문헌 목록을 양방향으로 대조하고, 참고문헌이 Zotero에 있는지도 확인한다. 결과를 점검 노트로 남긴다. 어림 규칙으로 뽑는 것이므로 "후보"라고 밝힌다.
- `pt_journal_check(path, style)`: 투고 학술지 규정 점검. `jant`: 국문 요약 1,000자·Abstract 200단어, Key words 5개 내외·첫 글자 대문자, 로마 숫자 장 번호와 `2-1` 절 번호, 저자-연도 인용 사용 여부, `[2], [4]`·`[2]-[5]` 표기, 인용 순서와 번호 일치, 참고문헌(영문, 번호, `Vol.`/`No.`/`pp.`, `DOI: https://doi.org/…`, et al. 금지), 국·영문 캡션 짝, 숫자와 단위 사이 띄어쓰기. `jpnt`: 필수 절, 번호식 인용 사용 여부, `Fig. 1`/`Table 1`/`Eq. (1)` 표기, 참고문헌 알파벳순, AI 사용 선언 절.
- `pt_references(citekeys, collection, manuscript, style)`: Zotero 항목을 투고 학술지 형식 참고문헌과 본문 인용 표기로 바꾼다. `jant`는 준 순서(= 인용 순서)대로 번호를 붙이고, `jpnt`는 알파벳순으로 정렬해 같은 저자·연도에 a, b를 붙인다. Zotero에 비어 있는 필드와 Title Case로 보이는 제목을 알려 준다.
- `pt_ai_declaration(manuscript, style)`: 실행 기록에 근거해 생성형 AI 사용 내역 문구 초안을 만든다(`jant`는 감사의 글·편집위원회 알림용 국·영문, `jpnt`는 규정상 필수인 선언 절). 실제 사용과 다르면 고쳐 쓰라는 안내를 붙인다.

**MCP 프롬프트**: `evidence_cycle`(네 단계를 순서대로 수행하게 하는 지시문), `verify_manuscript`, `weekly_report`.

## 6. JANT 규칙 (koni.or.kr 논문작성요령과 2026년 10월호 게재 논문에서 확인)

- 구성: 국·영문 제목(15단어 이내), 저자·소속, 국문 요약(1,000자 이내), Abstract(200단어 이내), Key words(영문 5단어 내외, 첫 글자 대문자), 본문, 감사의 글, 참고문헌, 저자 약력.
- 장은 `Ⅰ. 서  론`, 절은 `2-1`, 그 아래는 `1)`.
- 본문 인용: `[1]`, `[2], [4]`, `[2]-[5]`. 처음 인용한 순서대로 번호를 매기고 인용한 것만 목록에 넣는다. 요약에는 인용 표시를 넣지 않는다.
- 참고문헌은 모두 영문. `K. Wang, A. El-Mowafy, and C. Rizos, “Title,” Journal, Vol. 26, No. 1, pp. 1-13, Jan. 2022. DOI: https://doi.org/…`
- 저자 2명은 `A and B`, 3~7명은 `A, B, and C`, 8명 이상은 앞 6명 + `…` + 마지막 저자.
- 쪽 대신 논문 번호면 `Article No: 15`, DOI가 없으면 `Retrieved from URL`, 웹은 `Org. Title [Internet]. Available: URL`.
- 학술대회: `…, “Title,” in Proceedings of …, City, ST, pp. 1916-1924, Sep. 2000.`
- 제목은 문장형, 학술지·도서명은 기울임체.
- 캡션은 국문과 영문을 함께(`표 1.` + `Table 1.`은 위, `그림 1.` + `Fig. 1.`은 아래). 숫자와 단위 사이는 띄운다(%와 ℃ 제외).

## 6-1. JPNT 참고문헌 규칙 (jpnt.org 투고 규정과 2026년 3월호 게재 논문에서 확인)

- 본문: `(Wang et al. 2022)`, `Wang et al. (2022)`, `(Zhou & Li 2017)`, 여러 건은 쉼표로 구분. 연도 앞에 쉼표 없음.
- 목록: 제1저자 성 알파벳순. `Sandage, A. & Tamman, G. A. 1993, Title, Journal, 41, 110-116. https://doi.org/...`
- 저자 2명은 `A & B`, 3~5명은 `A, B, & C`, 6명 이상은 5명까지 쓰고 `, et al.`
- 학술대회: `..., Title, in Proceedings of ..., pp.1916-1924`
- 단행본: `Author Year, Title (Place: Publisher)`
- 보고서: `Author Year, Title, Institution, Report No.`
- 그림 `Fig. 1.`, 표 `Table 1.`, 식 `Eq. (1)`.

## 7. 완료 기준

1. `uv run papertrail-mcp`로 서버가 뜨고 MCP 클라이언트에서 도구 15개와 프롬프트 3개가 보인다.
2. 임시 볼트로 돌리는 자동 테스트가 통과한다: 실행 기록의 인정·불인정 판정, 데이터 주장 검증(반올림 일치와 불일치), 원고 점검(근거 없는 수치와 누락 인용 검출, 번호식·저자-연도식 모두), JANT·JPNT 참고문헌 형식, JANT 규정 점검.
3. 내 실제 Zotero와 실제 결과 CSV에 대해 읽기 전용 도구가 올바른 값을 돌려준다.
4. README에 설치, 설정, 워크플로우, 도구 목록, 한계와 실패 사례가 있다. 설정 예시 파일에 개인 정보가 없다.
