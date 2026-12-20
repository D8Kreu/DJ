# 오류 대응과 실패 사례

SourceAnchor를 실제 연구에 쓰면서 겪은 실패와 대응을 모았습니다. 앞부분은 서버가 오류를 다루는 방식, 뒷부분은 실제로 겪은 사례입니다.

## 1. 서버가 오류를 다루는 방식

| 상황 | 서버의 대응 | 코드 |
|---|---|---|
| 설정·출처·문서·입력 오류 | 도구가 예외로 죽지 않고 `오류: …` 한 줄을 돌려준다. Claude는 그 문장을 보고 사용자에게 무엇을 고칠지 알린다 | `server.py`의 `guarded` |
| 볼트 경로 없음 | 어디에 무엇을 적으면 되는지(환경 변수 `SOURCEANCHOR_VAULT` 또는 설정 파일의 `vault`)를 알려 준다 | `config.require_vault` |
| Zotero가 꺼져 있음 | "Zotero를 켜고 설정 > 고급 > 다른 응용 프로그램과 통신 허용을 켜세요"라고 알린다 | `sources.Zotero._get` |
| 검색 API 한도 초과(429)·연결 실패 | 몇 번 다시 시도한 뒤 그 출처만 건너뛰고 나머지로 계속한다. 건너뛴 출처는 작업 노트의 검색 기록에 "(건너뜀)"으로 남는다 | `sources.py`, `search.py` |
| 지어낸 인용문 | 원문에 글자 그대로 없으면 `sa_judge`·`sa_mark`가 거부한다. 판정 `supports`·`partial`·`contradicts`에는 인용문이 필수다 | `text.py`, `server.py` |
| 원문을 못 구함 | 근거 수준을 "전문 / 본문 발췌 / 초록만 / 원문 없음"으로 표시하고, 초록만이면 세부 수치는 `cannot_assess`로 두게 안내한다 | `fulltext.py` |
| 핵심 구절 과다 | 한 질문·한 논문에 4개까지만 받는다(노트가 원문 베끼기가 되지 않게) | `sa_mark` |
| 그림(SVG) 안전 | `<script>`·`<foreignObject>`·이벤트 속성, 400 KB 초과, XML 오류를 거부한다 | `summary.check_svg` |
| PNG를 못 만듦 | Edge/Chrome이 없거나 60초 안에 못 만들면 SVG를 대신 넣고 이유를 알린다 | `summary.render_png` |
| 단계가 빠진 실행 | 검색·수집·정리·산출이 모두 있어야 1회로 센다. 빠지면 무엇이 빠졌는지 알려 준다 | `sa_finish` |
| 원고에서 인용을 뺌 | `sa_withdraw`로 산출을 취소해 횟수에서 뺀다(근거 노트는 남김) | `sa_withdraw` |

원칙: 실패를 숨기지 않습니다. 건너뛴 출처, 못 구한 원문, 거부한 인용문은 모두 결과와 기록에 그대로 남습니다.

## 2. 실제로 겪은 실패 사례

날짜는 그 일이 있었던 날입니다.

### 2.1 Zotero 웹에만 PDF가 올라가 원문을 못 찾음 (2026-12-18)

- **증상**: Zotero MCP로 PDF를 붙였는데(첨부 키를 받음), `sa_study_passages`가 "확보한 원문이 없습니다"라고 했다. 6분을 기다려도 같았다.
- **원인**: Zotero MCP가 "읽기는 로컬, 쓰기는 웹 API"인 혼합 모드였다. 첨부는 웹에만 있고 PC의 Zotero 앱에는 아직 동기화되지 않았다. SourceAnchor는 로컬 API로 읽는다.
- **대응**: Zotero 앱에서 동기화를 한 번 누르자 바로 찾았다.
- **교훈**: 첨부 직후 `zotero_get_item_children`으로 로컬에 보이는지 먼저 확인한다. 안 보이면 동기화한다. Zotero 10 이상이면 로컬 쓰기 권한을 주어(`zotero_authorize_local_writes`) 웹을 거치지 않게 할 수 있다.

### 2.2 방금 정한 citekey를 `sa_path`가 못 찾음 (2026-12-17, 12-18)

- **증상**: `zotero_update_item`으로 citekey를 넣은 직후 `sa_path`가 "후보 ID도 아니고 Zotero에도 없습니다"를 냈다.
- **원인**: SourceAnchor는 Better BibTeX의 citekey를 쓴다. 방금 넣은 값은 아직 반영되지 않았거나, Better BibTeX가 다른 키를 만들었다. 12-18에는 `israel2023LunaNetSignalInSpace`를 넣었는데, 실제 노트에는 Better BibTeX가 만든 `israel2023LunaNetSignalInSpaceRecommended`가 쓰였다.
- **대응**: citekey 대신 **Zotero 항목 키**(예: `Q35P3ZCN`)나 DOI를 넘기면 바로 된다. 서버가 실제 citekey를 찾아 노트에 적는다.

