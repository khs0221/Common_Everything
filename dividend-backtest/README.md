# 한국 배당성장주 백테스트 연구소 (`dividend-backtest`)

Google Colab에서 한국 배당성장주 전략을 **백테스트(장기보유 매도규칙 · Ablation 포함)**하고, **매년 4~5월 코스피·코스닥 전 종목 스크리닝 · 내 보유주 정기 검진 · 매수 배분 가이드 · A4 PDF 리포트 누적 저장**까지 수행하는 독립 실행 프로젝트입니다.

| 노트북 | 목적 | API 키 | Colab 바로 열기 |
|---|---|---|---|
| `notebooks/colab_backtest.ipynb` | **과거 백테스트(2019-04~) + 장기보유 매도규칙 + 5개 필터 분해 + PDF 리포트** | **불필요** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_backtest.ipynb) |
| `notebooks/colab_screener.ipynb` | **매년 4~5월 전 종목 스크리너 · 보유주 정기 검진 · 매수 배분 + PDF 리포트** *(개인 보유/시트는 비공개 전용)* | **무료 `DART_API_KEY`** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_screener.ipynb) |
| `notebooks/colab_alpha_lab.ipynb` | **알파 팩터 연구실 · 과적합 차단 4중 검증(Walk-Forward · IC · 몬테카를로 500회 · PIT 시총 필터)** | **불필요** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_alpha_lab.ipynb) |
| `notebooks/colab_pit_builder.ipynb` | **전 종목(~2,300개사) 풀 유니버스 PIT DB 빌더** *(Drive 자동 저장 · 2일 이어받기 -> `colab_alpha_lab` 자동 연동)* | **무료 `DART_API_KEY`** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_pit_builder.ipynb) |
| `notebooks/colab_final_portfolio_backtest.ipynb` | **최종 통합 백테스트 (버그 4종 보정 · 진성주주환원 · 상대70% 게이트 · 금융≤50% · A+B+C 적립식 · 9.7년 PIT + 14.7년 추정)** | **불필요** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_final_portfolio_backtest.ipynb) |
| `notebooks/colab_blind_oos_lab.ipynb` | **진성 블라인드(백지상태) OOS 검증실 (탐색 17~22 동결 -> 봉인 22~26 단독 채점 · 사후편향 거품 측정 · 종목수/리밸월 스트레스)** | **불필요** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_blind_oos_lab.ipynb) |
| `notebooks/colab_kr_20y_krx_10y_rolling.ipynb` | **한국 21년(2005~2026) KRX 생존편향 0% · PIT 전진분위수 · 10년 롤링 검증 (12개 창 · 그레이엄 27 vs `PBR≤1.8` · 6p PDF)** | **무료 `KRX_ID/PW`** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_kr_20y_krx_10y_rolling.ipynb) |
| `notebooks/colab_kr_20y_krx_blind_stress.ipynb` | **한국 21년 KRX 4대 심화 검증실 (11.6년 OOS · 그레이엄 27 vs `PBR≤1.8` vs `04번 실전정합` · 매도규칙 5종 · 21년 적립식 · 5p PDF)** | **불필요 (Drive 캐시)** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_kr_20y_krx_blind_stress.ipynb) |
| `notebooks/colab_kr_us_abc_21y_backtest.ipynb` | **한국+미국 A+B+C 21년 통합 실측 백테스트 (`SPY70+QQQ30` 및 실전 `S&P67+SCHD33` · 절세계좌 세후 비교 · `50/20/30` vs `40/15/45` · 6p PDF)** | **불필요 (Drive 캐시)** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_kr_us_abc_21y_backtest.ipynb) |
| `notebooks/colab_kr_20y_graham_ab_test.ipynb` | **생존DNA 밸류 게이트 21년 A/B 검증 (현행 `PBR≤1.8` vs 그레이엄 `PER≤15 & PER×PBR≤27` · 구제 종목 전수 검증 · 5p PDF)** | **불필요 (Drive 캐시)** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_kr_20y_graham_ab_test.ipynb) |
| `notebooks/colab_qualitative_ai_monitor.ipynb` | **OpenDART 공시 원문 + Drive IR PDF × Gemini AI 정성 리스크 감시기 (신호 ⑤ 배당사유 · ⑥ 환원정책 · ⑦ 자본배분 · `04번` 자동 연동)** | **무료 `DART` + `GEMINI`** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_qualitative_ai_monitor.ipynb) |
| `notebooks/colab_preferred_tracker.ipynb` | **우선주 vs 보통주 10년 총수익 · 괴리율 백분위 · 신규 매수 판독기 (TTM/FY 분리 · 유동성 10억 경보 · 5p PDF)** | **불필요** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_preferred_tracker.ipynb) |
| `notebooks/colab_dividend_cashflow_sim.ipynb` | **10년 배당 현금흐름(층별 독립원장) · 2026 분리과세 · 건보료 경보 · 실질구매력 · 몬테카를로 5,000회 시뮬레이터 (5p PDF)** | **불필요** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_dividend_cashflow_sim.ipynb) |
| `notebooks/colab_portfolio_stress_test.ipynb` | **8대 위기 스트레스 테스트(복합위기·3년 횡보 포함) · 10년 실측 상관 히트맵 · 폭락장 회복 시뮬레이터 · 행동 매뉴얼 (5p PDF)** | **불필요** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khs0221/Common_Everything/blob/copilot/ai-coding-curriculum/dividend-backtest/notebooks/colab_portfolio_stress_test.ipynb) |

