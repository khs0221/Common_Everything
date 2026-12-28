# 배당성장주 시스템 종합 정리 & 다음 세션 인수인계 (`HANDOFF.md`)

> **버전 / 최종 업데이트:** `v2026-12-28` (KST) — **공개 저장소 기준선 (`01~23번` 23종 · C층 4:3:3 반영 · 린트/PII 게이트 강화)**  
> **기본 브랜치 / PR:** `Common_Everything` → `main` (`PR #10~#23` + `2026-12-21` 적대적 리뷰 반영 + `2026-12-28` `23번` 실질·미래렌즈 추가)  
> **보안 원칙:** 본 문서는 **Public 저장소용 인수인계 문서**입니다. 개인 계좌 금액·보유 수량·가족 명의·Google Drive/Sheet ID·API 키·비공개 저장소명·외부 블로그 주소는 일절 기록하지 않습니다. *(개인 운영 핸드오프는 Google Drive 전용 문서에서 독립 관리합니다.)*

---

## 1. 한눈에 보는 시스템 구성 (2026-12-28 기준 · C층 미국 ETF `SCHD 4 : S&P500 3 : 나스닥100 3`)

| 영역 | 담당 모듈 | 실행 방식 | 최신 상태 |
|---|---|---|---|
| **일상 공시 감시 · 정기 판정** | 비공개 자동 운영 트래커 *(독립 분리)* | 스케줄 자동 실행 | ✅ 투트랙 독립 운영 *(본 공개 저장소와 완전 분리)* |
| **실전 의사결정 리포트 5종 (`01~05번`)** | `dividend-backtest/notebooks/` | Google Colab 수동 실행 → CSV/PDF/모바일 HTML | ✅ `04번 v2`·`04↔05` 정성 스키마 일치·`screener_candidates_latest.csv` 연동 완료 |
| **21.6년 KRX 생존편향 0% 검증 6종 (`06~11번`)** | `dividend-backtest/notebooks/` | Google Colab 수동 실행 | ✅ `06~11번` 기준선 100% 통일 · B층 사이클 출구 검증 완료 |
| **심층 연구 · 인터랙티브 도구 12종 (`12~23번`)** | `dividend-backtest/notebooks/` | Google Colab 수동 실행 | ✅ **12종 완료** (데이터공장 · IR PDF · 도미노 · 목표가편향 · 말투스캔 · 10년약속 · 첫삭감전조 · 생존게임v2 · 2027 4계좌절세v5.1 · Even-If-Not V2.2 · 10년 말과행동 추적관찰 · **실질 구매력 & 10년 손님 지도 V1.1**) |

---

## 2. 노트북 전체 카탈로그 (총 23종 · 린트/PII/메타데이터 게이트 통과)

### ① 실전 운용 5종 (`01~05번`)
| # | 노트북 | 핵심 기능 | API 키 | 권장 주기 |
|---|---|---|---|---|
| **01** | `colab_dividend_cashflow_sim.ipynb` | 10년 배당 현금흐름(몬테카를로 5,000회) · 분리과세 · 건보료 경보 · 실질구매력 | 불필요 | 반기 1회 |
| **02** | `colab_portfolio_stress_test.ipynb` | 8대 위기 스트레스 테스트 · 10년 주간 상관 히트맵 · 3단계 행동 매뉴얼 | 불필요 | 반기 1회 |
| **03** | `colab_preferred_tracker.ipynb` | 우선주 vs 보통주 10년 총수익 · 괴리율 백분위 · TTM/FY 분리 · 유동성 10억 경보 | 불필요 | 분기 1회 |
| **04** | `colab_screener.ipynb` | 전 종목 스크리너 v2 (생존DNA 그레이엄27 · 알파 30/30/40 · 총환원형 레이더 · `05번` 정성 연동 · `screener_candidates_latest.csv` 출력 · 모바일 HTML) | 무료 `DART` | 연 1회 (4~5월) |
| **05** | `colab_qualitative_ai_monitor.ipynb` | OpenDART 공시 원문 + IR PDF 정성 감사 (`04번` 후보 CSV 자동 입력 · `유지/관찰/재검토` 표준 스키마 출력 · 모바일 HTML) | 무료 `DART` (+선택 `GEMINI`) | 분기 1회 |

