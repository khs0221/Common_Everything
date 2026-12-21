# 한국 배당성장주 백테스트 & 실전 스크리닝 시스템 (`dividend-backtest`)

Google Colab에서 한국 배당성장주 전략을 **21.6년 KRX 생존편향 0% 기준선으로 검증**하고, **매년 4~5월 코스피·코스닥 전 종목 스크리닝 · 보유주 정기 검진 · 매수 배분 · A4 PDF & 모바일 HTML 리포트**까지 생성하는 공개 연구·실전 도구 모음입니다.

> **핵심 가이드 바로가기:**
> - [규칙 & 생존 DNA 2페이지 요약 가이드 (`docs/RULES_AND_SURVIVAL_DNA.md`)](docs/RULES_AND_SURVIVAL_DNA.md)
> - [전체 시스템 종합 정리 & 인수인계 (`docs/HANDOFF.md`)](docs/HANDOFF.md)
> - [초기 전략 검증 · 데이터 진단 리포트 (`docs/analysis_report.md`)](docs/analysis_report.md)

---

## 시스템 아키텍처 한눈에 보기

```mermaid
flowchart LR
  subgraph AUTO["비공개 자동 트래커 (투트랙 독립 운영)"]
    T1["일간·주간 공시/실적 감시"]
    T2["매월 1일 정기 판정 & 월간 스크리너 PDF"]
    T1 --> TG["텔레그램 알림 / 리포트"]
    T2 --> TG
  end

  subgraph COLAB["Google Colab 실전 & 연구 도구 (본 저장소 · 22종)"]
    direction TB
    OP["① 실전 운용 5종 (01~05)<br/>현금흐름 · 위기테스트 · 우선주 · 연간스크리너 v2 · 정성AI감사"]
    BT["② 21.6년 KRX 검증 6종 (06~11)<br/>10년롤링 · 블라인드OOS · A+B+C · 그레이엄27 · 소형유동성 · B층출구"]
    EX["③ 심층 분석 · 2차필터 · 절세 11종 (12~22)<br/>데이터공장 · IR PDF · 도미노 · 목표가편향 · 10년약속 · 첫삭감 · 생존게임 · 4계좌절세 · Even-If-Not · 말과행동"]
    OP <-->|"정성주의 CSV · 전략 기준선"| BT
    OP -->|"후보 CSV (04→21→22→05)"| EX
  end

  subgraph OUT["산출물 & 의사결정"]
    PDF["A4 PDF / PC HTML / CSV"]
    MOB["순수 CSS 모바일 웹앱 HTML<br/>(Apps Script 허브 호환)"]
    PB["If-Then 투자 플레이북"]
  end

  COLAB --> PDF
  COLAB --> MOB
  PDF --> PB
  MOB --> PB
  TG --> PB
```

---

## ① 실전 의사결정 & 리포트 5종 (`01~05번`)

| # | 노트북 | 핵심 기능 (v2 기준) | API 키 | 권장 주기 | Colab 바로 열기 |
|---|---|---|---|---|---|
| **01** | `notebooks/colab_dividend_cashflow_sim.ipynb` | 10년 배당 현금흐름(층별 독립원장 · 몬테카를로 5,000회) · 2026 분리과세 · 건보료 경보 · 실질구매력 | 불필요 | 반기 1회 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_dividend_cashflow_sim.ipynb) |
| **02** | `notebooks/colab_portfolio_stress_test.ipynb` | 8대 위기 스트레스 테스트(복합위기·3년 횡보 포함) · 10년 주간 상관 히트맵 · 3단계 행동 매뉴얼 | 불필요 | 반기 1회 · 급락 시 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_portfolio_stress_test.ipynb) |
| **03** | `notebooks/colab_preferred_tracker.ipynb` | 국내 우선주 vs 보통주 10년 총수익 · 괴리율 백분위 · TTM/FY 분리 · 유동성 10억 경보 | 불필요 | 분기 1회 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_preferred_tracker.ipynb) |
| **04** | `notebooks/colab_screener.ipynb` | **전 종목 스크리너 v2** (1~9번 판정 · 생존DNA 그레이엄27 · 알파 30/30/40 · 밸류업 금융 완화 · 총환원형 레이더 · `05번` 정성 연동 · 후보 CSV 출력 · 모바일 앱 HTML) | 무료 `DART` | 연 1회 (4~5월) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_screener.ipynb) |
| **05** | `notebooks/colab_qualitative_ai_monitor.ipynb` | OpenDART 공시 원문 + IR PDF × Gemini AI 정성 리스크 감시(신호 ⑤·⑥·⑦) · `04번` 후보 CSV 자동 입력 & 연동 출력 · 모바일 HTML | 무료 `DART` (+선택 `GEMINI`) | 분기 1회 · 대형공시 시 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_qualitative_ai_monitor.ipynb) |

