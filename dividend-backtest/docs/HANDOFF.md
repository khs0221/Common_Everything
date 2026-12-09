# 배당성장주 시스템 종합 정리 & 다음 세션 인수인계 (`HANDOFF.md`)

> **버전 / 최종 업데이트:** `v2026-12-09` (KST) — **최신 통합 기준선 (이전 2026-12-06 구버전 이력 정리 완료)**  
> **기본 브랜치 / PR:** `Common_Everything` → `copilot/ai-coding-curriculum` (`PR #10~#21 MERGED`, **`PR #23` 오픈: `12~21번` 심층확장·하네스 반영**)  
> **보안 원칙:** 본 문서는 **Public 저장소용 인수인계 문서**입니다. 개인 계좌 금액·보유 수량·가족 명의·Google Drive/Sheet ID·API 키는 일절 기록하지 않습니다.

---

## 1. 한눈에 보는 시스템 구성 (2026-12-09 기준)

| 영역 | 담당 저장소 | 실행 방식 | 최신 상태 |
|---|---|---|---|
| **일상 공시 감시 · 정기 판정 · 월간 스크리너** | 비공개 운영 트래커 (`dividnd-stock-tracker`) | GitHub Actions **완전 자동** (텔레그램 + 시트) | ✅ 독립 가동 중 *(투트랙 원칙 — 읽기 전용 경계)* |
| **실전 의사결정 리포트 5종 (`01~05번`)** | `Common_Everything/dividend-backtest` | Google Colab 수동 실행 → PDF/모바일 HTML | ✅ `04번 v2`·3층 기업행위 보정·`05번` 연동 완료 |
| **21.6년 KRX 생존편향 0% 검증 6종 (`06~11번`)** | `Common_Everything/dividend-backtest` | Google Colab 수동 실행 | ✅ `06~11번` 기준선 100% 통일 · B층 사이클 출구 검증 완료 |
| **심층 연구 · 인터랙티브 도구 10종 (`12~21번`)** | `Common_Everything/dividend-backtest` | Google Colab 수동 실행 (`PR #23`) | ✅ **10종 신규 완료** (IR PDF · 도미노 · 목표가편향 · 10년약속 · 첫삭감전조 · 생존게임v2 · 2027 4계좌절세v5.1 · **Even-If-Not 2차필터**) |
| **이중언어 블로그 & 인터랙티브 실험실** | `dividend-survival-log` (**Private**) | Cloudflare Pages 자동 배포 (`09:00 KST` 예약발행) | ✅ 익명 도메인(`div-survival.pages.dev`) 이전 · 실험실 3카드 허브 + 03번 절세 도구 라이브 |

---

## 2. 노트북 전체 카탈로그 (총 26종 · 린트/PII 0건 통과)

### ① 실전 운용 5종 (`01~05번`)
| # | 노트북 | 핵심 기능 | API 키 | 권장 주기 |
|---|---|---|---|---|
| **01** | `colab_dividend_cashflow_sim.ipynb` | 10년 배당 현금흐름(몬테카를로 5,000회) · 2026 분리과세 · 건보료 경보 · 실질구매력 | 불필요 | 반기 1회 |
| **02** | `colab_portfolio_stress_test.ipynb` | 8대 위기 스트레스 테스트 · 10년 주간 상관 히트맵 · 3단계 행동 매뉴얼 | 불필요 | 반기 1회 |
| **03** | `colab_preferred_tracker.ipynb` | 우선주 vs 보통주 10년 총수익 · 괴리율 백분위 · TTM/FY 분리 · 유동성 10억 경보 | 불필요 | 분기 1회 |
| **04** | `colab_screener.ipynb` | 전 종목 스크리너 v2 (생존DNA 그레이엄27 · 알파 30/30/40 · 총환원형 레이더 · 모바일 HTML) | 무료 `DART` | 연 1회 (4~5월) |
| **05** | `colab_qualitative_ai_monitor.ipynb` | OpenDART 공시 원문 + IR PDF 정성 감사 (`04번` 연동 CSV 출력) | 무료 `DART` (+선택 `GEMINI`) | 분기 1회 |

### ② 21.6년 KRX 생존편향 0% 전략 검증 6종 (`06~11번`)
| # | 노트북 | 핵심 검증 내용 |
|---|---|---|
| **06** | `colab_kr_20y_krx_10y_rolling.ipynb` | 2005~2026 KRX 상폐 반영 · PIT 전진 분위수 · 10년 롤링 12개 창 · 그레이엄 27 vs `PBR≤1.8` |
| **07** | `colab_kr_20y_krx_blind_stress.ipynb` | 10년 학습→11.6년 봉인 OOS · 매도규칙 5종 · 과열 익절 검증 · TOP3 제외 스트레스 |
| **08** | `colab_kr_us_abc_21y_backtest.ipynb` | 한국+미국 A+B+C 21년 통합 (`S&P500 67% + SCHD 33%`) · 절세계좌 세후 비교 |
| **09** | `colab_kr_20y_graham_ab_test.ipynb` | 생존DNA 밸류 게이트 A/B 정밀 검증 (`PER≤15 & PER×PBR≤27`) |
| **10** | `colab_kr_smallcap_liquidity_ab.ipynb` | 소형주 시총(3,000억 vs 1,000억) · 유동성 5시나리오 · `04번` 실전정합 검증 |
| **11** | `colab_b_cycle_rotation_21y.ipynb` | B층 반도체 사이클 출구·주도주 로테이션 21년 검증 (출구 1순위: 본업 A50·C50 안착) |