### ② 21.6년 KRX 생존편향 0% 전략 검증 6종 (`06~11번`)
| # | 노트북 | 핵심 검증 내용 |
|---|---|---|
| **06** | `colab_kr_20y_krx_10y_rolling.ipynb` | 2005~2026 KRX 상폐 반영 · PIT 전진 분위수 · 10년 롤링 12개 창 · 그레이엄 27 vs `PBR≤1.8` |
| **07** | `colab_kr_20y_krx_blind_stress.ipynb` | 10년 학습→11.6년 봉인 OOS · 매도규칙 5종 · 과열 익절 검증 · TOP3 제외 스트레스 |
| **08** | `colab_kr_us_abc_21y_backtest.ipynb` | 한국+미국 A+B+C 21년 통합 (`S&P500 67% + SCHD 33%`) · 절세계좌 세후 비교 |
| **09** | `colab_kr_20y_graham_ab_test.ipynb` | 생존DNA 밸류 게이트 A/B 정밀 검증 (`PER≤15 & PER×PBR≤27`) |
| **10** | `colab_kr_smallcap_liquidity_ab.ipynb` | 소형주 시총(3,000억 vs 1,000억) · 유동성 5시나리오 · `04번` 실전정합 검증 |
| **11** | `colab_b_cycle_rotation_21y.ipynb` | B층 반도체 사이클 출구·주도주 로테이션 21년 검증 (출구 1순위: 본업 A50·C50 안착) |

### ③ 심층 연구 · 인터랙티브 도구 12종 (`12~23번`)
| # | 노트북 | 핵심 기능 | API 키 |
|---|---|---|---|
| **12** | `colab_blog_lab_factory.ipynb` | 21.6년 KRX 요약 CSV + 말투 통계 + 2027 절세 파라미터 → 익명 `lab_data.json` 생성 공장 | 불필요 |
| **13** | `colab_ir_report_deep_analyzer.ipynb` | 네이버 증권 리포트·NDR PDF 전문 추출 + 최신 뉴스 + DART 2개년 배당 말투 비교 | 불필요 *(선택 `DART`)* |
| **14** | `colab_domino_network_map.ipynb` | DART 출자·지배구조 + 7대 매크로 충격 도미노 지도 & 가짜 분산 감지기 | 불필요 *(선택 `DART`)* |
| **15** | `colab_broker_bias_scorer.ipynb` | 증권사 과거 목표가 vs 실제 3·6·12개월 주가 대조 · 적중률 랭킹 · 낙관 편향 보정 | 불필요 |
| **16** | `colab_tone_drift_gpu_scanner.ipynb` | 배당주 100~200개사 사업보고서 GPU(`BAAI/bge-m3`) 말투 변화 전수 스캔 | 무료 `DART` *(T4 GPU)* |
| **17** | `colab_10y_promise_vs_outcome.ipynb` | 10년(FY2015~FY2024) 사업보고서 약속 vs 이듬해 실제 배당·소각 백테스트 (949건) | 무료 `DART` |
| **18** | `colab_first_cut_early_warning.ipynb` | 21년 5년 무삭감 배당주의 사상 첫 배당 삭감 D-12개월 전조 지도 (4,993건) | 불필요 |
| **19** | `colab_crash_game_generator.ipynb` | `1in8b.life` 스타일 랜덤 10년(2005~2016 실측) 배당성장 생존 시뮬레이터 v2 | 불필요 |
| **20** | `colab_asset_location_tax_optimizer.ipynb` | 2027 4계좌 절세 Best 1·2·3 · 매년 1월 이체 로드맵 · ISA 3년전환 vs 1억유지 · 2026.7.1 0.55배 외국공제 | 불필요 |
| **21** | `colab_even_if_not_screener.ipynb` | **「만약 ~하지 않아도(Even-If-Not)」 2차 필터** — 과거 중앙값+선행 이익 혼합 EPV · 업종별 WACC · `cycle_mismatch` · `04번` 환원율 폴백 · 뉴스 중복제거/문맥 필터 · 2×2 매트릭스 HTML | 불필요 |
| **22** | `colab_10y_promise_vs_action.ipynb` | **10년 기사·공시·IR 말과 행동 추적관찰** — 과거 RSS 분할조회(구사명 별칭) ↔ 10년 공시 행동(배당·소각 vs 모회사/자회사 희석 vs 차질) ↔ 월봉 주가·MDD 추적 HTML | 불필요 *(선택 `DART`)* |
| **23** | `colab_real_future_lens.ipynb` | **실질 구매력 & 앞으로 10년 손님 지도 V1.1** — 5년 명목/실질 KRW/USD 환산 배당성장률 vs SCHD(명목·세전) · 특별배당 주의 · 혼합 출처 경고 · 영토 구분 & 정성 3문항 4칸 매트릭스 HTML | 불필요 *(선택 `DART`)* |

---

## 3. 3단 표준 Drive 경로 & 자동 파이프라인 연결 (`04 → 21 → 22 → 23 → 05`)