---

## ② 21.6년 KRX 생존편향 0% 전략 검증 6종 (`06~11번`)

모든 `06~11번` 노트북은 **2005-04 ~ 2026-11(21.6년) KRX 상장폐지 반영 · 미래참조 0% PIT 전진분위수 · 1개월 시차 무상증자 복원 · 통합 금융업 정규식** 기준선으로 100% 통일되어 있습니다.

| # | 노트북 | 검증 주제 & 핵심 결론 | API 키 | Colab 바로 열기 |
|---|---|---|---|---|
| **06** | `notebooks/colab_kr_20y_krx_10y_rolling.ipynb` | 21년 KRX 10년 블라인드 롤링(12개 창) · 그레이엄 27 vs `PBR≤1.8` (`+13.16%` vs KOSPI TR `+9.17%`) | 무료 `KRX` | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_kr_20y_krx_10y_rolling.ipynb) |
| **07** | `notebooks/colab_kr_20y_krx_blind_stress.ipynb` | 11.6년 봉인 OOS · 과열 익절 4종 비교 · Leave-3-Out 견고성 · `04번` 실전정합 대조 | 불필요 (캐시) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_kr_20y_krx_blind_stress.ipynb) |
| **08** | `notebooks/colab_kr_us_abc_21y_backtest.ipynb` | 한국+미국 A+B+C 21년 통합(`S&P67+SCHD33` 실전형 · 절세계좌 세후 비교 · `50/20/30` XIRR `+14.40%`, MDD `-38.0%`) | 불필요 (캐시) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_kr_us_abc_21y_backtest.ipynb) |
| **09** | `notebooks/colab_kr_20y_graham_ab_test.ipynb` | 생존DNA 밸류 게이트 A/B 검증 (`PBR≤1.8` vs 그레이엄 `PER≤15 & PER×PBR≤27` 구제 종목 전수 검증) | 불필요 (캐시) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_kr_20y_graham_ab_test.ipynb) |
| **10** | `notebooks/colab_kr_smallcap_liquidity_ab.ipynb` | 소형주 시총(3,000억 vs 1,000억) · 유동성 5시나리오 A/B & 실전정합 검증 (전 시나리오 상폐손실 **0회**) | 불필요 (캐시) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_kr_smallcap_liquidity_ab.ipynb) |
| **11** | `notebooks/colab_b_cycle_rotation_21y.ipynb` | B층(반도체·AI) 사이클 출구 & 주도주 로테이션 21년 검증 (강세 유지 `+14.43%` · 출구 1순위 본업 안착 A50/C50 `+12.97%`) | 불필요 (캐시) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_b_cycle_rotation_21y.ipynb) |

---

## ③ 심층 분석 · 2차 필터 · 절세 도구 11종 (`12~22번`)

