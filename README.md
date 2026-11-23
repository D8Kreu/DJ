# PaperTrail MCP

논문 원고에 들어간 수치와 인용이 **어디서 왔는지 기록하고, 원문·원자료와 다시 대조하는** MCP 서버입니다. 다른 검증 도구의 결과까지 한 장부에 모아 주장마다 검증 등급을 매기고, 연구 워크플로우를 돌릴 때마다 단계별 산출물을 남겨 실행 기록(주간 일지)도 만듭니다. 특정 학술지에 묶여 있지 않습니다.

Semantic Scholar · OpenAlex · Zotero · Obsidian MCP는 검색, 저장, 노트 작성을 맡습니다. PaperTrail은 그 도구들이 하지 않는 네 가지를 맡습니다.

| 빈자리 | PaperTrail이 하는 일 |
|---|---|
| AI가 요약한 수치가 원문과 다를 수 있다 | 주장마다 출처(문헌의 쪽·표, 또는 내 결과 CSV·엑셀의 행·열)를 등록하고 PDF·결과 파일과 기계적으로 대조 |
| 검증 도구가 흩어져 있고 결과가 남지 않는다 | 서지 검증(Crossref · OpenAlex)과 다른 검증 MCP의 판정을 주장 노트에 층으로 쌓고, 층끼리 결과가 다르면 "충돌"로 표시 |
| 워크플로우를 실제로 얼마나 썼는지 남지 않는다 | 실행마다 단계별 산출물을 기록하고, 산출물이 실제로 있는지 확인한 뒤 일지 한 줄 생성 |
| 투고 규정을 일일이 손으로 맞춘다 | 학술지 규정을 프로필(JSON)로 적어 두면 같은 엔진이 점검. 참고문헌은 Zotero의 CSL 스타일 1만여 개 중 무엇으로든 생성 |

API 키가 필요 없습니다. Zotero는 로컬 API로 읽기만 하고, Obsidian은 볼트 폴더에 노트를 직접 씁니다. 인터넷으로 나가는 것은 서지 검증(`pt_ref_verify`)이 Crossref와 OpenAlex에 보내는 DOI와 논문 제목뿐이고, 원고 내용과 결과 파일은 밖으로 나가지 않습니다.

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
| `PAPERTRAIL_JOURNAL` | 투고 학술지 프로필 | `generic` (기본), `jant`, `jpnt`, 직접 만든 이름 |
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
| `journal` | 투고 학술지 프로필. `generic`, `jant`, `jpnt`, 직접 만든 이름 | `generic` |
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
| `pt_status` | 설정, Zotero 연결, 학술지 프로필, 기록 건수, 이번 주 인정 횟수 | 읽기 전용 |
| `pt_init_vault` | PaperTrail 폴더와 Dataview 대시보드 생성 | 볼트 |
| `pt_run_start` | 실행 시작(목적, 원고, 반영 위치) | 볼트 |
| `pt_run_stage` | 단계 하나와 산출물 기록, 산출물 존재 확인 | 볼트 |
| `pt_run_finish` | 실행 마무리, 인정 여부 판정, 일지용 한 줄 | 볼트 |
| `pt_weekly_log` | 주간 표, 인정 횟수, 일지 docx 내보내기 | 볼트·docx |
| `pt_lit_note` | Zotero 항목의 문헌 노트 찾기/만들기 | 볼트 |
| `pt_data_lookup` | 결과 CSV·엑셀에서 값·통계 읽기 | 읽기 전용 |
| `pt_claim_add` | 주장과 근거 등록 + 즉시 원문·원자료 대조 | 볼트 |
| `pt_claim_verify` | 한 건 또는 전체 재검증 | 볼트 |
| `pt_claim_list` | 근거 장부 목록과 종합 등급 | 읽기 전용 |
| `pt_ref_verify` | 참고문헌이 실재하는지, 서지가 맞는지, 철회되지 않았는지 확인하고 빠진 서지 찾기 | 볼트, 인터넷(DOI·제목만) |
| `pt_external_check` | 다른 검증 MCP의 판정을 주장·문헌에 기록해 등급에 반영 | 볼트 |
| `pt_manuscript_audit` | 원고 → 장부: 근거 없는 수치, 인용·참고문헌 불일치, Zotero 누락. 장부 → 원고: 주장마다 반영됨 · 문장 바뀜 · 반영 안 됨 판정 | 볼트(점검 노트, 주장 노트) |
| `pt_journal_check` | 학술지 프로필에 따른 작성 규정 점검 | 읽기 전용 |
| `pt_journal_profile` | 학술지 프로필 목록·보기·만들기 | 볼트 |
| `pt_references` | Zotero → 원하는 학술지 형식의 참고문헌·본문 인용 표기 | 읽기 전용 |
| `pt_ai_declaration` | 생성형 AI 사용 내역 문구 초안 | 읽기 전용 |

