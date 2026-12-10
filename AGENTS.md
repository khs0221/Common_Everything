# Agent Instructions — `Common_Everything`

## Confirm-Before-Build Harness (실행 전 1회 확인 규칙)
Before building a new Colab notebook, redesigning UI/formulas, modifying multiple files, updating Google Drive, or pushing commits, **always pause once to confirm with the user**:
1. **이해한 핵심 목표** (1~2줄 요약)
2. **변경 범위** (대상 노트북·문서·Drive·Git 브랜치)
3. **핵심 가정·제약** (적용할 세법·데이터·계산 기준 및 건드리지 않을 경계)
4. **확인 요청** (모호한 선택지가 있으면 1개 핵심 질문 후 진행 여부 확인)

- **예외(생략 가능):** 단순 조회·검증·설명 요청, 직전 턴에서 이미 승인된 작업의 실행, 사용자가 *"확인 없이 바로 해줘"*라고 명시한 경우.

## Non-Negotiable Rules (`dividend-backtest`)
- Never expose personal balances, share counts, average cost, family account names, Google Drive/Sheet IDs, or API keys in any notebook, README, or output.
- Never edit private operational tracker repositories from this public repo workflow (strict two-track read-only boundary).
- Never mention private repositories or anonymous external blog domains inside public notebooks, READMEs, or docs.
- Always run `python3 dividend-backtest/tools/check_notebooks.py` and confirm `0 undefined names, 0 syntax errors, 0 PII matches` before committing.
- When updating Colab notebooks on Google Drive in-place, always pass `--mime-type "application/vnd.google.colaboratory"`.
- Always commit using the repository's noreply git author identity (`khs0221 <328919994+khs0221@users.noreply.github.com>`).