| # | 노트북 | 핵심 기능 | API 키 | 권장 주기 | Colab 바로 열기 |
|---|---|---|---|---|---|
| **12** | `notebooks/colab_blog_lab_factory.ipynb` | 21.6년 KRX 요약 CSV + 말투 통계 + 2027 절세 파라미터 → 익명 `lab_data.json` 생성 공장 | 불필요 (캐시) | 연 1회 (4~5월) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_blog_lab_factory.ipynb) |
| **13** | `notebooks/colab_ir_report_deep_analyzer.ipynb` | 네이버 증권 리포트·NDR 후기 PDF 전문 추출 + 최신 뉴스 + DART 공시·2개년 배당 말투 비교 | 불필요 *(선택 `DART`)* | 월 1회 · 실적 후 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_ir_report_deep_analyzer.ipynb) |
| **14** | `notebooks/colab_domino_network_map.ipynb` | DART 출자·지배구조 + 7대 매크로 충격 도미노 네트워크 지도 & 신규 편입 가짜 분산 감지기 | 불필요 *(선택 `DART`)* | 분기 1회 · 편입 전 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_domino_network_map.ipynb) |
| **15** | `notebooks/colab_broker_bias_scorer.ipynb` | 증권사 과거 목표주가 vs 실제 3·6·12개월 주가 대조 · 적중률 랭킹 · 낙관 편향 보정 목표가 | 불필요 | 분기 1회 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_broker_bias_scorer.ipynb) |
| **16** | `notebooks/colab_tone_drift_gpu_scanner.ipynb` | 배당주 100~200개사 사업보고서 GPU(`BAAI/bge-m3`) 말투 변화 전수 스캔 & 익명 통계 JSON | 무료 `DART` *(T4 GPU 권장)* | 반기·연 1회 (4월) | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_tone_drift_gpu_scanner.ipynb) |
| **17** | `notebooks/colab_10y_promise_vs_outcome.ipynb` | 10년(FY2015~FY2024) 사업보고서 약속(수치 약속 vs 상용구 · 복붙 깨짐) → 이듬해 실제 KRX 배당·소각 백테스트 | 무료 `DART` *(선택 T4 GPU)* | 연 1회 · 가설 검증 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_10y_promise_vs_outcome.ipynb) |
| **18** | `notebooks/colab_first_cut_early_warning.ipynb` | 21년 KRX 전 종목(4,993건) 5년 무삭감 배당주의 사상 첫 배당 삭감 D-12개월 전조 지도 & 2026 경고등 진단 | 불필요 (캐시) | 반기·연 1회 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_first_cut_early_warning.ipynb) |
| **19** | `notebooks/colab_crash_game_generator.ipynb` | `1in8b.life` 스타일 랜덤 10년(2005~2016 실제 월별 데이터) 배당성장 생존 시뮬레이터 (배속·같은 해 3인 대조·다크모드·KO/EN) | 불필요 (캐시) | 수시 체험 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_crash_game_generator.ipynb) |
| **20** | `notebooks/colab_asset_location_tax_optimizer.ipynb` | 초기 거치금+월 적립금+기간(`1/5/10/15/20년`)+A/B/C 비중 선택 → 50:20:30(A5·B2·C3) 기준 대조군 포함 Best 1·2·3 자동 처방 & 2026.7.1 연금 외국납부 0.55배 공제·매년 리밸런싱 로드맵 | 불필요 | 연 1회 · 연말정산 전 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_asset_location_tax_optimizer.ipynb) |
| **21** | `notebooks/colab_even_if_not_screener.ipynb` | 「만약 ~하지 않아도(Even-If-Not)」 2차 필터 — 과거 중앙값+선행 이익 혼합 EPV · 업종별 WACC · `cycle_mismatch` · `04번` 환원율 폴백 · 뉴스 중복제거/문맥 필터 · 2×2 매트릭스 HTML | 불필요 | 분기 1회 · 신규 편입 전 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_even_if_not_screener.ipynb) |
| **22** | `notebooks/colab_10y_promise_vs_action.ipynb` | **10년 기사·공시·IR 말과 행동 추적관찰** — 과거 기사 RSS 분할조회(구사명 별칭) ↔ 10년 공시 행동(배당·소각 vs 모회사/자회사 희석 vs 차질) ↔ 월봉 주가·MDD 추적 HTML | 불필요 *(선택 `DART`)* | 분기 1회 · 편입 검증 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_10y_promise_vs_action.ipynb) |

---

## ④ 구버전 연구 아카이브 (5종 · `06~11번`이 상위 호환)

<details>
<summary>아카이브 노트북 5종 펼치기 (초기 7.7년 / 9.7년 PIT 연구실)</summary>