> *(실전 실행은 Google Drive `Colab Notebooks/배당성장주_실행노트북/` 폴더에서 더블클릭하거나 위 배지로 바로 열 수 있습니다.)*

---

## 프로젝트 구성

```text
dividend-backtest/
├── README.md                                  # 프로젝트 안내 및 실행 방법
├── docs/
│   ├── analysis_report.md                     # 1~3단계 전략 검증 · 데이터 진단 · Colab 설계 리포트
│   └── HANDOFF.md                             # 전체 운영·연구 체계 정리 & 다음 세션 인수인계 문서
├── data/
│   ├── kr_fundamentals_pit.jsonl.gz           # 한국 상장사 374개사 공개 DART 시점고정 재무·배당 (FY2018~2024 + FY2025 실제 DPS, ~686KB)
│   ├── kr_treasury_10y_annual.csv             # 한국 국고채 10년물 연평균 금리 (2013~2025, 한국은행 ECOS)
│   └── kospi_snapshots.json                   # KOSPI 연말·3월말 스냅샷 (오프라인 폴백 참고용)
└── notebooks/
    ├── colab_backtest.ipynb                   # 백테스트(장기보유·리밸런싱·Ablation) · PDF/HTML 리포트
    ├── colab_screener.ipynb                   # 매년 4~5월 전 종목 스크리닝 · 보유주 검진 · 매수 배분 · PDF/HTML 리포트
    ├── colab_alpha_lab.ipynb                  # 알파 팩터 연구실(Walk-Forward 전진검증 · 몬테카를로 · PIT 시총 필터)
    ├── colab_pit_builder.ipynb                # 코스피·코스닥 전체 보통주(~2,300개사) 풀 유니버스 PIT DB 빌더
    ├── colab_final_portfolio_backtest.ipynb   # 최종 통합 백테스트 (9.7년 클린 PIT + A+B+C 적립식 + 14.7년 장기 추정)
    ├── colab_blind_oos_lab.ipynb              # 진성 블라인드(백지상태) OOS 검증실 (탐색/봉인 분리 · 사후편향 측정)
    ├── colab_kr_20y_krx_10y_rolling.ipynb     # 한국 21년(2005~2026) KRX 생존편향 0% · 10년 단위 블라인드 롤링 검증 (12개 창 · 15%캡)
    ├── colab_kr_20y_krx_blind_stress.ipynb    # 한국 21년 KRX 4대 심화 검증실 (11.6년 봉인 OOS · 매도규칙 5종 · 적립식 · 견고성)
    ├── colab_kr_us_abc_21y_backtest.ipynb     # 한국+미국 A+B+C 21년 통합 실측 백테스트 (50/20/30 · 40/15/45 · 환율 에어백)
    ├── colab_kr_20y_graham_ab_test.ipynb      # 생존DNA 밸류 게이트 21년 A/B 검증 (현행 PBR≤1.8 vs 그레이엄 PER×PBR≤27)
    ├── colab_qualitative_ai_monitor.ipynb     # OpenDART 공시 원문 + IR PDF × Gemini AI 정성 리스크 감시기 (⑤⑥⑦)
    ├── colab_preferred_tracker.ipynb          # 우선주 vs 보통주 10년 총수익 · 괴리율 백분위 · 신규 매수 판독기
    ├── colab_dividend_cashflow_sim.ipynb      # 10년 배당 현금흐름 · ISA/연금 절세 · 종합과세 경보 시뮬레이터
    └── colab_portfolio_stress_test.ipynb      # 6대 위기 스트레스 테스트 · 상관관계 히트맵 · 폭락장 매뉴얼
```