산출물은 `종류:값` 문자열로 적습니다: `zotero:<citekey>`, `note:<노트 이름>`, `file:<절대 경로 또는 별칭:상대경로>`, `claim:<C-001>`, `query:<검색어와 결과 수>`.

MCP 프롬프트 3개도 함께 제공합니다: `evidence_cycle`(워크플로우 1회 수행), `verify_manuscript`(투고 전 점검), `weekly_report`(주간 일지 정리). 같은 내용의 스킬은 [skills/papertrail-evidence-cycle/SKILL.md](skills/papertrail-evidence-cycle/SKILL.md)에 있습니다.

## 검증 층: 다른 검증 도구와 함께 쓰기

"인용이 맞는가"는 한 가지 질문이 아닙니다. 질문마다 잘하는 도구가 다르므로, PaperTrail은 직접 할 수 있는 것은 하고 나머지는 다른 도구의 결과를 받아 한곳에 쌓습니다.

| 층 | 질문 | 누가 하나 | PaperTrail 도구 |
|---|---|---|---|
| 1. 서지 | 그 문헌이 실재하는가, 서지가 맞는가, 철회되지 않았는가 | PaperTrail이 Crossref · OpenAlex와 직접 대조. 별도 MCP로는 citecheck, refcheck-mcp | `pt_ref_verify` |
| 2. 원문 | 인용한 문장·수치가 원문 PDF에 있는가 | PaperTrail (Zotero PDF) | `pt_claim_add`, `pt_claim_verify` |
| 3. 원자료 | 원고의 수치가 내 결과 파일의 값과 같은가 | PaperTrail (CSV · 엑셀) | `pt_data_lookup`, `pt_claim_add` |
| 4. 뒷받침 | 그 문장이 정말 내 주장을 뒷받침하는가 | LLM 판정 도구: Starbuck, citefact. 또는 사람이 직접 | `pt_external_check` |
| 5. 평판 | 그 논문이 이후 연구에서 지지되었는가, 반박되었는가 | Scite (유료 구독) | `pt_external_check` |

2층은 문장이 원문에 **있다**는 것까지만 확인합니다. 그 문장이 주장을 **뒷받침한다**는 것(4층)은 다른 문제입니다. 그래서 `pt_external_check`로 다른 검증기의 판정을 주장에 기록하면, 주장 노트에 층별 결과가 표로 나오고 종합 등급이 정해집니다.

| 종합 등급 | 뜻 |
|---|---|
| ✅ 검증됨 | PaperTrail의 원문·원자료 대조를 통과 |
| 🟢 이중 검증 | 위에 더해, 독립된 검증기(또는 사람의 직접 확인)도 통과 |
| 🟠 충돌 | PaperTrail 대조는 통과했는데 다른 층이 실패(뒷받침하지 않음, 철회됨, 반박됨). 사람이 원문을 읽어야 함 |
| ❌ / ⬜ | 대조 실패 또는 아직 검증하지 않음 |