| 노트북 | 역할 | API 키 | Colab |
|---|---|---|---|
| `notebooks/_archive/colab_backtest.ipynb` | 초기 7.7년 백테스트(2019-04~) · 장기보유 매도규칙 · 5개 필터 Ablation | 불필요 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/_archive/colab_backtest.ipynb) |
| `notebooks/_archive/colab_alpha_lab.ipynb` | 알파 팩터 연구실 · Walk-Forward · IC · 몬테카를로 500회 · PIT 시총 필터 | 불필요 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/_archive/colab_alpha_lab.ipynb) |
| `notebooks/_archive/colab_pit_builder.ipynb` | 전 종목(~2,300개사) 풀 유니버스 PIT DB 빌더 | 무료 `DART` | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/_archive/colab_pit_builder.ipynb) |
| `notebooks/_archive/colab_final_portfolio_backtest.ipynb` | 9.7년 PIT + A+B+C 적립식 통합 백테스트 | 불필요 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/_archive/colab_final_portfolio_backtest.ipynb) |
| `notebooks/_archive/colab_blind_oos_lab.ipynb` | 2017~2022 탐색 동결 → 2022~2026 봉인 OOS 검증실 | 불필요 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/_archive/colab_blind_oos_lab.ipynb) |

</details>

---

## 프로젝트 구성 & 품질 게이트

```text
dividend-backtest/
├── README.md                                  # 시스템 개요 · 카탈로그 · 아키텍처
├── docs/
│   ├── RULES_AND_SURVIVAL_DNA.md              # 1~9번 규칙 · 생존 DNA · v2 알파 · If-Then 플레이북 요약
│   ├── HANDOFF.md                             # 공개 저장소 종합 정리 & 변경 이력
│   └── analysis_report.md                     # 초기 1~3단계 전략 검증 · 데이터 진단 리포트
├── tools/
│   └── check_notebooks.py                     # 27개 노트북 pyflakes 문법/미정의변수 + executionInfo/outputs/PII CI 게이트
├── data/
│   ├── kr_fundamentals_pit.jsonl.gz           # 공개 DART 시점고정 재무·배당 (참고용)
│   ├── kr_treasury_10y_annual.csv             # 한국 국고채 10년물 연평균 금리 (ECOS)
│   └── kospi_snapshots.json                   # KOSPI 스냅샷 (오프라인 폴백 참고용)
└── notebooks/                                 # 총 27개 Colab 노트북 (01~05 실전 · 06~11 21년검증 · 12~22 심층확장 · 5종 아카이브)
```

- **자동 린트 & 프라이버시 CI (`.github/workflows/dividend-backtest-lint.yml`):** 모든 PR·푸시마다 `tools/check_notebooks.py`가 27개 노트북의 구문 오류·미정의 변수(`pyflakes`)·`executionInfo`/출력 잔존·개인정보/API 키/Drive ID/역추적 링크 유출을 자동 차단합니다.

---

## 데이터 출처 및 객관적 한계 고지

- **공개 데이터 전용:** 본 저장소는 한국 상장사의 공개 공시(OpenDART) 및 공개 시장 시세 데이터만 사용하며, 개인 보유종목·계좌·자산·식별 정보는 포함하지 않습니다.
- **최근 11.6년 OOS(2015~2026) 한계:** 21년 전체(2005~2026)에서는 생존DNA(그레이엄 27)+15%캡이 KOSPI TR(`+9.17%`)을 상회(`+13.16%`)하지만, **최근 11.6년 OOS에서는 한국 A층 단독 전략(`+6.43~7.58%`)이 KOSPI TR(`+9.40%`)을 하회**합니다. 따라서 한국 배당주 단독 알파에 의존하지 않고 미국 지수·배당성장 ETF(C층) 및 반도체(B층)와의 **A+B+C 분산 구조(`08번`)**를 기본 전제로 운용합니다.
- **벤치마크 기준:** `06~11번` 21년 통일 엔진은 배당 재투자 포함 **KOSPI TR(Total Return)** 기준으로 공정 비교합니다. *(참고: `08번` 통합 `+14.40%`는 월적립 XIRR이며 B층 대용치로 단일 대형 반도체주 `005930`을 사용한 사후편향 한계가 있습니다.)*
- **투자 면책 고지:** 본 저장소의 모든 노트북·문서·리포트는 정량 연구 및 학습 참고 자료이며 특정 종목·ETF에 대한 투자 권유가 아닙니다. 과거 백테스트 성과는 미래 수익을 보장하지 않으며, 모든 투자 판단과 책임은 본인에게 있습니다.