### ③ 심층 연구 · 인터랙티브 도구 10종 (`12~21번`, PR #23)
| # | 노트북 | 핵심 기능 | API 키 |
|---|---|---|---|
| **12** | `colab_blog_lab_factory.ipynb` | 21.6년 KRX 요약 CSV → 블로그 실험실(`/ko/lab/`)용 익명 `lab_data.json` 생성 | 불필요 |
| **13** | `colab_ir_report_deep_analyzer.ipynb` | 네이버 증권 리포트·NDR PDF 전문 추출 + 최신 뉴스 + DART 2개년 배당 말투 비교 | 불필요 *(선택 `DART`)* |
| **14** | `colab_domino_network_map.ipynb` | DART 출자·지배구조 + 7대 매크로 충격 도미노 지도 & 가짜 분산 감지기 | 불필요 *(선택 `DART`)* |
| **15** | `colab_broker_bias_scorer.ipynb` | 증권사 과거 목표가 vs 실제 3·6·12개월 주가 대조 · 적중률 랭킹 · 낙관 편향 보정 | 불필요 |
| **16** | `colab_tone_drift_gpu_scanner.ipynb` | 배당주 100~200개사 사업보고서 GPU(`BAAI/bge-m3`) 말투 변화 전수 스캔 | 무료 `DART` *(T4 GPU)* |
| **17** | `colab_10y_promise_vs_outcome.ipynb` | 10년(FY2015~FY2024) 사업보고서 약속 vs 이듬해 실제 배당·소각 백테스트 (949건) | 무료 `DART` |
| **18** | `colab_first_cut_early_warning.ipynb` | 21년 5년 무삭감 배당주의 사상 첫 배당 삭감 D-12개월 전조 지도 (4,993건) | 불필요 |
| **19** | `colab_crash_game_generator.ipynb` | `1in8b.life` 스타일 랜덤 10년(2005~2016 실측) 배당성장 생존 시뮬레이터 v2 | 불필요 |
| **20** | `colab_asset_location_tax_optimizer.ipynb` | 2027 4계좌 절세 Best 1·2·3 · 매년 1월 이체 로드맵 · ISA 3년전환 vs 1억유지 · 2026.7.1 0.55배 외국공제 *(블로그 실험실 03번 반영)* | 불필요 |
| **21** | `colab_even_if_not_screener.ipynb` | **「만약 ~하지 않아도(Even-If-Not)」 2차 필터** — 무성장 본업 EPV 바닥 vs 뉴스·리포트 기대감(If) 2×2 매트릭스 · 공짜 옵션형 판별 · 이익 할인 스트레스 HTML | 불필요 |

*(아카이브 5종: `colab_backtest`, `colab_alpha_lab`, `colab_pit_builder`, `colab_final_portfolio_backtest`, `colab_blind_oos_lab` — `06~11번`이 상위 호환)*

---

## 3. 확정 백테스트 기준선 & 객관적 한계

| 전략 (2005-04 ~ 2026-11 · 생존편향 0%) | 21년 연복리(CAGR) | 최근 11.6년 OOS | 해석 |
|---|---|---|---|
| **KOSPI TR (공통 벤치마크)** | `+9.17%` (MDD `-49.7%`) | `+9.40%` | 배당 재투자 포함 기준선 |
| **A층 생존DNA (그레이엄 27 · 15%캡)** | `+13.16%` (상폐 손실 0건) | `+6.43~7.06%` | 21년 생존력은 우수하나 최근 11.6년 단독 알파 열위 |
| **A층 `04번` 실전정합 (`10번`)** | `+10.14%` (MDD `-48.7%`) | `+7.58%` | 시총 1,000억 · 유동 10억↑ · 금융 35% 상한 기준 |
| **A+B+C 통합 (`08번`, `50/20/30` 월적립)** | **`+14.40%` (MDD `-38.0%`)** | 구조적 방어 | 한국 A층 단독 한계를 미국 ETF(C층) + 성장(B층)으로 보완 |

---

## 4. 다음 에이전트 세션을 위한 필수 수칙 (`AGENTS.md` 연동)

1. **Confirm-Before-Build 하네스 (`AGENTS.md`):** 새 노트북 제작, UI/수식 개편, 다중 파일 수정, Drive 갱신, 커밋·푸시 전 반드시 **핵심 목표·변경 범위·가정/제약·확인 요청** 4항목으로 1회 확인 후 실행합니다.
2. **투트랙 경계 엄수:** 비공개 `dividnd-stock-tracker`는 명시적 승인 없이 절대 수정·푸시 금지.
3. **공개 저장소 프라이버시 & 품질 게이트:** 커밋 전 반드시 `python3 dividend-backtest/tools/check_notebooks.py`를 실행해 `0 undefined names, 0 syntax errors, 0 PII matches`를 확인하고, noreply 작성자(`khs0221 <328919994+khs0221@users.noreply.github.com>`)로 커밋합니다.
4. **비공개 마스터 인수인계서 참조:** Google Drive 접근이 가능한 세션은 `Colab Notebooks/HANDOFF_dividend_system_2026-12-09_LATEST.md`를 최우선으로 읽어 최신 활성 Drive 파일 ID를 확인합니다.
5. **Drive Colab 갱신 규칙:** `gdrive mutate update <FILE_ID> <LOCAL_PATH> --mime-type "application/vnd.google.colaboratory"` 필수 지정.