### 2.3 한 장 요약 PNG를 만든 뒤 작업이 멈춤 (2026-12-18, 고침)

- **증상**: `sa_summary_image`가 `PermissionError: [WinError 32] … sa-render-…\Default\Cache\…`로 끝났다. PNG 파일은 생겼지만 공부 노트 연결과 기록이 되지 않았다.
- **원인**: Windows에서 헤드리스 브라우저가 끝난 뒤에도 잠깐 프로필 캐시 파일을 잡고 있어, 임시 폴더 지우기가 실패했다.
- **대응**: 임시 폴더 정리 실패는 무시하도록 고쳤다(`summary.py`, `ignore_cleanup_errors=True`). 남은 `%TEMP%\sa-render-*` 폴더는 지워도 된다.

### 2.4 그림 SVG가 XML 오류로 거부됨 (2026-12-18)

- **증상**: "SVG를 XML로 읽지 못했습니다: not well-formed (invalid token)".
- **원인**: 그림 글자에 `GDOP < 6`처럼 `<`를 그대로 썼다.
- **대응**: `&lt;`로 바꿨다. `&`도 `&amp;`로 써야 한다.

### 2.5 한 질문의 다섯 번째 핵심 구절이 거부됨 (2026-12-17)

- **증상**: `sa_mark`가 같은 질문·같은 논문의 5번째 구절을 거부했다.
- **원인**: 의도한 제한이다(한 질문·한 논문에 4개).
- **대응**: 가장 덜 중요한 구절은 공부 노트 본문에만 쪽 번호와 함께 적고, `M#` 없이 두었다.

### 2.6 출판사가 원문을 막음 (2026-12-17)

- **증상**: ScienceDirect가 PDF 요청에 403을 돌려줬다.
- **대응**: 우회하지 않았다. 저자 기관의 공식 저장소(DLR elib, CC BY)에 같은 논문이 있어 그것을 썼다. NASA 문서는 NTRS 공개본을 쓴다. 공식 공개본이 없으면 사용자가 받은 PDF를 Zotero에 넣는다.

### 2.7 Semantic Scholar 429 (2026-11-24부터)

- **증상**: 키 없이 쓰면 Semantic Scholar가 자주 429로 막혔다.
- **대응**: 서버는 그 출처를 건너뛰고 Zotero·OpenAlex로 계속하며, 건너뛴 사실을 기록에 남긴다. 무료 API 키를 받아 `s2_api_key`에 넣으면 줄어든다.

### 2.8 층별 검색 후보가 주제에서 벗어남 (2026-12-18)

- **증상**: "LunaNet SISE DOP"를 공부하려고 개념 3개(signal-in-space error · dilution of precision · lunar navigation satellite system)로 찾자, 앞의 두 개념에서 LEO·스마트폰 같은 다른 분야 논문이 많이 나왔다. 핵심 규격 문서(NASA 기술보고서)는 OpenAlex에 없었다.
- **원인**: 일반 용어는 분야를 가리지 않고, 기관 기술보고서는 학술 색인에 잘 없다.
- **대응**: 후보 목록 밖에서 NASA NTRS를 따로 검색해 찾은 문헌을 Zotero에 저장하고, Zotero 키로 `sa_path`에 넣었다(작업 노트의 "추가로 찾은 문헌", X1·X2). 개념 이름은 분야가 드러나게(예: "lunar navigation SISE") 고르는 것이 낫다.

### 2.9 일지 줄에 어떤 개념을 찾았는지 빠짐 (2026-12-17 지적, 2026-12-18 고침)

- **증상**: 일지 한 줄이 "OpenAlex 층별 검색(개념 3개) → 후보 23편"처럼 개념 이름이 없었다. 후보 수에 목록 밖에서 더 찾은 문헌(X)도 섞여 있었다.
- **대응**: "OpenAlex 층별 검색(개념 3개: A·B·C) → 후보 21편 + 추가로 찾은 문헌 2편"으로 쓰도록 고쳤다(`store.stage_phrase`, 테스트 추가).
- **이후**: 수업 일지 작성이 끝나 2026-12-20에 일지 한 줄 기능을 뺐다(`sa_finish`는 1회 인정 여부만 알린다).

## 3. 아직 남은 한계

[README의 '한계'](../README.md#한계)와 함께 봅니다.

- Zotero 첨부·citekey는 Zotero 앱과 Better BibTeX 상태에 달려 있다(2.1, 2.2).
- 공부 모드의 원전 후보는 OpenAlex 인용 정보에 기댄다. 기관 기술보고서·표준 문서는 잘 안 잡힌다(2.8).
- 판정(뒷받침 여부)은 Claude의 판단이다. 서버는 인용문이 원문에 있다는 것까지만 확인한다. 그래서 노트마다 "원문에서 직접 확인함" 체크박스를 둔다.
- 한 장 요약 그림의 글자 겹침은 서버가 잡지 못한다. 미리 보기로 확인하고 고친다.
