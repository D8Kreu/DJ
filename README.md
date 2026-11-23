# PaperTrail MCP

논문 원고에 들어간 수치와 인용이 **어디서 왔는지 기록하고, 원문·원자료와 다시 대조하는** MCP 서버입니다. 연구 워크플로우를 돌릴 때마다 단계별 산출물을 남겨 실행 기록(주간 일지)도 만들어 줍니다.

Semantic Scholar · OpenAlex · Zotero · Obsidian MCP는 검색, 저장, 노트 작성을 맡습니다. PaperTrail은 그 도구들이 하지 않는 세 가지만 맡습니다.

| 빈자리 | PaperTrail이 하는 일 |
|---|---|
| AI가 요약한 수치가 원문과 다를 수 있다 | 주장마다 출처(문헌의 쪽·표, 또는 내 결과 CSV의 행·열)를 등록하고 PDF·CSV와 기계적으로 대조 |
| 워크플로우를 실제로 얼마나 썼는지 남지 않는다 | 실행마다 단계별 산출물을 기록하고, 산출물이 실제로 있는지 확인한 뒤 일지 한 줄 생성 |
| 투고 규정을 일일이 손으로 맞춘다 | Zotero 서지 → 투고 학술지 형식(JANT · JPNT) 참고문헌 변환, 원고의 규정 위반 점검 |

API 키가 필요 없습니다. Zotero는 로컬 API로 읽기만 하고, Obsidian은 볼트 폴더에 노트를 직접 씁니다.

## 워크플로우 (이 한 바퀴가 "1회")

```
 목적 한 줄            ① 검색              ② 수집            ③ 정리                 ④ 산출·검증
(예: 서론 2문단의  →  Semantic Scholar  →  Zotero 저장   →  문헌 노트 + 주장 노트  →  원고 반영,
 SISRE 근거 확보)     OpenAlex · KISTI     (Zotero MCP)     (Obsidian + PaperTrail)   원문·CSV와 대조
                          │                    │                    │                      │
 pt_run_start        pt_run_stage         pt_run_stage         pt_lit_note            pt_claim_verify
                       (search)             (collect)          pt_claim_add           pt_run_stage(output)
                                                               pt_run_stage(note)     pt_run_finish
```

`pt_run_finish`는 네 단계 모두에 **확인된 산출물**이 있을 때만 그 실행을 1회로 인정합니다. Zotero에 없는 citekey, 볼트에 없는 노트, 없는 파일을 산출물로 적으면 인정되지 않습니다.

Obsidian에는 다음 구조가 생깁니다. 그래프 뷰에서 원고를 중심으로 주장이 모이고, 주장이 문헌(Zotero 링크 포함)과 개념 노트로 이어집니다.

```
원고 노트 ◄── 주장 노트(C-001) ──► 문헌 노트 ──► Zotero 항목 · PDF
   ▲              │   └──► 개념 노트(Overbounding, SISRE …)
   └── 실행 노트(R-20261123-01) ──► 주간 사용일지
```

## 설치

