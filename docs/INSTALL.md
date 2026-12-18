# 처음 쓰는 사람을 위한 설치 안내 (Windows)

MCP를 한 번도 써 보지 않은 사람이 SourceAnchor를 Claude 데스크톱 앱에서 쓰기까지의 절차입니다. 30분 정도 걸립니다. 꼭 넣어야 하는 설정은 **Obsidian 볼트 경로 하나**뿐입니다.

> macOS도 순서는 같습니다. 경로만 다릅니다(아래 각 단계의 "macOS" 참고).

## 0. 무엇을 설치하나

| 프로그램 | 왜 필요한가 | 필수 |
|---|---|---|
| Claude 데스크톱 앱 | SourceAnchor를 부르는 AI | ✅ |
| uv | SourceAnchor(파이썬 프로그램)를 실행 | ✅ |
| Git | 코드를 내려받기 | ✅ (zip으로 받으면 없어도 됨) |
| Zotero 7 이상 | 내 논문 라이브러리. SourceAnchor가 PDF를 읽음 | ✅ |
| Obsidian | 노트가 쌓이는 곳 | ✅ |
| Zotero MCP | 논문을 Zotero에 저장·하이라이트 | 권장 |
| Better BibTeX (Zotero 플러그인) | citekey를 정확하게 | 선택 |
| Edge 또는 Chrome | 한 장 요약 그림을 PNG로 | 선택 (Windows에는 Edge가 기본으로 있음) |

## 1. 준비물 설치

1. **Claude 데스크톱 앱**: claude.ai/download 에서 받아 설치하고 로그인합니다.
2. **Zotero**: zotero.org 에서 받아 설치합니다. 논문 몇 편(PDF 포함)이 들어 있으면 시험하기 좋습니다.
3. **Obsidian**: obsidian.md 에서 받아 설치합니다. 노트를 쌓을 폴더를 하나 정해 "볼트(vault)"로 엽니다. 이미 쓰는 볼트가 있으면 그것을 써도 됩니다.
4. **uv**: PowerShell을 열고 다음을 붙여 넣습니다.

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

   설치가 끝나면 **PowerShell 창을 닫았다가 새로 열고** `uv --version`으로 확인합니다. uv는 보통 `C:\Users\<사용자>\.local\bin\uv.exe`에 설치됩니다.
5. **Git**: PowerShell에서 다음을 실행합니다. 또는 git-scm.com 에서 받습니다.

   ```powershell
   winget install --id Git.Git -e
   ```

## 2. SourceAnchor 내려받기

**한글과 빈칸이 없는 경로**에 받는 것이 안전합니다(예: `C:\mcp\sourceanchor`).

```powershell
mkdir C:\mcp
cd C:\mcp
git clone https://github.com/D8Kreu/DJ sourceanchor
cd sourceanchor
uv sync
```

`uv sync`가 필요한 파이썬과 라이브러리를 알아서 받습니다. 처음에는 1~2분 걸립니다.

> Git 없이 받으려면 GitHub 저장소 화면의 **Code → Download ZIP**으로 받아 `C:\mcp\sourceanchor`에 풀고, 그 폴더에서 `uv sync`만 실행합니다.

## 3. SourceAnchor 설정 (볼트 경로 하나)

```powershell
copy sourceanchor.config.example.json sourceanchor.config.json
notepad sourceanchor.config.json
```

메모장에서 `"vault"` 줄만 고치고 저장합니다.

```json
"vault": "C:/Users/me/Documents/MyVault",
```