---

## 전체 배당성장주 운용·검토 체계 요약 (자동 트래커 vs Colab 도구)

일상적인 공시·실적·판정 자동화는 비공개 운영 트래커(`dividnd-stock-tracker`)가 담당하고, 본 저장소(`dividend-backtest`)는 **전략 검증 및 실전 의사결정 5페이지 PDF 리포트**를 제공하는 역할 분담 구조입니다. *(상세 인수인계 및 점검표는 [`docs/HANDOFF.md`](docs/HANDOFF.md) 참조)*

| 구분 | 담당 도구 | 검토 내용 & 받는 리포트 | 실행 주기 |
|---|---|---|---|
| **자동 공시·실적·판정** | 비공개 트래커 (`track.yml`, `monthly-screener.yml`, `watchdog.yml`) | 일간 주요 공시 + 실적 추적 HTML(+IR 발췌), 주간 요약(가격·손익·내부자), 월간 전체 판정·리밸런싱·시트 갱신·일정 달력·**11p 통합 스크리너 PDF**, 분기·연간 점검 HTML, 무소식 감지 | **자동** (화~금 · 월 · 매월 1일 · 분기/연간) |
| **1번 · 현금흐름/절세** | `colab_dividend_cashflow_sim.ipynb` | 10년 자산·세후 월배당(층별 독립원장 · 몬테카를로 5,000회), 2026 분리과세, 건보료·종소세 경보, 실질구매력 → **5p A4 PDF** | 반기 1회 · 자산/적립 변경 시 |
| **2번 · 위기 스트레스** | `colab_portfolio_stress_test.ipynb` | 8대 위기(복합위기·3년 횡보 포함) 방어력·배당 유지율, 10년 실측 상관 히트맵(520주), 폭락장 회복, 행동 매뉴얼 → **5p A4 PDF** | 반기 1회 · 비중 큰 변동 시 |
| **3번 · 우선주 판독** | `colab_preferred_tracker.ipynb` | 우선주 vs 보통주 10년 총수익·괴리율 백분위·TTM/FY 분리·유동성 10억 경보·신규 매수 판독 → **5p A4 PDF** | 분기 1회 · 우선주 매수 전 |
| **4번 · 연간 스크리너** | `colab_screener.ipynb` | 코스피·코스닥 전 종목 스크리닝(그레이엄 27 · 상대 70% 변동성 · `05번` 정성주의 연동) · C층 절세계좌 ETF 재배치 → **A4 PDF** | 연 1회 (4~5월) |
| **5번 · 정성 AI 감시** | `colab_qualitative_ai_monitor.ipynb` | OpenDART 원문 + IR PDF 기반 신호 ⑤⑥⑦ 정성 감사 + `04번` 연동 CSV 자동 출력 *(API 402 시 원문 번들 저장)* → **A4 PDF / 번들 `.md`** | 분기 1회 · 대형 공시 시 |
| **전략 백테스트 연구** | `06~09` (`krx_10y_rolling` · `blind_stress` · `abc_21y` · `graham_ab`) | 21년 KRX 생존편향 0% · PIT 전진분위수 통일 엔진, 11.6년 OOS, 실전 `S&P67+SCHD33` A+B+C 통합 검증 | 연 1회 · 전략 규칙 변경 시 |

---

## 백테스트 비교 전략 (전략 A vs 전략 B)