필요한 것: [uv](https://docs.astral.sh/uv/), Git, Zotero 7 이상(실행 중), Obsidian 볼트. Better BibTeX와 Dataview 플러그인이 있으면 좋습니다. Python은 uv가 알아서 준비합니다.

Zotero에서 **설정 → 고급 → "이 컴퓨터의 다른 응용 프로그램이 Zotero와 통신하도록 허용"**을 켭니다.

### 방법 1. 설정 한 블록으로 설치 (권장)

저장소를 내려받을 필요가 없습니다. Claude Desktop의 `claude_desktop_config.json`(`%APPDATA%\Claude\`)의 `mcpServers`에 아래를 넣고 볼트 경로만 바꾼 뒤 앱을 다시 시작합니다. 처음 실행할 때 uv가 저장소에서 받아 설치합니다.

```json
"papertrail": {
  "command": "uvx",
  "args": ["--from", "git+https://github.com/D8Kreu/DJ", "papertrail-mcp"],
  "env": {
    "PAPERTRAIL_VAULT": "C:/Users/me/Documents/MyVault"
  }
}
```

Claude Code에서는 다음 한 줄입니다.

```powershell
claude mcp add papertrail --env PAPERTRAIL_VAULT=C:/Users/me/Documents/MyVault -- uvx --from git+https://github.com/D8Kreu/DJ papertrail-mcp
```

새 버전을 받으려면 `uvx --refresh --from git+https://github.com/D8Kreu/DJ papertrail-mcp`를 한 번 실행합니다.

환경 변수로 줄 수 있는 설정은 다음과 같습니다. 필수는 `PAPERTRAIL_VAULT` 하나입니다.

| 환경 변수 | 뜻 | 예 |
|---|---|---|
| `PAPERTRAIL_VAULT` | Obsidian 볼트 폴더 (필수) | `D:/Obsidian/MyVault` |
| `PAPERTRAIL_JOURNAL_STYLE` | 투고 학술지 스타일 | `jant` (기본), `jpnt` |
| `PAPERTRAIL_DATA_ROOTS` | 결과 폴더 별칭. `이름=경로`를 `;`로 구분 | `pod=C:/research/pod;sim=D:/sim` |
| `PAPERTRAIL_DIR` | 볼트 안에서 PaperTrail이 쓰는 폴더 | `13. PaperTrail` (기본) |
| `PAPERTRAIL_STUDENT_NAME`, `PAPERTRAIL_LOG_FORM`, `PAPERTRAIL_LOG_DIR` | 주간 일지 docx 내보내기용 이름, 서식 파일, 저장 폴더 | |
| `PAPERTRAIL_LEDGER_DIR` | 기록 장부 폴더 이름 | `.papertrail` (기본) |
| `PAPERTRAIL_CONFIG` | 설정 파일 경로를 직접 지정 | `C:/Users/me/papertrail.json` |
| `ZOTERO_BASE` | Zotero 로컬 API 주소 | `http://localhost:23119` (기본) |

폴더 구조나 단계 이름처럼 더 세밀한 설정은 설정 파일로 합니다. [papertrail.config.example.json](papertrail.config.example.json)을 `~/.papertrail/config.json`(Windows는 `C:\Users\<이름>\.papertrail\config.json`)으로 복사해 고치면 됩니다. 우선순위는 환경 변수 > `PAPERTRAIL_CONFIG` 파일 > 저장소 폴더의 `papertrail.config.json` > `~/.papertrail/config.json` > 기본값입니다.

| 설정 파일 키 | 뜻 | 기본값 |
|---|---|---|
| `vault` | Obsidian 볼트 폴더 | (필수) |
| `pt_dir` | PaperTrail이 노트를 쓰는 폴더 | `13. PaperTrail` |
| `lit_dirs` | 기존 문헌 노트를 찾을 폴더들 | `2. Paper Review/서머리`, `3. Zotero` |
| `lit_stub_dir` | 문헌 노트가 없을 때 새로 만들 폴더 | `3. Zotero` |
| `manuscript_dir` | 원고 노트를 새로 만들 폴더 | `7. Paper Work` |
| `stages` | 워크플로우 단계(모두 있어야 1회) | 검색 → Zotero 수집 → Obsidian 정리 → 산출·검증 |
| `weekly_cap` | 주당 인정 상한 | 10 |
| `data_roots` | 결과 폴더 별칭 `{"pod": "C:/research/pod"}` | 비어 있음 |
| `ledger_dir` | 기록 장부 폴더 이름 | `.papertrail` |
| `log_form_docx`, `log_export_dir`, `student_name`, `course_weeks` | 주간 일지 docx 내보내기용 | 비어 있음 |
| `journal_style` | 투고 대상 학술지. `jant` 또는 `jpnt` | `jant` |
| `journal_abbrev` | 학술지 약어(`jpnt`에서만 사용) | JPNT, GPS Solut. 등 |

### 방법 2. 저장소를 내려받아 쓰기 (코드를 고칠 때)

```powershell
git clone https://github.com/D8Kreu/DJ papertrail-mcp
```

```powershell
cd papertrail-mcp; uv sync
```

```powershell
Copy-Item papertrail.config.example.json papertrail.config.json
```

`papertrail.config.json`의 `vault`를 고친 뒤, Claude 설정에는 이렇게 등록합니다.

```json
"papertrail": {
  "command": "uv",
  "args": ["run", "--directory", "C:\\path\\to\\papertrail-mcp", "papertrail-mcp"]
}
```

### 설치 확인

Claude에게 "pt_status 실행해 줘"라고 하면 설정 출처, 볼트, Zotero 연결 상태가 나옵니다. 처음 한 번 `pt_init_vault`로 폴더와 대시보드를 만듭니다.

### 여러 컴퓨터에서 같은 기록을 이어 쓰려면

PaperTrail은 서버에 아무것도 저장하지 않습니다. 기록은 모두 볼트 안에 있으므로 아래 세 가지가 컴퓨터마다 같아야 합니다.

| 무엇 | 어떻게 맞추나 |
|---|---|
| 볼트와 기록 장부 | 볼트를 Dropbox·OneDrive·Git 등으로 동기화합니다. 장부는 `13. PaperTrail/.papertrail/ledger.json`에 있습니다. Obsidian Sync는 점으로 시작하는 폴더를 옮기지 않으므로, Obsidian Sync를 쓴다면 `PAPERTRAIL_LEDGER_DIR`을 `_papertrail`처럼 바꾸고 JSON 파일 동기화를 켜야 합니다. |
| Zotero 서지와 PDF | Zotero 계정 동기화로 서지가 따라옵니다. PDF를 별도 폴더로 옮겨 두었다면(ZotMoov 등) 그 폴더도 동기화해야 원문 대조가 됩니다. |
| 결과 파일 | 컴퓨터마다 위치가 달라도 되도록 `data_roots` 별칭을 씁니다. 연구실 PC에서 `pod=C:/research/pod`, 노트북에서 `pod=D:/sync/pod`로 두면, `pod:results/summary.csv`로 등록한 근거가 양쪽에서 검증됩니다. 절대 경로로 등록해도 별칭 폴더 아래에 있으면 별칭으로 저장됩니다. |

## 도구

| 도구 | 하는 일 | 쓰기 |
|---|---|---|
| `pt_status` | 설정, Zotero 연결, 기록 건수, 이번 주 인정 횟수 | 읽기 전용 |
| `pt_init_vault` | PaperTrail 폴더와 Dataview 대시보드 생성 | 볼트 |
| `pt_run_start` | 실행 시작(목적, 원고, 반영 위치) | 볼트 |
| `pt_run_stage` | 단계 하나와 산출물 기록, 산출물 존재 확인 | 볼트 |
| `pt_run_finish` | 실행 마무리, 인정 여부 판정, 일지용 한 줄 | 볼트 |
| `pt_weekly_log` | 주간 표, 인정 횟수, 일지 docx 내보내기 | 볼트·docx |
| `pt_lit_note` | Zotero 항목의 문헌 노트 찾기/만들기 | 볼트 |
| `pt_data_lookup` | 결과 CSV에서 값·통계 읽기 | 읽기 전용 |
| `pt_claim_add` | 주장과 근거 등록 + 즉시 검증 | 볼트 |
| `pt_claim_verify` | 한 건 또는 전체 재검증 | 볼트 |
| `pt_claim_list` | 근거 장부 목록 | 읽기 전용 |
| `pt_manuscript_audit` | 근거 없는 수치, 인용·참고문헌 불일치, Zotero 누락 | 볼트(점검 노트) |
| `pt_journal_check` | 투고 학술지 작성 규정 점검 | 읽기 전용 |
| `pt_references` | Zotero → 투고 학술지 형식 참고문헌·본문 인용 표기 | 읽기 전용 |
| `pt_ai_declaration` | 생성형 AI 사용 내역 문구 초안 | 읽기 전용 |

산출물은 `종류:값` 문자열로 적습니다: `zotero:<citekey>`, `note:<노트 이름>`, `file:<절대 경로>`, `claim:<C-001>`, `query:<검색어와 결과 수>`.

MCP 프롬프트 3개도 함께 제공합니다: `evidence_cycle`(워크플로우 1회 수행), `verify_manuscript`(투고 전 점검), `weekly_report`(주간 일지 정리). 같은 내용의 스킬은 [skills/papertrail-evidence-cycle/SKILL.md](skills/papertrail-evidence-cycle/SKILL.md)에 있습니다.

## 사용 예

**내 결과 값을 원고에 쓰기 전에**

> "altitude_sigma_matlab_summary.csv에서 500 km의 sigma_SISRE_max_m을 읽어서, 원고 'JANT 2026 SISRE' 3절에 쓴 '0.940 m (G15)'의 근거로 등록해 줘."

`pt_data_lookup`이 파일에서 `0.939744929756407`을 읽고, `pt_claim_add`가 원고에 쓴 자릿수(소수 3자리)로 반올림해 `0.940`과 일치하는지 판정합니다. 나중에 계산을 다시 돌려 CSV가 바뀌면 `pt_claim_verify`가 원고에 남은 옛 수치를 "불일치"로 잡아냅니다.

**문헌에서 온 주장**

> "Wang 2021의 'two different cases are considered: the average-case and the worst-case' 문장을 근거로, 서론의 worst-case 투영 설명을 주장으로 등록해 줘."

Zotero에 첨부된 PDF에서 그 문장을 찾아 쪽 번호와 함께 "검증됨"으로 기록합니다. 원문에 없는 문장을 넣으면 "원문에서 찾지 못함"이 됩니다.

**투고 직전**

> "/verify_manuscript 로 D:/paper/JANT_draft_v3.docx 점검해 줘."

## 지원하는 학술지 스타일

`journal_style` 설정이나 도구의 `style` 인자로 고릅니다.

| | `jant` (기본값) | `jpnt` |
|---|---|---|
| 학술지 | 한국항행학회논문지 (Journal of Advanced Navigation Technology) | Journal of Positioning, Navigation, and Timing |
| 본문 인용 | 번호식 `[1]`, `[2], [4]`, `[2]-[5]`. 처음 인용한 순서대로 번호 | 저자-연도 `(Wang et al. 2022)` |
| 참고문헌 순서 | 인용 순서, 인용한 것만 | 제1저자 성 알파벳순 |
| 참고문헌 형식 | `K. Wang, A. El-Mowafy, and C. Rizos, “Title,” Journal, Vol. 26, No. 1, pp. 1-13, Jan. 2022. DOI: https://doi.org/…` | `Wang, K., El-Mowafy, A., & Rizos, C. 2022, Title, Journal, 26, 32. https://doi.org/…` |
| 저자 수 | 7명까지 모두, 8명 이상은 앞 6명 + … + 마지막 저자 | 5명까지 모두, 6명 이상은 5명 + et al. |
| 점검 항목 | 국문 요약 1,000자, Abstract 200단어, Key words, 로마 숫자 장 번호, 인용 순서, 영문 참고문헌, 국·영문 캡션 짝, 단위 띄어쓰기 | 필수 절, 저자-연도 인용, Fig./Table/Eq. 표기, 알파벳순, AI 사용 선언 절 |
| 규정 출처 | koni.or.kr 논문작성요령, 2026년 10월호 게재 논문 | jpnt.org 투고 규정(2025-07-02 개정), 2026년 3월호 게재 논문 |

다른 학술지를 추가하려면 `jant.py`처럼 `format_reference`와 `build_reference_list`를 가진 모듈을 만들고 `styles.py`에 등록한 뒤, `manuscript.py`에 점검 함수를 더합니다.

## 수업 실습과 다른 점

| | 수업 실습 | PaperTrail을 더했을 때 |
|---|---|---|
| 요약의 정확성 | 사람이 원문을 열어 하나씩 대조(9주차) | 인용문·수치를 PDF와 자동 대조, 결과는 노트에 남음 |
| 내 실험 결과 | 워크플로우 밖 | CSV의 행·열을 근거로 등록, 재계산 후 불일치 검출 |
| Obsidian 노트 | 논문 1편 = 노트 1개 | 주장 단위 노트가 원고·문헌·개념을 잇는 그래프 |
| 사용 기록 | 캡쳐를 모아 수동 작성 | 실행마다 자동 기록, 산출물 존재 확인, docx 내보내기 |
| 투고 형식 | 다루지 않음 | 학술지 규정을 코드로 옮겨 점검 |

## 한계와 실패 사례

만들고 써 보면서 확인한 것들입니다.

- **PDF의 수식과 표는 대조가 잘 안 된다.** PDF에서 뽑은 텍스트는 수식 기호가 깨지고, 표 안의 숫자는 줄이 섞입니다. 수식이 들어간 문장을 `quote`로 넣으면 "찾지 못함"이 나옵니다. 수식이 없는 문장을 인용문으로 쓰고, 표의 값은 `value`만 주어 "부분 확인"으로 받은 뒤 직접 확인해야 합니다.
- **스캔본 PDF는 읽지 못한다.** 텍스트 층이 없으면 "미검증"으로 남깁니다.
- **수치 추출은 어림 규칙이다.** `pt_manuscript_audit`은 소수, 단위 붙은 수, 천 단위 쉼표 수만 후보로 봅니다. 단위 없는 정수(위성 27기 등)는 놓치고, 식 안의 계수를 수치로 잡기도 합니다.
- **인용 대조는 제1저자 성과 연도만 본다.** 같은 성·같은 해의 다른 논문은 구분하지 못합니다.
- **Zotero 서지가 틀리면 참고문헌도 틀린다.** Zotero가 온라인 공개 연도(2021)를 저장한 논문이 인쇄본 연도(2022)와 달라 본문 인용 연도가 어긋난 경우가 있었습니다. 권·쪽이 비어 있으면 결과에도 빠지며, 빠진 필드를 따로 알려 줍니다.
- **한글(.hwp) 원고는 직접 읽지 못한다.** PDF나 docx로 내보내야 합니다. 2단 편집 PDF는 문단 순서가 섞여 요약·캡션 판정이 틀릴 수 있어 docx가 더 정확합니다.
- **JANT 참고문헌의 제목 대소문자와 기울임체는 손으로 맞춘다.** 제목을 문장형으로 자동 변환하면 고유명사(Kalman, Galileo)가 깨지므로, Title Case로 보이는 항목을 알려 주기만 합니다.
- **글꼴, 여백, 그림 해상도, 캡션 위치는 점검하지 못한다.**
- **MCP Python SDK 2.x에서 이름이 바뀌었다.** 1.x 예제의 `from mcp.server.fastmcp import FastMCP`는 2.x에서 `from mcp.server.mcpserver import MCPServer`입니다. 이 프로젝트는 `mcp>=2,<3`에 맞춰져 있습니다.
- **검증됨이 "주장이 옳다"는 뜻은 아니다.** 원문에 그 문장이 있고 파일에 그 값이 있다는 것까지만 확인합니다. 그 문장을 그 맥락에 써도 되는지는 사람이 판단합니다.

## 생성형 AI 사용과 학술지 규정

학술지마다 규정이 다릅니다. JPNT는 생성형 AI를 문장의 명료성·문법·구조 개선에만 허용하고, 데이터·분석·결과·결론 생성을 금지하며, 사용했다면 선언 절을 요구합니다(투고 규정 7.13, 윤리규정 15조). JANT의 논문투고요령·윤리규정·연구윤리 건전성 관리 지침에서는 생성형 AI 조항을 찾지 못했습니다(2026년 11월 확인). 조항이 없어도 위조·변조·표절 금지는 그대로 적용됩니다. PaperTrail은 가장 엄격한 쪽에 맞춰, AI가 과학적 내용을 만들지 않는 범위에서 쓰도록 만들었습니다. 수치는 사람이 계산한 결과 파일에서 읽어 오고, 문헌 내용은 원문과 대조만 합니다. `pt_ai_declaration`의 초안은 실제 사용 내용과 일치할 때만 쓰십시오.

## 개발

```powershell
uv run pytest
```

테스트는 임시 볼트와 가짜 Zotero를 쓰므로 실제 자료를 건드리지 않습니다. 이 서버를 만들 때 쓴 프롬프트 전문은 [docs/BUILD_PROMPT.md](docs/BUILD_PROMPT.md)에 있습니다.

## 라이선스

MIT