- 경로는 **슬래시(`/`)** 로 씁니다. 역슬래시(`\`)를 쓰려면 `\\`처럼 두 번 써야 합니다.
- 볼트 경로는 Obsidian에서 볼트로 연 폴더입니다. 탐색기에서 그 폴더를 열고 주소창을 복사하면 됩니다.
- 나머지 줄은 그대로 둬도 됩니다. 키는 모두 선택입니다(6단계).
- 이 파일은 `.gitignore`에 들어 있어 GitHub에 올라가지 않습니다.

## 4. Zotero 설정

1. Zotero를 켭니다. SourceAnchor를 쓰는 동안에는 **켜 두어야** 합니다.
2. **편집 > 설정 > 고급**에서 **"이 컴퓨터의 다른 응용 프로그램이 Zotero와 통신하도록 허용"** 을 켭니다.
3. (선택) **도구 > 플러그인**에서 Better BibTeX를 설치합니다.

## 5. Claude 앱에 등록

1. Claude 앱에서 **설정 → 개발자 → 설정 편집(Edit Config)** 을 누릅니다. `claude_desktop_config.json` 파일이 있는 폴더가 열립니다. 보통 `%APPDATA%\Claude\`입니다(macOS: `~/Library/Application Support/Claude/`).
2. 그 파일을 메모장으로 열어 `mcpServers` 안에 `sourceanchor`를 넣습니다.

   **파일이 비어 있거나 `mcpServers`가 없을 때**:

   ```json
   {
     "mcpServers": {
       "sourceanchor": {
         "command": "uv",
         "args": ["run", "--directory", "C:/mcp/sourceanchor", "sourceanchor-mcp"]
       }
     }
   }
   ```

   **이미 다른 서버가 있을 때**: 기존 서버 항목 끝의 `}` 뒤에 **쉼표**를 찍고 `"sourceanchor": { … }`를 이어 붙입니다. 쉼표 하나만 틀려도 모든 MCP가 안 뜨니, 저장 전에 jsonlint.com 같은 곳에 붙여 넣어 확인하면 안전합니다.

3. 설정 파일 대신 여기서 볼트 경로를 줄 수도 있습니다. 그러면 3단계를 건너뛰어도 됩니다.

   ```json
   "sourceanchor": {
     "command": "uv",
     "args": ["run", "--directory", "C:/mcp/sourceanchor", "sourceanchor-mcp"],
     "env": { "SOURCEANCHOR_VAULT": "C:/Users/me/Documents/MyVault" }
   }
   ```

4. **Claude 앱을 완전히 종료**한 뒤 다시 켭니다. 창만 닫으면 트레이에 남아 있으니, 작업 표시줄 트레이 아이콘에서 **종료**합니다.

함께 쓰는 MCP까지 넣은 전체 예시는 [claude_desktop_config.example.json](claude_desktop_config.example.json)에 있습니다.

## 6. (선택) 무료 키와 Zotero MCP

**키**: 없어도 동작하지만, 있으면 검색이 덜 막힙니다. `sourceanchor.config.json`에 넣습니다.

| 설정 | 받는 곳 |
|---|---|
| `s2_api_key` | semanticscholar.org/product/api |
| `openalex_api_key` | openalex.org/settings/api |
| `unpaywall_email` | 본인 이메일을 직접 넣음 |

**Zotero MCP**: 논문을 Zotero에 저장하고 PDF에 하이라이트하려면 필요합니다. 이 저장소는 `zotero-mcp-server`로 시험했습니다.

```powershell
uv tool install zotero-mcp-server
```

설치 후 그 MCP의 안내에 따라 Claude 설정에 `zotero` 항목을 넣습니다. 저장·하이라이트까지 하려면 Zotero 웹 API 키와 사용자 ID도 넣습니다([예시](claude_desktop_config.example.json)).

## 7. 잘 됐는지 확인

Claude 앱 새 대화에서 이렇게 말합니다.

> SourceAnchor 상태 보여 줘

`sa_status`가 불리면서 다음과 비슷한 결과가 나오면 성공입니다.

```
## SourceAnchor 상태
- 설정 출처: `C:\mcp\sourceanchor\sourceanchor.config.json`
- Obsidian 볼트: `C:/Users/me/Documents/MyVault` ✅
- Zotero: ✅ 109개 항목
- Semantic Scholar: ✅ · 키 있음
- OpenAlex: ✅ (개인 키)
- …
```

❌나 ⚪가 있는 줄이 무엇을 고쳐야 하는지 알려 줍니다.

## 8. 첫 사용

**공부**: 이해가 안 되는 개념 하나로 시작합니다.

> Gaussian overbounding에 대해 공부하고 싶어요. SourceAnchor로 찾아 주세요.

Claude가 후보 문헌을 보여 주면 고릅니다. 고른 문헌만 Zotero에 저장되고, 볼트의 `14. SourceAnchor/Study/` 아래에 작업 노트와 공부 노트가 생깁니다.

**집필**: 원고 문장 하나에 근거를 찾습니다.

> 이 문장 근거 찾아 줘: GPS 방송궤도력의 SISRE는 위성 블록에 따라 다르다.

`/cite_sentence`, `/study_sentence` 프롬프트를 써도 됩니다. 전체 절차는 [skills/](../skills/)의 스킬 파일에 있습니다.

## 9. 설치할 때 자주 막히는 곳

| 증상 | 확인할 것 |
|---|---|
| Claude 앱의 도구 목록에 sourceanchor가 없음 | ① `claude_desktop_config.json`의 쉼표·괄호 ② 앱을 트레이에서 완전히 종료했다 켰는지 ③ 로그 `%LOCALAPPDATA%\Claude\Logs\mcp-server-sourceanchor.log` (또는 `%APPDATA%\Claude\logs\`) |
| 로그에 `uv`를 찾지 못한다는 말 | `"command"`에 uv의 전체 경로를 씁니다: `"C:/Users/<사용자>/.local/bin/uv.exe"` |
| 로그에 경로를 찾지 못한다는 말 | `--directory` 뒤 경로가 실제 폴더와 같은지, 슬래시(`/`)로 썼는지 |
| "Obsidian 볼트 경로가 설정되지 않았습니다" | 3단계의 `vault` 또는 5단계의 `SOURCEANCHOR_VAULT` |
| "볼트 폴더가 없습니다" | 경로 오타. 탐색기 주소창에서 다시 복사 |
| "Zotero에 연결할 수 없습니다" | Zotero가 켜져 있는지, 4단계의 통신 허용을 켰는지 |
| 검색에서 Semantic Scholar를 자주 건너뜀 | 키가 없어 공용 한도에 걸린 것. 6단계의 무료 키를 넣음 |
| 한 장 요약이 PNG가 아니라 SVG로 들어감 | Edge/Chrome을 찾지 못한 것. 설정에 `"browser": "브라우저 실행 파일 경로"`를 넣음 |

쓰는 중에 생기는 문제는 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)를 봅니다.

## 10. 지우기

1. `claude_desktop_config.json`에서 `sourceanchor` 항목을 지우고 Claude 앱을 다시 켭니다.
2. `C:\mcp\sourceanchor` 폴더를 지웁니다.
3. 볼트의 `14. SourceAnchor` 폴더에는 내 노트와 기록(`.sourceanchor/`)이 있습니다. 필요 없을 때만 지웁니다.