| 구분 | 전략 A (현행 정량 규칙 재현) | 전략 B (배당 함정 보완안) |
|---|---|---|
| **배당 이력 (1번)** | 최근 5년 연속 지급 · 무삭감 · DPS 5년 성장 > 0 *(과거 시점 자료 창 보정)* | 동일 + **정기 DPS 5년 CAGR ≥ 3.0%** |
| **재무·환원 품질 (2~8번)** | 2~8번 정량 판정 (`FAIL 0`, `WARN ≤ 2`, 일반/금융 경로 분리) | 동일 |
| **배당 함정·유동성 필터** | 없음 | ① **배당수익률 2.0% ~ 12.0%**<br>② **60일 평균 일거래대금 ≥ 10억 원**<br>③ **52주 고점 대비 -35% 이하 & 최근 EPS 역성장 동시 시 제외** |
| **우선순위 정렬 (C층)** | `밸류 할인 순위 + DPS 5년 성장률 순위` 합 (원형 산술평균) | 동일하되 **밸류 괴리율 ±50% 캡(윈저라이징)** 적용 |
| **운용 규칙** | 매년 4월 첫 영업일 리밸런싱(`2020-04 ~ 2025-04`), 상위 10종목 동일가중, 배당금 재투자(DRIP), 편도 거래비용 0.25%, 배당소득세 15.4% | 동일 |

---

## Colab 실행 시 자동으로 수행되는 작업

1. **한글 폰트 자동 설치 및 설정:** `fonts-nanum` 설치 및 `matplotlib` `NanumGothic` 자동 적용.
2. **공개 시점고정(Point-in-Time) 재무·배당 데이터 로드:** GitHub에서 `data/` 자동 다운로드(DART API 키 불필요).
3. **일별 수정주가·거래대금·KOSPI 실시간 수집:** 네이버 금융 `fchart`(무인증) 우선 수집 + `FinanceDataReader` / `pykrx` 자동 폴백.
4. **일별 백테스트 및 시각화 출력:**
   - 누적 수익률 추이 (전략 A vs 전략 B vs KOSPI)
   - 일별 최대 낙폭(Drawdown / MDD) 차트
   - 연도별 세후 배당금 수령액 추이 (초기 투자금 1억 원 기준)
   - 연도별 수익률 비교 막대 차트
   - 핵심 성과표 (CAGR, 누적수익률, MDD, 연변동성, 국고채 10년물 반영 샤프지수, 승률, 평균 배당수익률)
   - 연도별 선정 종목 리스트 및 전략 B 필터링 제외 사유 분석

---

## 데이터 출처 및 한계 고지

- **공개 데이터 전용:** 본 프로젝트는 한국 상장사의 공개 공시(OpenDART 집계) 및 공개 시장 시세 데이터만 사용하며, 어떠한 개인 보유종목·계좌·자산 정보도 포함하지 않습니다.
- **생존 편향(Survivorship Bias):** 구버전 374개사 표본(`colab_backtest`)은 생존 기업 역추적 표본이므로 참고용 아카이브로만 사용하며, 실전 검증은 상장폐지·합병을 현실 반영한 **21년 KRX 생존편향 0% 통일 엔진(`06~09번`)**을 기준으로 합니다.
- **최근 11.6년 OOS(2015~2026) 및 대박주 편중 한계:** 21년 전체(2005~2026)에서는 생존DNA+그레이엄 27+15%캡이 KOSPI TR(`+9.17%`)을 상회(`+12.96%`)하나, **최근 11.6년 OOS(2015~2026)에서는 한국 A층 단독 전략(`+6.61%` / 원본 `PBR≤1.8` `+5.87%`)이 KOSPI TR(`+9.40%`)을 하회**하고 TOP 3 종목 제외 시에도 지수를 하회합니다. 따라서 한국 배당주(A층) 단독 알파에 의존하기보다 미국 지수·배당성장 ETF(C층) 및 반도체(B층)와의 **A+B+C 분산 구조(`08번`)**가 필수입니다. *(상세 3대 백테스트 비교는 [`docs/HANDOFF.md`](docs/HANDOFF.md) 참조)*
- **벤치마크 기준:** `colab_backtest` 구버전의 KOSPI는 가격지수(PR)이며, `06~09번` 21년 통일 엔진은 배당 재투자 포함 **KOSPI TR(Total Return)** 기준으로 공정 비교합니다.

* `notebooks/colab_kr_smallcap_liquidity_ab.ipynb` — 21.6년 KRX 소형주(시총 3,000억 vs 1,000억)·유동성 A/B 및 실전정합 검증 (`KOSPI TR` 06~08번 100% 일치)
* `notebooks/colab_b_cycle_rotation_21y.ipynb` — B층(반도체·AI) 사이클 출구·주도주 로테이션 21년 검증 (본업 안착 A50/C50 출구 1순위 검증)

