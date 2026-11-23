---
name: papertrail-evidence-cycle
description: 논문 원고에 넣을 근거 한 건을 검색 → Zotero 수집 → Obsidian 정리 → 원고 반영·검증까지 한 바퀴 수행하고 PaperTrail에 실행 기록을 남긴다. 사용자가 "근거 찾아 줘", "선행연구 정리해서 서론에 넣자", "이 수치 근거 등록해 줘", "워크플로우 한 번 돌려 줘"라고 할 때 쓴다. PaperTrail MCP(pt_ 도구), Zotero MCP, Obsidian MCP, 검색 MCP(Semantic Scholar 또는 OpenAlex)가 연결되어 있어야 한다.
---

# 근거 한 건을 원고에 넣는 한 바퀴

한 번의 실행은 **한 가지 목적**만 다룬다. "서론 전체 쓰기"는 목적이 아니다. "서론 둘째 문단에서 방송궤도력 SISRE의 위성별 통계 선행연구를 제시한다"가 목적이다. 목적이 두 개면 실행도 두 번이다.

## 순서

1. **시작.** `pt_run_start(purpose, manuscript, target)`. 받은 실행 ID를 끝까지 쓴다.
2. **검색.** Semantic Scholar나 OpenAlex로 찾는다. 국내 문헌은 KISTI를 쓴다. 검색어, 결과 편수, 후보를 표로 보여 주고 사용자에게 어떤 것을 쓸지 묻는다. 고른 뒤 `pt_run_stage(stage="search", summary="Semantic Scholar 검색 N편", artifacts=["query:\"검색어\" N편"])`.
3. **수집.** 고른 논문을 Zotero MCP로 저장한다. 이미 있으면 그 항목을 쓴다. 저장 후 citekey를 확인해 `pt_run_stage(stage="collect", artifacts=["zotero:<citekey>", ...])`. "❌ Zotero에 없는 citekey"가 나오면 비슷한 키 제안을 보고 고친다.
4. **정리.** 문헌마다 `pt_lit_note(citekey)`로 문헌 노트를 준비한다. 원고에 쓸 사실 하나마다 `pt_claim_add`를 부른다.
   - 문헌에서 온 사실: `source_kind="literature"`, `citekey`, `locator`(쪽·표·절), `quote`(원문 문장 그대로). 수식이 섞인 문장은 PDF 대조가 실패하므로 수식 없는 문장을 고른다.
   - 사용자의 계산 결과: 먼저 `pt_data_lookup`으로 파일에서 값을 읽고, `source_kind="data"`, `data_file`, `column`, `filter`, `stat`으로 등록한다. `value`에는 원고에 쓴 표기 그대로 넣는다.
   - `concepts`에 볼트의 개념 노트 이름을 넣어 그래프를 잇는다.
   
   - 새로 쓰는 문헌은 `pt_ref_verify(citekeys=[…])`로 서지와 철회 여부를 확인한다. "문제 있음"이 나오면 Zotero 서지를 고치거나 그 문헌을 쓸지 사용자에게 묻는다. 빠진 DOI·쪽·발행 월이 나오면 Zotero에 채우라고 알린다.
   - 인용 검증 MCP가 연결되어 있으면(Starbuck, citecheck, Scite 등) 주장마다 돌려 보고, 돌려받은 판정을 `pt_external_check(target="C-…", checker="도구 이름", verdict="pass|warn|fail", detail="판정 문구와 근거")`로 기록한다. 연결되어 있지 않으면 건너뛰고 그렇다고 말한다. 사용자가 원문을 직접 읽고 확인해 주면 `checker="직접 확인"`으로 기록한다.

   그런 다음 `pt_run_stage(stage="note", artifacts=["note:<문헌 노트>", "claim:C-…"])`.
