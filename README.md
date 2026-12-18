# SourceAnchor MCP

문장 하나를 주면, 그 문장을 **뒷받침하는 원문 문장을 쪽 번호와 함께** 찾아 주고, 찾은 문헌이 반대 결과를 보이면 **반박**으로 가려 표시하는 MCP 서버입니다.
이해가 안 되는 문장을 주면, 그 개념을 공부할 **읽는 순서**를 만들어 줍니다.

```
"LEO 위성은 GPS 방송궤도력으로 실시간 궤도를 결정할 수 있다" 근거 찾아 줘
→ ✅ 뒷받침 · Hauschild and Montenbruck 2021, NAVIGATION · 전문 p. 420
  "we revisit the use of broadcast ephemerides as the sole source of GNSS orbit and clock information of precise real-time orbit determination"
```

## 기존 도구와 다른 점

| | Consensus · Semantic Scholar MCP 등 | SourceAnchor |
|---|---|---|
| 결과 | 관련 논문 목록 | 논문마다 **판정 + 원문 문장 + 쪽** |
| 지어낸 인용 | 막지 못함 | 원문에 글자 그대로 없는 인용문은 **서버가 거부** |
| 근거 수준 | 표시 안 함 | 전문 / 본문 발췌 / 초록만 |
| 근거가 없을 때 | 비슷한 논문을 보여 줌 | "뒷받침 문헌 없음"을 그대로 알림 |
| 내 라이브러리 | 따로 | **Zotero를 먼저** 검색하고 PDF를 읽음 |
| 한국어 원고 | 대부분 영어만 | 국문 문장 그대로 넣음(검색어는 Claude가 영어로) |
| 공부 | — | 입문 → 원전 후보 → 최신 순 읽기 목록, 개념 노트 |
| 분야 | 일반 | 분야 프로필(내장: 항법 GNSS)로 학술지 우선·약어 사전 |

판단(검색어 만들기, 근거 판정)은 이 서버를 부르는 Claude가 하고, 서버는 검색·원문 확보·**인용문 실재 확인**·기록을 맡습니다. 그래서 별도의 AI API 키가 필요 없습니다.

## 쓰는 법

Claude에게 말하면 됩니다. 도구 이름을 외울 필요는 없습니다.

| 하고 싶은 것 | 이렇게 말하기 |
|---|---|
| 문장에 인용 달기 | "이 문장 근거 찾아 줘: …" 또는 `/cite_sentence` |
| 모르는 개념 공부 | "Wang 2022 논문 5쪽의 이 문장이 이해가 안 돼: …" 또는 `/study_sentence` |
| 원고에서 인용이 필요한 문장 고르기 | "D:/논문/초안.hwp에서 인용이 필요한 문장 찾아 줘" 또는 `/scan_manuscript` |
| 이번 주 일지 | "이번 주 SourceAnchor 일지 docx로 만들어 줘" |

### 집필 1회 (문장 하나)

1. `sa_find` — 검색(Zotero → Semantic Scholar 논문·본문 발췌 → OpenAlex), 상위 논문의 원문 확보, 문장과 가까운 구절과 쪽
2. `sa_judge` — Claude가 구절만 보고 판정. 인용문이 원문에 없으면 거부
3. 사용자가 고른 문헌을 Zotero MCP로 저장 → `sa_note` — Zotero 확인 + Obsidian 근거 노트
4. `sa_finish` — 원고에 넣은 문장 기록. 네 단계가 다 있으면 1회 인정, 일지용 한 줄

### 국내 문헌 (KISTI ScienceON 등 다른 검색 MCP와 함께)