"충돌"이 이 결합으로 새로 가능해진 것입니다. 도구 하나만 쓰면 통과로 끝날 주장을, 서로 다른 질문을 하는 도구를 겹쳐서 걸러 냅니다. Obsidian 대시보드는 충돌 난 주장을 맨 위에 보여 줍니다.

### 함께 쓸 수 있는 검증 MCP

MCP 서버끼리는 서로를 직접 부르지 못합니다. Claude가 검증 MCP를 부르고, 받은 판정을 `pt_external_check(target, checker, verdict, detail)`로 PaperTrail에 넘깁니다. `evidence_cycle` 프롬프트와 스킬에 이 순서가 들어 있습니다.

| 도구 | 층 | 설치 | 비고 |
|---|---|---|---|
| [Starbuck](https://glama.ai/mcp/servers/tiagojct/starbuck) | 1, 4 | `"command": "uvx", "args": ["--from", "starbuck", "starbuck-mcp"]` | 참고문헌 존재·철회 확인, LLM으로 주장 뒷받침 판정. docx·LaTeX 지원 |
| [citecheck](https://arxiv.org/abs/2603.17339) | 1 | 논문과 저장소 참고 | 참고문헌 목록을 Crossref·PubMed·arXiv·Semantic Scholar와 대조하고 고침 |
| [citefact](https://github.com/hearthresearch/citefact) | 2, 4 | `uvx citefact check manuscript.md ...` (MCP가 아닌 CLI) | 인용문 축자 대조와 LLM 판정. 마크다운·저자-연도 방식 |
| [Scite](https://www.scite.ai/mcp) | 5 | 원격 서버 `https://api.scite.ai/mcp` | 지지·반박 인용 분류. 유료 구독 필요 |
| OpenAlex · Semantic Scholar MCP | 1 | 수업에서 설치한 것 | 인용 수, 후속 연구 확인에 사용 가능 |

이 저장소는 위 제3자 서버를 포함하지 않으며, 개발 과정에서 직접 실행해 검증하지도 않았습니다(각 프로젝트의 설명만 확인). 새로 나온 작은 프로젝트들이므로 설치 전에 코드를 확인하고, 알고 있는 진짜·가짜 문헌으로 먼저 시험하세요. 이 도구들이 없어도 1~3층은 PaperTrail만으로 동작하고, 4층은 사람이 원문을 읽고 `checker="직접 확인"`으로 기록할 수 있습니다.

## 사용 예

**내 결과 값을 원고에 쓰기 전에**

> "altitude_sigma_matlab_summary.csv에서 500 km의 sigma_SISRE_max_m을 읽어서, 원고 'JANT 2026 SISRE' 3절에 쓴 '0.940 m (G15)'의 근거로 등록해 줘."

`pt_data_lookup`이 파일에서 `0.939744929756407`을 읽고, `pt_claim_add`가 원고에 쓴 자릿수(소수 3자리)로 반올림해 `0.940`과 일치하는지 판정합니다. 나중에 계산을 다시 돌려 CSV가 바뀌면 `pt_claim_verify`가 원고에 남은 옛 수치를 "불일치"로 잡아냅니다.

**문헌에서 온 주장**

> "Wang 2021의 'two different cases are considered: the average-case and the worst-case' 문장을 근거로, 서론의 worst-case 투영 설명을 주장으로 등록해 줘."

Zotero에 첨부된 PDF에서 그 문장을 찾아 쪽 번호와 함께 "검증됨"으로 기록합니다. 원문에 없는 문장을 넣으면 "원문에서 찾지 못함"이 됩니다.

**투고 직전**

> "/verify_manuscript 로 D:/paper/JANT_draft_v3.docx 점검해 줘."

**투고본에 무엇이 반영됐는지 확인**

> "투고본 D:/paper/JANT_final.docx에 장부의 주장이 반영됐는지 확인해 줘."

`pt_manuscript_audit`이 주장마다 세 가지를 봅니다. 주장에 적힌 값이 원고에 있는가, 등록할 때 적은 문장과 비슷한 문장이 원고에 있는가, 문헌 주장이면 그 문헌이 참고문헌 목록에 있고 본문에서 인용되는가.

| 판정 | 뜻 |
|---|---|
| ✅ 반영됨 | 등록한 문장이 원고에 있고, 값과 인용도 맞음 |
| ⚠️ 문장 바뀜 | 값이나 인용은 있으나 문장이 등록 당시와 다르거나 찾지 못함. 또는 문장은 있는데 값이 바뀜 |
| ❌ 반영 안 됨 | 값도 문장도 인용도 없음. 문헌이 참고문헌 목록에만 남아 있으면 그것도 알려 줌 |

판정과 원고에서 찾은 문장, 그 문장이 속한 절, 확인한 파일 이름과 날짜가 주장 노트에 기록되고, 대시보드에 반영 현황이 나옵니다. "워크플로우 결과가 투고본에 쓰였다"를 보일 때 이 목록에서 캡쳐할 곳을 고르면 됩니다.

## 어느 학술지에나 쓰기

학술지마다 다른 것은 두 가지입니다. 참고문헌 형식과 작성 규정. PaperTrail은 둘을 따로 다룹니다.

### 참고문헌 형식: CSL 스타일 무엇이든

`pt_references(style="...")`에 CSL 스타일 ID를 주면 Zotero의 처리기가 그 형식으로 만듭니다. [zotero.org/styles](https://www.zotero.org/styles)에 있는 1만여 개가 모두 됩니다. Zotero에 설치되지 않은 스타일은 Zotero가 받아 옵니다.

| 예 | `style` |
|---|---|
| IEEE | `ieee` |
| APA 7판 | `apa` |
| Nature | `nature` |
| Elsevier (Harvard) | `elsevier-harvard` |
| AIAA | `american-institute-of-aeronautics-and-astronautics` |
| 한국항행학회논문지 (CSL 없음, 내장) | `jant` |
| JPNT (CSL 없음, 내장) | `jpnt` |

번호식 스타일은 준 순서(= 본문 인용 순서)대로 번호를 다시 매기고, 저자-연도식은 알파벳순으로 정렬합니다. `style`을 비우면 학술지 프로필에 적힌 형식을 씁니다.

### 작성 규정: 학술지 프로필

프로필은 한 학술지의 규정을 값으로 적은 JSON입니다. 내장 프로필은 네 개입니다.

| 프로필 | 내용 |
|---|---|
| `generic` (기본) | 학술지를 정하지 않아도 되는 공통 점검: 본문 인용과 참고문헌의 양방향 대조, 번호 연속성, 본문에서 언급되지 않은 그림·표, 캡션 없는 그림·표 |
| `ieee` | IEEE Transactions 공통 템플릿: 번호식 인용과 인용 순서, 초록 150~250단어(인용 금지), Index Terms, 로마 숫자 장 번호, 참고문헌은 CSL `ieee`. 학술지별 세부 규정은 따로 확인 |
| `jant` | 한국항행학회논문지: 국문 요약 1,000자, Abstract 200단어, Key words, 로마 숫자 장 번호, 번호식 인용과 인용 순서, 영문 참고문헌, 국·영문 캡션 짝, 단위 띄어쓰기 |
| `jpnt` | JPNT: 필수 절, 저자-연도 인용, Fig./Table/Eq. 표기, 알파벳순 참고문헌, AI 사용 선언 절 |

다른 학술지에 투고할 때는 프로필을 하나 만듭니다. Claude에게 이렇게 말하면 됩니다.

> "〈학술지 이름〉 투고 규정을 찾아 읽고 PaperTrail 프로필로 만들어 줘. 규정에서 확인한 항목만 넣어."

Claude가 규정을 읽고 `pt_journal_profile(action="save", name=..., settings=...)`를 부릅니다. 직접 쓸 수도 있습니다.

```json
{
  "extends": "ieee",
  "label": "〈투고할 IEEE 학술지 이름〉",
  "source": "〈규정을 확인한 곳과 날짜〉",
  "keywords": { "min": 3, "max": 8 },
  "ref_rules": { "need_doi_or_url": true }
}
```

`extends`로 내장 프로필을 물려받고 다른 부분만 적습니다. 위의 키워드 개수와 DOI 규칙은 적는 방법을 보여 주는 값이므로, 실제 값은 그 학술지의 최신 규정에서 확인해 넣으세요. 프로필은 볼트의 `13. PaperTrail/Journals/<이름>.json`에 저장되고, 파일을 다른 사람에게 주면 같은 점검을 그대로 쓸 수 있습니다. 쓸 수 있는 키는 `pt_journal_profile(action="show", name="jant")`로 내장 프로필을 열어 보면 알 수 있습니다.

| 키 | 뜻 |
|---|---|
| `citation` | `numbered`, `author-year`, `auto`(참고문헌 목록 모양으로 판단) |
| `reference` | `formatter`(`csl` · `jant` · `jpnt`), `csl`(스타일 ID), `order`(`citation` · `alphabetical` · `auto`) |
| `abstract`, `abstract_local` | 요약 표지 정규식, 단어 수·글자 수 상한 |
| `keywords` | 개수 범위, 첫 글자 대문자, 영문 전용 |
| `required_sections` | 반드시 있어야 하는 제목의 정규식 목록 |
| `headings` | 장 번호(`roman` · `arabic`), 절 번호(`dash` 2-1 · `dot` 2.1) |
| `captions.bilingual`, `unit_space`, `sentence_start`, `abbreviations` | 국·영문 캡션 짝, 단위 띄어쓰기, 숫자로 시작하는 문장, 약어 정의 |
| `wording` | 본문에서 찾을 금지 표기(정규식과 안내문) |
| `ref_rules` | 영문 전용, et al. 금지, Vol./No. 대문자, DOI 표기 형식 |
| `ai_policy` | 생성형 AI 규정: 선언 필수, 조항 없음, 모름 |

근거 추적, 서지 검증, 실행 기록은 학술지와 무관하게 동작합니다. 원고는 한국어와 영어 모두 읽습니다.

## 수업 실습과 다른 점

| | 수업 실습 | PaperTrail을 더했을 때 |
|---|---|---|
| 요약의 정확성 | 사람이 원문을 열어 하나씩 대조(9주차) | 인용문·수치를 PDF와 자동 대조, 결과는 노트에 남음 |
| 내 실험 결과 | 워크플로우 밖 | CSV의 행·열을 근거로 등록, 재계산 후 불일치 검출 |
| Obsidian 노트 | 논문 1편 = 노트 1개 | 주장 단위 노트가 원고·문헌·개념을 잇는 그래프 |
| 사용 기록 | 캡쳐를 모아 수동 작성 | 실행마다 자동 기록, 산출물 존재 확인, docx 내보내기 |
| 투고 형식 | 다루지 않음 | 학술지 규정을 프로필로 적어 점검, CSL 스타일 무엇으로든 참고문헌 생성 |
| 검증 도구 | 다루지 않음 | 서지 검증과 다른 검증 MCP의 판정을 주장 단위로 쌓아 등급화, 층끼리 다르면 충돌 표시 |

## 한계와 실패 사례

만들고 써 보면서 확인한 것들입니다.

- **PDF의 수식과 표는 대조가 잘 안 된다.** PDF에서 뽑은 텍스트는 수식 기호가 깨지고, 표 안의 숫자는 줄이 섞입니다. 수식이 들어간 문장을 `quote`로 넣으면 "찾지 못함"이 나옵니다. 수식이 없는 문장을 인용문으로 쓰고, 표의 값은 `value`만 주어 "부분 확인"으로 받은 뒤 직접 확인해야 합니다.
- **스캔본 PDF는 읽지 못한다.** 텍스트 층이 없으면 "미검증"으로 남깁니다.
- **수치 추출은 어림 규칙이다.** `pt_manuscript_audit`은 소수, 단위 붙은 수, 천 단위 쉼표 수만 후보로 봅니다. 단위 없는 정수(위성 27기 등)는 놓치고, 식 안의 계수를 수치로 잡기도 합니다.
- **인용 대조는 제1저자 성과 연도만 본다.** 같은 성·같은 해의 다른 논문은 구분하지 못합니다.
- **Zotero 서지가 틀리면 참고문헌도 틀린다.** Zotero가 온라인 공개 연도(2021)를 저장한 논문이 인쇄본 연도(2022)와 달라 본문 인용 연도가 어긋난 경우가 있었습니다. 권·쪽이 비어 있으면 결과에도 빠지며, 빠진 필드를 따로 알려 줍니다.
- **반영 판정의 문장 대조는 글자 유사도다.** 많이 풀어 쓴 문장, 등록은 한국어로 하고 원고는 영어로 쓴 문장은 찾지 못해 "문장 바뀜"으로 나옵니다(이때는 값과 인용으로만 판정). "500"처럼 흔한 값은 다른 문장의 값과 겹칠 수 있습니다. "반영됨"은 문장이 원고에 있다는 뜻이지 그 문장이 옳다는 뜻이 아닙니다.
- **실행 중인 서버가 있으면 `uv run`의 재설치가 막힌다.** Windows에서 Claude 앱이 서버를 띄운 상태로 `pyproject.toml`을 고치면, 같은 가상환경의 실행 파일이 잠겨 `uv run`이 실패합니다. 개발 중에는 `uv run --no-sync pytest`를 쓰고, 앱을 다시 시작하면 재설치가 끝납니다.
- **한글(.hwp) 원고는 직접 읽지 못한다.** PDF나 docx로 내보내야 합니다. 2단 편집 PDF는 문단 순서가 섞여 요약·캡션 판정이 틀릴 수 있어 docx가 더 정확합니다.
- **JANT 참고문헌의 제목 대소문자와 기울임체는 손으로 맞춘다.** 제목을 문장형으로 자동 변환하면 고유명사(Kalman, Galileo)가 깨지므로, Title Case로 보이는 항목을 알려 주기만 합니다.
- **글꼴, 여백, 그림 해상도, 캡션 위치는 점검하지 못한다.**
- **서지 검증은 Crossref와 OpenAlex에 등록된 문헌만 확인한다.** 학술대회 논문, 보고서, 단행본은 "등록 안 됨"으로 나오는 일이 흔하고, 이는 문헌이 없다는 뜻이 아닙니다. OpenAlex가 저자 이름을 성-이름 순서로 적은 논문에서 제1저자 불일치로 잘못 판정한 적이 있어 이름 전체에서 성을 찾도록 고쳤습니다. Zotero에는 한글로, 데이터베이스에는 영문으로 적힌 국내 논문은 제목·저자를 글자로 비교할 수 없어 "비교하지 않음"으로 알리고 판정에서 뺍니다.
- **온라인 공개 연도와 인쇄본 연도가 다른 논문이 많다.** 실제 라이브러리 7건 중 2건이 그랬습니다. 어느 쪽을 쓸지는 학술지 관행에 따라 사람이 정합니다.
- **외부 검증기의 판정은 받은 대로 기록할 뿐이다.** PaperTrail은 그 검증기가 옳은지 확인하지 않습니다. LLM 판정 도구는 틀릴 수 있으므로 "충돌"은 실패가 아니라 사람이 읽어 보라는 신호입니다.
- **CSL 참고문헌은 글자 모양이 빠진 일반 텍스트다.** 기울임체는 반영되지 않고, Zotero가 실행 중이어야 합니다.
- **프로필 점검은 프로필에 적은 만큼만 한다.** 규정을 잘못 옮겨 적으면 점검도 틀립니다. 내장 프로필 외에는 직접 확인한 규정만 넣으세요. 내장 `ieee`도 공통 템플릿 기준이라 학술지별 규정과 다를 수 있습니다.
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