* 모든 `01~23번` 노트북은 상단에 공통 3단 경로 상수를 통일 적용합니다:
  * `PROJECT_ROOT = "/content/drive/MyDrive/00_배당성장주_프로젝트"`
  * `REPORT_DIR = f"{PROJECT_ROOT}/01_리포트_HTML"` *(최신 `*_latest.html` 자동 동기화 · 모바일 뷰어 단일 조회)*
  * `DATA_ROOT = f"{PROJECT_ROOT}/03_데이터_및_캐시"` *(`dividend_lab_outputs/` + 개별 `dividend_*` 14종 + `my_kr_portfolio.yaml`)*
* 파이프라인 단계별 입출력 경로 (`DATA_ROOT/dividend_lab_outputs/` 기준):
  1. `04번` → `DATA_ROOT/dividend_lab_outputs/screener/screener_candidates_latest.csv`
  2. `21번` → `04번` CSV 자동 입력 → `DATA_ROOT/dividend_lab_outputs/even_if_not/` (`quad`, `cycle_mismatch` 포함)
  3. `22번` → `21번`(또는 `04번`) CSV 자동 입력 → `DATA_ROOT/dividend_lab_outputs/promise_vs_action/` (`grade`, `subsidiary_dilution_cnt` 포함)
  4. `05번` → `04번` 후보 CSV 자동 입력 → `DATA_ROOT/dividend_lab_outputs/qualitative/qualitative_summary_latest.csv` → 다음 회차 `04번`에 자동 피드백

### 표준 프로젝트 폴더 템플릿 (타 프로젝트 재사용 규칙)
* **최상위:** `MyDrive/00_프로젝트명/` — 핵심 실행 입구·가이드·뷰어·최신 `HANDOFF` 배치
* **1단 (`01_리포트/`):** 모든 최신 HTML/PDF 리포트 단일 집중 폴더 (뷰어·앱 자동 조회용)
* **2단 (`02_노트북/` 또는 `02_작업/`):** 보조·확장 노트북 및 하위 검증(`전략검증_백테스트/` 등)
* **3단 (`03_데이터/`):** 캐시·파이프라인 산출물·설정 파일 일괄 격리 (`PROJECT_ROOT / REPORT_DIR / DATA_ROOT` 상수 통일)
* **넘버링 확장:** 후속 프로젝트는 `01_`, `02_`… 순번으로 동일 3단 구조 복제 적용

---

## 4. 확정 백테스트 기준선 & 객관적 한계

| 전략 (2005-04 ~ 2026-11 · 상장폐지 포함) | 21년 수익률 (기준) | 최근 11.6년 OOS | 해석 |
|---|---|---|---|
| **KOSPI TR (공통 벤치마크)** | `+9.17%` (거치 CAGR · MDD `-49.7%`) | `+9.40%` | 배당 재투자 포함 기준선 |
| **A층 생존DNA (그레이엄 27 · 15%캡)** | `+13.16%` (거치 CAGR · 상폐 손실 0건) | `+6.43~7.06%` | 21년 생존력은 우수하나 최근 11.6년 단독 알파 열위 |
| **A층 `04번` 실전정합 (`10번`)** | `+10.14%` (거치 CAGR · MDD `-48.7%`) | `+7.58%` | 시총 1,000억 · 유동 10억↑ · 금융 35% 상한 기준 |
| **A+B+C 통합 (`08번`, `50/20/30` 월적립)\*** | **`+14.40%` (월적립 XIRR · MDD `-38.0%`)** | 별도 표기 | 한국 A층 단독 한계를 미국 ETF(C층) + 성장(B층)으로 보완 |

> \* `08번` 통합 백테스트의 `+14.40%`는 거치식 CAGR이 아닌 **월적립식 XIRR**이며, B층 대용치로 단일 대형 반도체주(`005930`)를 사용한 사후편향 한계가 있습니다.

---

## 5. 다음 에이전트 세션을 위한 필수 수칙 (`AGENTS.md` 연동)

1. **Confirm-Before-Build 하네스 (`AGENTS.md`):** 새 노트북 제작, UI/수식 개편, 다중 파일 수정, Drive 갱신, 커밋·푸시 전 반드시 **핵심 목표·변경 범위·가정/제약·확인 요청** 4항목으로 1회 확인 후 실행합니다.
2. **투트랙 경계 엄수:** 비공개 운영 저장소 및 외부 익명 서비스는 본 공개 저장소에서 언급·수정하지 않습니다.
3. **공개 저장소 프라이버시 & 품질 게이트:** 커밋 전 반드시 `python3 dividend-backtest/tools/check_notebooks.py`를 실행해 `0 undefined names, 0 syntax errors, 0 executionInfo/outputs, 0 PII/link matches`를 확인하고, noreply 작성자(`khs0221 <328919994+khs0221@users.noreply.github.com>`)로 커밋합니다.
4. **Drive Colab 갱신 규칙:** `gdrive mutate update <FILE_ID> <LOCAL_PATH> --mime-type "application/vnd.google.colaboratory"` 필수 지정.