SourceAnchor는 다른 검색 MCP의 결과를 받아들입니다. 예를 들어 [KISTI MCP](https://github.com/ansua79/kisti-mcp)가 함께 연결돼 있으면:

> "이 문장 근거를 국내 논문에서도 찾아 줘: GPS 방송궤도력의 SISRE는 위성 종류에 따라 다르다."

1. Claude가 KISTI MCP로 국문 검색어("GPS 방송궤도력 SISRE")를 써서 찾습니다.
2. 결과의 제목·저자·연도·학술지·DOI·초록·논문번호(CN)를 그대로 `sa_add`에 넘깁니다.
3. SourceAnchor가 DOI로 공개 원문을 찾고, CN이 `JAKO…`이면 KoreaScience 원문 PDF를 받아 국문 구절과 쪽을 보여 줍니다.
4. 이후 판정 · 정리 · 마무리는 집필 1회와 같습니다. 국문 인용문도 원문 대조를 거칩니다.

한국어는 어절과 두 글자 조각으로 비교하므로 "방송궤도력으로"와 "방송궤도력"처럼 조사가 붙은 말도 맞춰집니다. 다른 MCP의 코드를 가져오지 않고 결과만 주고받으므로, 그 MCP의 라이선스와 키는 그 MCP의 것을 따릅니다.

### 공부 1회 (문장 하나)

1. `sa_learn` — 개념마다 네 층: 읽는 논문의 참고문헌 / 입문(리뷰·튜토리얼) / 원전 후보 / 최신 연구
2. 순서를 정하고 Zotero에 저장 → `sa_path` — 작업 노트 + `Concepts/개념.md` (후보 목록 밖에서 찾아 Zotero에 저장한 문헌도 citekey로 단계에 넣을 수 있음)
3. (권장) 알고 싶은 것을 공부 질문으로 나눠 `sa_study_passages` → `sa_mark` → `sa_highlight` — 질문마다 원문의 핵심 구절(정의·식·그림·방법·결과·한계)을 글자 그대로 기록하고 Zotero PDF에 초록색으로 하이라이트. 작업 노트의 '핵심 구절' 절에 원문 스크랩·하이라이트로 여는 링크·확인 체크박스가 들어감
4. 공부 노트를 쓴 뒤 `sa_summary_image` — Claude가 공부 노트 내용으로 한 장 요약 인포그래픽(SVG)을 그리면, Edge/Chrome으로 PNG를 만들어 공부 노트의 '한눈에 보기' 아래에 넣음(브라우저가 없으면 SVG를 넣음)
5. `sa_finish` — 읽고 이해한 내용을 사용자의 말로

판정은 다섯 가지입니다: ✅ 뒷받침 · 🟡 일부 뒷받침 · ⚪ 관련 있으나 뒷받침 안 함 · ⛔ 반박 · ❔ 판단 불가.
반박 판정이 나오면 "반박하는 문헌이 있습니다"라고 알리고, 문장을 그대로 둘지 반대 결과를 함께 쓸지는 사용자가 정합니다. 반박에도 원문 인용문이 필요합니다.

## 도구

| 도구 | 하는 일 |
|---|---|
| `sa_status` | 설정, 출처 연결(키·한도), 이번 주 횟수 |
| `sa_find` | 근거 후보 검색 + 원문 확보 + 구절 |
| `sa_passages` | 후보 하나의 원문에서 구절 더 보기 |
| `sa_add` | 다른 검색 MCP(KISTI ScienceON, PubMed, Scite 등)가 찾은 논문을 작업에 들여와 원문·구절 확보 |
| `sa_judge` | 판정 기록, 인용문 실재 확인 |
| `sa_note` | Zotero 확인 + 근거 노트 (개념을 넘기면 논문·원고·개념 노트로 연결) |
| `sa_learn` | 공부용 층별 후보 |
| `sa_path` | 읽기 순서 + 개념 노트 |
| `sa_study_passages` | 공부 질문으로 저장한 논문의 원문(Zotero PDF 우선)에서 구절 찾기 |
| `sa_mark` | 공부 질문의 핵심 구절 기록(원문에 없는 인용문은 거부, 한 질문·한 논문에 4개까지) |
| `sa_summary_image` | 공부 노트용 한 장 요약 이미지: SVG 안전 검사·저장, PNG 렌더링, 공부 노트에 끼워 넣기 |
| `sa_finish` | 산출 기록, 1회 인정 판단 |
| `sa_withdraw` | 원고에서 인용을 뺐을 때 산출 취소(1회에서 제외, 근거 노트는 남김) |
| `sa_relink` | 기록에서 노트 연결 다시 만들기, 작업의 개념·원고 위치 고치기, 체크한 '원문 확인' 반영 |
| `sa_highlight` | Zotero PDF에 인용문(근거 찾기)·핵심 구절(공부, 초록색)을 하이라이트할 위치(첨부 키·쪽·원문 문장)를 주고, 만든 하이라이트를 기록 |
| `sa_jobs` | 최근 작업과 단계 진행 |
| `sa_weekly_log` | 주간 일지 표, 수업 서식 docx |
| `sa_scan` | 원고(docx·md·txt·pdf·hwp·hwpx)에서 인용이 필요해 보이는 문장 |

## 설치

> **MCP를 처음 써 본다면** [docs/INSTALL.md](docs/INSTALL.md)를 따라 하세요. 준비물 설치부터 Claude 앱 등록, 연결 확인, 첫 사용, 막히는 곳까지 단계별로 적었습니다. 아래는 MCP에 익숙한 사람을 위한 요약입니다.

[uv](https://docs.astral.sh/uv/)가 필요합니다.

```powershell
git clone https://github.com/D8Kreu/DJ sourceanchor
cd sourceanchor
uv sync
copy sourceanchor.config.example.json sourceanchor.config.json
```

내려받지 않고 쓰려면 Claude 설정에 `"command": "uvx", "args": ["--from", "git+https://github.com/D8Kreu/DJ", "sourceanchor-mcp"]`를 넣고, 설정 파일은 `~/.sourceanchor/config.json`에 둡니다(또는 환경 변수 `SOURCEANCHOR_VAULT`).

`sourceanchor.config.json`에서 `vault`(Obsidian 볼트 폴더)를 고칩니다. Zotero는 실행 중이어야 하고, 설정 > 고급에서 "이 컴퓨터의 다른 응용 프로그램이 Zotero와 통신하도록 허용"을 켭니다. citekey는 Better BibTeX가 있으면 더 정확합니다.

Claude 데스크톱 앱의 `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "sourceanchor": {
      "command": "uv",
      "args": ["run", "--directory", "C:/path/to/sourceanchor", "sourceanchor-mcp"]
    }
  }
}
```

Zotero에 저장하려면 Zotero MCP가, 검색 결과를 보며 더 찾으려면 Semantic Scholar·OpenAlex MCP가 함께 있으면 좋습니다(필수는 아님). 함께 쓰는 MCP까지 넣은 전체 예시(키·경로는 가림)는 [docs/claude_desktop_config.example.json](docs/claude_desktop_config.example.json)에 있습니다.

### 키 (모두 무료, 선택)

| 설정 | 없으면 | 받는 곳 |
|---|---|---|
| `s2_api_key` | Semantic Scholar 공용 한도를 나눠 써서 자주 429(한도 초과)로 건너뜀 | semanticscholar.org/product/api |
| `openalex_api_key` | 같은 IP의 공용 일일 한도를 나눠 씀 | openalex.org/settings/api |
| `unpaywall_email` | 공개 원문을 조금 덜 찾음 | Unpaywall은 요청마다 이메일을 요구합니다. 본인 이메일을 직접 넣으세요 |

키와 이메일은 `sourceanchor.config.json`(저장소에 올라가지 않음)이나 환경 변수(`SEMANTIC_SCHOLAR_API_KEY`, `OPENALEX_API_KEY`, `UNPAYWALL_EMAIL`)로 넣습니다.

### 분야 프로필

`field`의 기본값은 `navigation`입니다(NAVIGATION, GPS Solutions, ION, JANT 등을 우선하고 SISRE ↔ signal-in-space range error 같은 약어를 같은 말로 봄). 다른 분야는 `~/.sourceanchor/profiles/<이름>.json`에 같은 형식으로 만들고 `field`에 이름을 적습니다. 없애려면 `""`.

## 기록과 주간 일지

볼트의 `14. SourceAnchor/` 아래에 `Evidence/`(근거 노트), `Papers/`(논문 노트), `Manuscripts/`(원고 노트), `Study/`(공부 작업마다 `키워드_날짜_n/` 폴더: 작업 노트와 그 산출물인 공부 노트), `Concepts/`(개념 노트), `Weekly/`(주간 노트)가 생깁니다. 원본 기록은 `.sourceanchor/ledger.json`이고, 원문 캐시도 같은 폴더에 있습니다.

노트는 서로 이어집니다. 근거 노트는 인용한 논문 노트, 원고 노트, 개념 노트로 링크되고(속성 `cited`·`manuscript`·`concepts`, 태그 `topic/…`), 논문 노트는 그 논문이 근거로 쓰인 모든 문장과 원문 인용문·쪽, Zotero 링크를 모읍니다. 원고 노트는 근거를 찾은 문장을 장·문단·문장 순서로 보여 줍니다. 그래프뷰 색 그룹(노트 종류별)도 처음 한 번 정해 둡니다. 모두 기록에서 다시 만들기 때문에 `sa_relink`로 언제든 새로 만들 수 있고, 메모 구분선 아래에 쓴 내용은 남습니다.

### 원문 확인 (AI의 판정을 그대로 믿지 않기)

근거 노트에는 인용문마다 다음이 들어갑니다.

```
> [!quote] 원문 스크랩 · p. 420 (PDF 2쪽) · Zotero PDF
> …앞 문장… ==인용한 문장== …뒷 문장…
- 원문 열기: [Zotero에서 p. 2 열기 (하이라이트)](zotero://open-pdf/library/items/…?page=2&annotation=…) · [DOI 원문](…)
- [ ] 원문에서 이 문장을 직접 확인함 ^check-p1
```

- 스크랩은 서버가 원문에서 인용문을 글자 그대로 찾은 자리의 앞뒤 문장입니다. 문맥을 왜곡해 떼어 오지 않았는지 볼 수 있습니다.
- 링크는 Zotero PDF를 그 쪽(과 하이라이트)으로 바로 엽니다. 공개 PDF로 읽은 논문은 PDF 주소의 그 쪽, 초록만 있는 논문은 DOI 원문으로 갑니다.
- `sa_highlight`가 첨부 키·쪽·원문 문장을 주면, Claude가 Zotero MCP의 `zotero_create_annotation`으로 PDF에 하이라이트를 긋고 그 키를 다시 기록합니다.
- 사용자가 원문과 대조한 뒤 체크박스에 표시하면 다음 호출 때 기록에 반영되어, 근거 노트(`quotes_checked`)·논문 노트·원고 노트에 ✅/⬜로 보입니다. 원고 노트에서 아직 확인하지 않은 문장을 한눈에 찾을 수 있습니다.

### 스캔 PDF (선택: OCR)

글자층이 없는 스캔 PDF는 [OCRmyPDF](https://ocrmypdf.readthedocs.io/)가 설치돼 있으면 자동으로 글자층을 입힌 사본(원본은 그대로)을 만들어 읽습니다. 그 사본을 Zotero에 붙이면 하이라이트도 됩니다. 설치돼 있지 않으면 노트에 "직접 확인"으로 표시합니다. 설정: `ocr`(`auto`/`off`), `ocr_langs`(기본 `eng+kor`, 한국어는 Tesseract 한국어 데이터 필요).

```powershell
winget install --id UB-Mannheim.TesseractOCR
winget install --id ArtifexSoftware.GhostScript
pip install ocrmypdf
```

검색 · Zotero 수집 · Obsidian 정리 · 산출의 네 단계에 확인된 산출물이 모두 있어야 1회로 인정됩니다. 같은 문장으로 새 작업을 만들려 하면 경고합니다(한 작업을 쪼개지 않기 위해). 실제로 하지 않은 단계는 기록하지 않습니다.

## 프롬프트와 스킬

**MCP 프롬프트** (서버에 들어 있음, Claude 앱에서 `/`로 부름)

| 프롬프트 | 하는 일 |
|---|---|
| `cite_sentence` | 원고 문장 하나에 근거를 찾아 인용을 단다(집필 1회) |
| `study_sentence` | 이해가 안 되는 문장의 개념을 공부할 읽기 순서를 만든다(공부 1회) |
| `scan_manuscript` | 원고에서 인용이 필요한 문장을 골라 하나씩 근거를 찾는다 |

**스킬** ([skills/](skills/)): 실제로 쓰면서 다듬은 전체 절차입니다. 지킬 원칙, 도구 순서, 끝맺음 메시지 형식, 일지 한 줄 형식이 들어 있습니다.

| 스킬 | 하는 일 |
|---|---|
| [sourceanchor-study](skills/sourceanchor-study/SKILL.md) | 개념 공부 1회: 후보 → 고른 문헌만 저장 → 핵심 구절·하이라이트 → 공부 노트·한 장 요약 → 일지 |
| [sourceanchor-cite](skills/sourceanchor-cite/SKILL.md) | 집필 1회: 검색 → 구절 판정 → 고른 문헌 저장 → 근거 노트 → 원고 반영 |

Claude Code에서는 폴더를 `~/.claude/skills/` 아래에 복사하면 됩니다. Claude 앱에서는 폴더를 zip으로 묶어 스킬로 올립니다.

## 오류 대응과 실패 사례

도구는 실패해도 죽지 않고 `오류: …` 한 줄로 이유를 알립니다. 건너뛴 검색 출처, 못 구한 원문, 거부한 인용문은 결과와 기록에 그대로 남습니다. 서버의 대응 방식과 실제로 겪은 실패 사례(Zotero 동기화, citekey, 렌더링, 출판사 차단, API 한도, 주제에서 벗어난 후보 등)와 그 대응은 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)에 정리했습니다.

## 한계

- **원문은 합법적인 것만 엽니다.** Zotero 첨부 PDF와 검색 API가 알려 준 공개 원문만 씁니다. 유료 논문은 Zotero에 PDF를 넣어 두어야 전문을 봅니다. 없으면 "본문 발췌" 또는 "초록만"으로 떨어지고, 그렇다고 표시합니다.
- **쪽 번호**는 PDF에 쪽 레이블이 있으면 인쇄 쪽(예: p. 420)을, 없으면 PDF 쪽을 씁니다.
- **인용문 확인은 글자 대조입니다.** 원문에 그 문장이 있다는 것만 확인합니다. 그 문장이 주장을 정말 뒷받침하는지는 Claude의 판정이고, 최종 판단은 사람이 합니다.
- **공부 모드의 원전 후보**는 많이 인용됐거나 일찍 나온 문헌입니다. 개념을 처음 제안한 논문이 OpenAlex에 없거나 인용 정보가 적으면 빠질 수 있습니다. 읽는 논문의 참고문헌 층이 가장 정확합니다.
- **반박 문헌을 따로 찾지는 않습니다.** 검색은 문장과 가까운 구절을 고를 뿐이고, 반대 결과를 낸 논문이 후보에 들어왔을 때만 판정에서 반박으로 걸립니다. "반박 0"은 반박 문헌이 없다는 뜻이 아니라 이번 후보 중에 없었다는 뜻입니다.
- **원고 훑기**는 규칙 기반입니다. 놓치는 문장과 잘못 고르는 문장이 있으니 사람이 고릅니다.
- 한글 `.hwp`는 본문 텍스트만 읽습니다(표 안 글자 일부, 각주는 빠질 수 있음).

## 개발

```powershell
uv run pytest
```

테스트는 네트워크 없이 가짜 출처와 임시 볼트로 돕니다.

MIT License