5. **산출·검증.** 등록된 주장만을 근거로 원고 문장을 제안하거나 사용자의 문장을 다듬는다. `pt_claim_verify`로 다시 대조한다. "검증됨"이 아닌 주장은 문장에 쓰지 않고, 왜 실패했는지와 원문의 어디를 확인해야 하는지 알려 준다. 사용자가 원고 파일에 반영했다고 하면 `pt_run_stage(stage="output", artifacts=["file:<원고 경로>", "claim:C-…"])`.
6. **마무리.** `pt_run_finish(run_id, result)`. 돌려받은 일지용 한 줄을 사용자에게 보여 준다. "아직 인정할 수 없습니다"가 나오면 빠진 단계를 알려 주고, 실제로 한 것만 보완한다.

## 지킬 것

- **수치를 기억으로 쓰지 않는다.** 문장에 들어가는 숫자는 `pt_data_lookup`의 결과나 원문 인용에서 온 것이어야 한다.
- **과학적 내용을 만들지 않는다.** 결과의 해석과 결론은 사용자가 정한다. AI가 데이터·분석·결과·결론을 생성하는 것을 금지하는 학술지가 있고, 조항이 없는 학술지에서도 위조·변조에 해당할 수 있다. 문장을 다듬고, 근거를 찾고, 대조하는 일까지만 한다.
- **하지 않은 단계는 기록하지 않는다.** 검색을 건너뛰었으면 search 단계를 지어내지 말고, 그 실행이 인정되지 않는다는 것을 그대로 알린다.
- **한 작업을 여러 실행으로 쪼개지 않는다.** `pt_run_start`가 비슷한 목적의 실행이 있다고 경고하면 기존 실행을 이어 쓴다.
- **검증 실패를 숨기지 않는다.** "불일치"나 "찾지 못함"은 사용자가 가장 먼저 알아야 할 결과다.
- **"충돌"은 사람에게 넘긴다.** PaperTrail 대조는 통과했는데 외부 검증기나 서지 검증이 실패하면 종합 등급이 "충돌"이 된다. 문장이 원문에 있다는 것과 그 문장이 주장을 뒷받침한다는 것은 다르다. 어느 쪽이 옳은지 정하지 말고, 원문의 해당 쪽을 보여 주고 사용자가 판단하게 한다.
- **외부 검증기의 결과를 지어내지 않는다.** 실제로 도구를 불러 받은 판정만 `pt_external_check`에 넣는다.

## 자주 쓰는 변형

- **투고 전 전체 점검**: `pt_claim_verify(claim_id="all")` → `pt_ref_verify(manuscript="…")` → `pt_manuscript_audit(path)` → `pt_journal_check(path)` → `pt_claim_list(only_problems=true)`. 결과를 "반드시 고칠 것 / 확인할 것 / 참고"로 묶어 보고한다.
- **투고본 반영 확인**: 최종 파일에 `pt_manuscript_audit(path, manuscript=…)`을 돌리면 주장마다 반영됨 · 문장 바뀜 · 반영 안 됨이 나온다. "문장 바뀜"은 고친 문장이 여전히 근거와 맞는지 사용자와 함께 확인하고, "반영 안 됨"은 그 문헌을 참고문헌에서도 뺄지 묻는다. 판정을 좋게 만들려고 주장의 문장을 원고에 맞춰 고쳐 등록하지 않는다.
- **참고문헌 만들기**: `pt_references(citekeys=[…])`로 투고 학술지 형식의 목록을 받는다. 번호식 학술지는 citekey를 본문에서 처음 인용하는 순서대로 준다. `style`에 CSL 스타일 ID(`ieee`, `apa`, `nature` 등)를 주면 그 형식으로 나온다.
- **새 학술지에 투고**: 그 학술지의 투고 규정을 찾아 읽고, 규정에서 확인한 항목만 `pt_journal_profile(action="save", name=…, settings=…)`로 저장한다. 확인하지 못한 한도를 추측해 넣지 않는다. 저장한 뒤 `pt_journal_check(path, journal=…)`로 점검한다. Zotero 서지가 비어 있다고 나온 항목은 Zotero에서 채운 뒤 다시 실행한다.
- **주간 정리**: `pt_weekly_log(export_docx=true)`.
