# 배당성장주 시스템 종합 정리 & 다음 세션 인수인계 (`HANDOFF.md`)

> **최종 업데이트:** 2026-11-30 (KST)  
> **기본 브랜치 / PR:** `Common_Everything` → `copilot/ai-coding-curriculum` (**PR #10~#17 MERGED**)  
> **보안 원칙:** 본 문서는 공개 저장소용 인수인계 문서입니다. 개인 계좌 금액·보유 수량·명의·시트 ID·API 키는 일절 기록하지 않습니다.

---

## 1. 한눈에 보는 완료 현황 (배당성장주 검토·운용 체계 완성도)

현재 배당성장주 투자에 필요한 **① 자동 모니터링·정기 판정**, **② 21년 KRX 기준선 통일 백테스트·과적합 검증**, **③ 실전 의사결정 5종 리포트(스크리닝·정성감사·우선주·현금흐름/절세·스트레스 테스트)**가 구축되었으며, 2026-11-29~30 전수 정합성 감사 · 잔존 3건 보완 · 3층 액면분할/무상증자 보정까지 완료되었습니다.

| 영역 | 담당 저장소 | 실행 방식 | 상태 |
|---|---|---|---|
| **일상 공시 감시 · 실적 리포트 · 정기 판정 · 리밸런싱** | 비공개 운영 트래커 (`dividnd-stock-tracker`) | GitHub Actions + `cron-job.org` **완전 자동** (텔레그램 + Google 시트) | ✅ 구축 완료 *(월 2,000분 한도 리셋 확인 필요)* |
| **월간 전 종목 스크리너 (11p PDF)** | 비공개 운영 트래커 (`monthly-screener.yml`) | 매월 1일 10:00 KST **자동** (텔레그램 PDF) | ✅ **PR #144 · PR #145 머지 완료** *(감사 패치 + 3층 분할·무상 보정 + 단위시험)* |
| **전략 백테스트 · 블라인드 OOS · PIT DB 연구실** | `Common_Everything/dividend-backtest` | Google Colab 수동 실행 (연구·검증용) | ✅ 9개 노트북 완료 (`06~09` 100% 기준선 통일 · 1개월 시차 무상증자 복원) |
| **실전 의사결정 보조 리포트 5종 (A4 PDF)** | `Common_Everything/dividend-backtest` | Google Colab 수동 실행 → Drive 자동 저장 | ✅ 5개 노트북 감사 패치·3층 기업행위 보정·실행 검증 완료 |

---

## 2. 두 저장소별 검토 항목 & 리포트 카탈로그

### A. 기존 비공개 트래커 (`dividnd-stock-tracker`) — "가만히 있어도 자동으로 오는 것"

| 주기 · 시각 (KST) | 워크플로 / 모듈 | 검토 내용 | 받는 리포트 / 채널 |
|---|---|---|---|
| **화~금 09:15** | `track.yml` (`daily`, `earnings-auto`) | 전날 주요 공시(배당·자사주·소각·유/무상증자·합병·분할·감자·최대주주·밸류업·실적·주주환원 공정공시), 현금배당 기준일/지급일 파싱, 고배당기업(분리과세) 여부, 약속표 갱신 감지, 매도 검토 72시간 재대조 | 텔레그램 알림 + 새 실적 공시 시 **실적 추적 HTML 리포트(+IR 발췌)** 자동 첨부 |
| **월 09:15** | `track.yml` (`weekly`) | 최근 7일 공시, 주가·52주 낙폭, 시트 연동 포트폴리오 손익, 임원·5% 큰손 장내매매 변동, 금주·차주 확정 일정 | 텔레그램 주간 요약 + 주말 실적 공시 시 HTML 리포트 |
| **매월 1일 09:15** | `track.yml` (`전체 판정`, `rebalance`, `dashboard`, `calendar`) | 1~9번 정량 기준 재계산, 품질 종합·상태 등급·경고 신호 ①~⑧, 재투자 순위, A/B/C 바구니 비중·상한 점검, 향후 3개월 일정 | 텔레그램(요약 + 종목별 그래프 HTML + 리밸런싱 HTML + 일정 달력) + Google 시트(`판정`·`판정 이력`) + `reports/해설/` 커밋 |
| **매월 1일 10:00** | `monthly-screener.yml` (`run_screener.py`) | 코스피·코스닥 시총 3,000억+ 전수 스캔, 생존 DNA(그레이엄 27 · 상대 70% 저변동성) / 알파 순위(배당 중복제거), C층 절세계좌 ETF 재배치 가이드 | 텔레그램 요약 + **A4 PDF** + Actions 아티팩트(30일) |
| **6·9·12월 1일** | `track.yml` (`quarterly --auto`) | 보유 종목 공통 지표 나란히 비교, 종목별 실적 방향 요약, 동종 업종 피어 비교, 확인 필요 종목 추출 | 텔레그램 **분기 점검 HTML** + Google 시트 `결정 기록` 탭 자동 추가 |
| **4월 1일** | `track.yml` (`annual`) | 분기 점검 + 전 종목 후보 탐색 요약 + 신규 편입 후보 TOP 5 + 지난 1년 회고 *(전 종목 후보 탐색은 1.5시간 소요로 수동 실행 후 재실행)* | 텔레그램 **연간 점검 HTML** |
| **매일 18:52 예약** | `watchdog.yml` | 일간·주간·월간 실행 누락/실패 감시, 토큰 만료·연간 할 일 리마인드, 월요일 정상 생존 신호 | 텔레그램 경보 / 생존 신호 |
| **수동 버튼(요청형)** | `track.yml` (`workflow_dispatch`) | 임의 종목 검토, 매도 검토(72시간 쿨다운 포함), 특정 분기 실적 추적, 전 종목 후보 탐색, 최근 30/90일 공시, 백지 점검(`blind-review.yml`) | 텔레그램 + 저장소 리포트 |

---

### B. 이번 `Common_Everything/dividend-backtest` — "필요할 때 Colab에서 돌리는 연구 + 고가독성 PDF 도구"

#### 1) 실전 의사결정 & 리포트 5종 (운영 보조 핵심)

| # | 노트북 | API 키 | 검토 항목 | 생성 리포트 (Drive 자동 저장) | 권장 주기 |
|---|---|---|---|---|---|
| **01** | `colab_dividend_cashflow_sim.ipynb` | **불필요** | 10년 배당 현금흐름(층별 독립 배당원장 · Yahoo 10년 실측 몬테카를로 5,000회), 2026 고배당 분리과세(조특법 §104의27), 건보료 피부양자(2,000만)·소득월액(1,000만) 경보, 물가 2.5% 실질구매력 | **5페이지 A4 가로 PDF** + HTML + CSV (`MyDrive/Colab Notebooks/dividend_cashflow_sim/reports/`) | 반기 1회 · 자산/적립금 변경 시 |
| **02** | `colab_portfolio_stress_test.ipynb` | **불필요** | **8대 위기**(2008·2020·2022·AI -50%·금융규제·원화강세·복합위기 미국-25%+환율-10%·3년 L자형 횡보) 방어력 & 배당 유지율, 10년 주간 상관 히트맵(520주), 폭락장 회복, 3단계 행동 매뉴얼(국내 개별주 양도세 비과세 반영) | **5페이지 A4 가로 PDF** + HTML + CSV (`MyDrive/Colab Notebooks/dividend_stress_test/reports/`) | 반기 1회 · 비중 큰 변동 시 |
| **03** | `colab_preferred_tracker.ipynb` | **불필요** | 국내 대표 우선주 vs 보통주 10년 총수익·괴리율 백분위, TTM(특별배당 표기)·FY 확정 분리, 375일 중복합산 방지, 유동성 10억 기준 SSOT 경보 | **5페이지 A4 가로 PDF** + HTML + CSV (`MyDrive/Colab Notebooks/dividend_preferred/reports/`) | 분기 1회 · 우선주 매수 전 |
| **04** | `colab_screener.ipynb` | 무료 `DART` | 매년 4~5월 전 종목 스크리닝(그레이엄 27 · 상대 70% 저변동 · PBR 결측 차단 · 알파 배당 중복제거 · `05번` 정성주의 배지 자동연동), C층 절세계좌(연저펀·IRP·ISA) ETF 재배치 가이드 | **A4 PDF** + HTML + CSV (`MyDrive/Colab Notebooks/dividend_screener/reports/`) | 연 1회 (4~5월 사업보고서 확정 후) |
| **05** | `colab_qualitative_ai_monitor.ipynb` | 무료 `DART` (+선택 `GEMINI`) | OpenDART 공시 원문 + Drive IR PDF → 신호 ⑤·⑥·⑦ 정성 감사 + `qualitative_summary_latest.csv` 자동 내보내기(`04번` 연동) *(HTTP 402 시 원문 번들 자동 저장)* | **A4 PDF** + HTML + CSV + 원문 번들 (`MyDrive/Colab Notebooks/dividend_qualitative/reports/`) | 분기 1회 · 대형 공시 시 |

#### 2) 전략 검증 & 백테스트 연구실 9종 (2026-11-30 기준선 100% 통일)

| 노트북 | API 키 | 역할 및 검증 내용 |
|---|---|---|
| `colab_backtest.ipynb` | 불필요 | 기본 전략 A vs 보완 전략 B 과거 백테스트(2019-04~), 장기보유 매도규칙, 5개 필터 Ablation (아카이브) |
| `colab_alpha_lab.ipynb` | 불필요 | 알파 팩터 연구실 · Walk-Forward · IC · 몬테카를로 500회 · PIT 시총 필터 4중 검증 (아카이브) |
| `colab_pit_builder.ipynb` | 무료 `DART` | 코스피·코스닥 전 보통주(~2,300개사) 풀 유니버스 PIT DB 빌더 (아카이브) |
| `colab_final_portfolio_backtest.ipynb` | 불필요 | 9.7년 PIT + A+B+C 적립식 통합 백테스트 (아카이브) |
| `colab_blind_oos_lab.ipynb` | 불필요 | 진성 블라인드 OOS 검증실 (2017~2022 탐색 동결 → 2022~2026 봉인 채점, 아카이브) |
| `06` `colab_kr_20y_krx_10y_rolling.ipynb` | 무료 `KRX_ID/PW` | 한국 21년(2005~2026) KRX 생존편향 0% · PIT 전진 분위수(미래참조 0%) · 10년 블라인드 롤링(12개 창) · 그레이엄 27 vs `PBR≤1.8` 대조 · 6p PDF |
| `07` `colab_kr_20y_krx_blind_stress.ipynb` | 불필요 (Drive 캐시) | 한국 21년 KRX 4대 심화 검증실 (10년학습→11.6년 봉인 OOS · 그레이엄 27 vs `PBR≤1.8` vs `04번 실전정합` · 매도규칙 5종 · 21년 적립식 · TOP3 제거 · 5p PDF) |
| `08` `colab_kr_us_abc_21y_backtest.ipynb` | 불필요 (Drive 캐시) | 한국+미국 A+B+C 21년 통합 실측 백테스트 (`SPY70+QQQ30` 및 **실전형 `S&P500 67% + SCHD 33%`** + 국내 절세계좌 세후 수익 비교 · `50/20/30` vs `40/15/45` · 6p PDF) |
| `09` `colab_kr_20y_graham_ab_test.ipynb` | 불필요 (Drive 캐시) | 생존DNA 밸류 게이트 21년 A/B 정밀 검증 (현행 `PBR≤1.8` vs 그레이엄 `PER≤15 & PER×PBR≤27` · 구제 종목 전수 검증 · 5p PDF) |

---

## 3. 3대 백테스트 표본 간 성과 차이 & 객관적 한계 (2026-11-30 통일 기준)

동일 전략이라도 **유니버스(생존편향 여부)·검증 기간·종목 수·15% 캡 여부**에 따라 성과가 크게 달라집니다. 과도한 낙관을 배제하고 아래 객관적 수치를 기준으로 의사결정합니다.

| 검증 체계 | 표본 · 기간 | 생존편향 | 핵심 전략 연복리(CAGR) | 벤치마크(KOSPI TR) | 해석 및 핵심 한계 |
|---|---|---|---|---|---|
| **구버전 7.7년 (`colab_backtest`)** | 374개사 · 2019~2026 | 존재 (생존주 역추적) | 전략 A/B 높게 추정 | 가격지수 비교 | 생존편향과 단기(7.7년) 강세장 구간이 겹쳐 참고용 아카이브로만 사용 |
| **PIT 알파랩 (`colab_alpha_lab`)** | 1,252개사 · 9.7년 | 낮음 (PIT 시총) | 전략 A 단독 `+2.30%` 수준, DPS/수익성 IC 음수 구간 존재 | KOSPI TR 상회 실패 구간 | 한국 시장에서 단순 2팩터(배당·수익성) 단독 선형 알파는 약하며, 저밸류·저변동 필터 결합이 필수 |
| **21년 KRX 통일엔진 (`06~09번`, PIT 전진분위수 · 1개월 시차 무상증자 보정)** | 전 종목 1,347행 · 2005-04~2026-11 (21.6년) | **0% (상폐 현실 반영)** | 그레이엄 27 연리밸 **`+12.03%`** / 10년보유+15%캡 **`+13.16%` (14.50억)** / 21년 적립 **`+10.96%` (9.86억)** | **`+9.17%` (6.68억)** | **① 최근 11.6년 OOS(2015~2026) 열위:** 그레이엄 27(`+7.06%`)·원본 `PBR≤1.8`(`+6.46%`)·15%캡(`+6.43%`) 모두 KOSPI TR(`+9.40%`) 하회.<br>**② 대박주 의존성:** 21년 구간에서도 TOP 3 종목 제외 시 KOSPI TR 근접/하회.<br>**③ 4월 재무시차:** 4월 KRX 원시 스냅샷은 직전 `FY(y-2)` 혼재 가능(`SNAPSHOT_MONTH=5` 선택 지원). |
| **A+B+C 21년 통합 (`08번`, 실전 `S&P67+SCHD33`)** | 한국 배당(15%캡)+반도체+미국 원화 · 21.6년 | **0%** | `50/20/30` 거치 **`+14.34%` (18.19억)** · 적립 **`+14.40%` (15.63억)** (MDD `-38.0%`, 샤프 `0.66`)<br>`40/15/45` 거치 **`+13.91%` (16.77억)** · 적립 **`+14.41%` (15.64억)** (MDD `-35.1%`, 샤프 `0.71`) | KOSPI TR `+9.17%` (MDD `-49.7%`) | **결론:** 한국 배당주(A층) 단독 알파에 의존하기보다, **미국 지수·배당성장 ETF(C층, 연저펀·IRP·ISA 절세계좌 활용) + 반도체(B층) 결합**이 최근 10년 OOS 열위와 MDD를 구조적으로 방어하는 핵심 장치임. |

---

## 4. 해결 완료된 핵심 기술·정합성 이슈 (재발 방지 메모)

1. **`06~09번` 백테스트 기준선 100% 통일 & 1개월 시차 무상증자 복원 (2026-11-30 완료):**
   - `REF_KOSPI_2026` 미래참조 제거 → 매 리밸런싱 연도 기준 PIT 횡단면 분위수(`mcap q70`, `tv q50`) 적용, 한국 무상증자 권리락(`t-1`월) vs 신주상장(`t`월) 1개월 시차 감지 추가(`+1,192건` 복원) → 4개 노트북 1,347행 · 21년 거치(`14.50억 / +13.16%`) · 연리밸(`+12.03%`) · KOSPI TR(`6.68억 / +9.17%`) · 21년 적립(`9.86억 / +10.96%`) · 11.6년 OOS(`+7.06%` vs 원본 `+6.46%`) 소수점 2자리까지 100% 일치 검증.
2. **`04번` 스크리너 3층 분할·무상증자 보정 & 버그 패치 & `05번` 정성 감사 연동 (2026-11-30 완료):**
   - **3층 기업행위 보정:** ① `face_value` 액면분할/병합 + ② OpenDART `fricDecsn`·`pifricDecsn` 공식 무상증자(유상·CB·합병 희석 100% 보존) + ③ 네이버 확정연도 수정기준 `DPS/BPS` 교차 확인 기반 FY 이후 분할 보정 및 DART `stockTotqySttus` 천주/백만주 단위 오류 가드 적용 → `6번`(희석)·`9번`(10년 PBR)·`4번`(WACC 시총)·`1번`(가짜 배당삭감)·`buyback_eff` 정합화 완료.
   - 그레이엄 27(`PER ≤ 15 & PER×PBR ≤ 27`)·상대 70% 저변동성(상한 55%) 동기화, PBR 결측 우회 차단(`fin_pbr_exempt`), `alpha_score` 현금배당 이중계산 제거(`yield_fy 20% + pure_buyback_yield 20%`), `05번` `qualitative_summary_latest.csv` 자동 조인, C층 초과분 연저펀·IRP·ISA 국내상장 미국 ETF(2:1) 안내 반영.
3. **`03번` 우선주 375일 5분기 중복합산 수정 & 특별배당 구분 (2026-11-29 완료):**
   - 365일 기준 + 최근 4분기 상한 적용으로 `현대차3우B` 배당률 정상화(`8.83% → 7.07%`), `삼성전자우` 2026-3Q 특별배당 포함 TTM(`4.06%`)과 FY 확정 배당을 명시 구분, 유동성 하한 `MIN_LIQ_EOK = 10.0억` SSOT 통일.
4. **국내 상장 개별주 세금 전제 정정 (2026-11-29 완료):**
   - 국내 상장 개별주(비대주주) 일반계좌 매매차익은 **양도소득세 비과세(증권거래세·수수료만 발생)**로 `02번` 및 가이드 문구를 정정하고, 4월 정기 점검 시 무매도 자연복원 vs 15% 초과분 25~50% 단계 축소를 객관 비교하도록 개선.
5. **기존 해결 이슈 유지:** Yahoo Finance `KRW=X` 이상치(`(s >= 800) & (s <= 2000)` 필터), Colab Drive 마운트 재시도/폴백, Gemini `HTTP 402` 원문 번들 폴백 + `HTTP 404` 실시간 모델 탐색 폴백, WeasyPrint + NanumGothic PDF 시각 검수 표준화.

---

## 5. 다음 세션 / 사용자 후속 체크리스트 (할 일)

- [x] **1. `Common_Everything` PR #10~#17 머지 완료:** 기본 브랜치(`copilot/ai-coding-curriculum`) 기준 `01~09번` 감사 패치 · 잔존 3건 보완(`P1-2` `call_years` · `P0-1` `06` 헤더 · `P1-4` `05` Gemini 404 자동탐색) · 3층 액면분할/무상증자 보정 · `06~09` 1개월 시차 무상증자 복원 반영 완료.
- [x] **2. 비공개 트래커(`dividnd-stock-tracker`) PR #144 · PR #145 머지 완료:** `monthly_screener/run_screener.py` 감사 패치·`D3`·`D4`·3층 기업행위 보정 및 오프라인 단위시험(`tests/test_monthly_screener_corp_actions.py`, 4/4 PASS) `main` 머지 완료.
- [ ] **3. [우선] Drive 실행본(모바일 HTML 셀 추가본) ↔ GitHub `PR #17` 단일 통합:**
  - 별도 작업으로 Google Drive 실행 폴더 노트북(`01~09`)에 모바일 앱형 인터랙티브 HTML 생성 셀이 추가되면서, Drive 활성본(`04`, `06~09`)에는 `PR #17` 핵심 셀이 아직 병합되지 않았고 GitHub에는 모바일 HTML 셀이 미반영된 양방향 분기 상태임.
  - 다음 세션에서 GitHub 최신 핵심 셀(`PR #17`) + 모바일 HTML 마지막 셀을 단일 통합한 뒤 Drive 활성 ID로 업데이트 권장 *(세부 Drive 파일 ID는 비공개 Drive `HANDOFF_dividend_system_2026-11-30.md` 참조)*.
- [ ] **4. `dividnd-stock-tracker` GitHub Actions 월 2,000분 한도 리셋 확인:**
  - GitHub `Settings → Billing and plans → Plans and usage`에서 리셋일을 확인하고, 리셋 후 **매월 1일 `전체 판정`(09:15 KST) · `monthly-screener`(10:00 KST) 텔레그램 수신** 정상 동작을 확인하세요.
- [ ] **5. (선택) 평상시 운영 루틴 유지:**
  - 매일·매주·매월 자동 알림은 기존 비공개 트래커 텔레그램으로 수신.
  - 반기/분기/연간 점검 시에만 `01~05번` Colab을 선택 실행하고, `06~09번`은 연 1회(4~5월 KRX 갱신) 또는 전략 규칙 변경 시에만 실행.

---

## 6. 다음 에이전트 세션을 위한 작업 수칙

1. **저장소 경계 엄수:** `khs0221/dividnd-stock-tracker`는 사용자의 명시적 승인 없이 절대 수정·푸시하지 마세요 (승인된 경우에도 PR 경유, `main` 직접 푸시 금지).
2. **공개 저장소 프라이버시 엄수:** `khs0221/Common_Everything`은 **Public** 저장소입니다. 개인 계좌 평가액, 보유 수량, 가족 명의, 비공개 Google 시트 ID, 개인 맞춤 PDF, 개인 Drive 파일 ID는 절대 커밋하지 말고 비공개 Google Drive 또는 로컬 `/tmp`에서만 다루세요.
3. **비공개 마스터 인수인계서 먼저 확인:** Google Drive 접근이 가능한 세션이라면 `Colab Notebooks/HANDOFF_dividend_system_2026-11-30.md`(최신 날짜본)를 최우선으로 읽어 활성 Drive 파일 ID와 개인 계좌 컨텍스트를 확보하세요.
4. **시각·단위 검증 원칙:** PDF 리포트나 차트를 수정할 때는 WeasyPrint 렌더링 페이지 수와 레이아웃을 검수하고, 스크리너 기업행위 로직 수정 시 `python3 -m unittest discover -s tests -p 'test_monthly_screener_*.py' -v`로 회귀를 검증하세요.
5. **Google Drive CLI 참고:** `gdrive mutate update <FILE_ID> <LOCAL_PATH> --mime-type "application/vnd.google.colaboratory"` (노트북 갱신 시 MIME 타입 지정 필수, `_삭제해도됨_구버전백업/`으로 이동된 구 ID를 건드리지 않도록 반드시 `gdrive readonly ls`로 활성 ID 확인 후 갱신).

---

## 2026-11-30 동기화 패치 내역 (02 · 04 · 06 · 07 · 10번 통합)

* **신규 노트북 추가 (`notebooks/colab_kr_smallcap_liquidity_ab.ipynb`)**: 21.6년 KRX 소형주(시총 3,000억 vs 1,000억) · 유동성 5시나리오 A/B 검증 및 최종 실전정합(ERP+5%p · 금융 35% 상한 · 그레이엄 27 · 시총 1,000억/유동성 10억↑ 우선 정렬) 검증 추가.
  * 실전정합(통합 금융분류 반영): 21Y 15%캡 **`8.08억` (`+10.14%`, MDD `-48.7%`, 샤프 `0.32`)** · 연리밸 **`+10.38%`** · 11.6Y OOS **`+7.58%`**
  * 벤치마크 KOSPI TR (06~08·10번 1/12 월별 복리식 100% 일치): 21Y **`6.68억` (`+9.17%`, MDD `-49.7%`)** · OOS **`+9.40%`**
* **04번 (`colab_screener.ipynb`)**: `MIN_MCAP_EOK = 1000` · `REL_VOL_USE_LIQ_POOL = True` · 순수 CSS 모바일 HTML 생성기 통합, `HOLD_OPT_BY_COMMON.get(d["ticker"], {})` 복구, `mobile_html_str` Self-Check 복구, `eps_prev` 보정 단위 일치, `tp/canc/acq` `None` 합산 방어, 45일 정정공시 예외 경고 로깅, 금융분류 회귀 Assert 7종목 추가.
* **금융업 분류 기준 통일 (`04` · `06` · `07` · `10`번)**: 4개 노트북에 동일한 정규식(`해상|손해` 포함, `생명(?!과학|공학|자원)`, `KB금융`, `금융지주`, `금융리스`) 적용 — KRX 1,244종목 대조 기준 불일치 15건 → **0건**.
* **02번 (`colab_portfolio_stress_test.ipynb`)**: 표 01 동적 헤더 바인딩(`P1-4`) 및 드리프트 방지 Self-Check 추가.
* **07번 (`colab_kr_20y_krx_blind_stress.ipynb`)**: 과열 익절 Leave-3-Out / 11.6Y OOS 분해 검증(`P0-2`) 및 리포트 하드코딩 제거.
* **CI 재발 방지**: `dividend-backtest/tools/check_notebooks.py` (`pyflakes` + 개인정보 정규식 스캔) 및 `.github/workflows/dividend-backtest-lint.yml` 추가.

## 2026-12-01 후속 동기화 및 버그 수정 내역 (`04` · `06` · `07`번)

* **04번 (`colab_screener.ipynb`)**:
  * Cell 8 모바일 게이지 키 버그 수정(`has_whole`/`b_weights` 연동) 및 상시 리밸런싱 액션 가이드(C층 미국 ETF 2:1) 반영.
  * Cell 6 과열 분할 익절 경보(`PBR > 3.0` + 선행 `fPER > 25`) 반영 및 **우선순위 보완** — 최근 1회 배당 삭감 또는 품질 `부분 부합` 종목에서 관찰 사유가 과열 경보에 가려지지 않고 병행 표시되도록 수정.
  * Cell 7·8 리밸런싱 안내 문구에서 A층 초과 / C층 미달 조건을 각각 동적으로 표기하도록 보완.
* **06번 (`colab_kr_20y_krx_10y_rolling.ipynb`)**: TOP 3 / 04번 적용중 하이라이트 및 모바일 HTML `top3-box` 파서 동기화.
* **07번 (`colab_kr_20y_krx_blind_stress.ipynb`)**: 과열 익절 세부 조건 4종 비교(`overval`, `overval_cape3`, `overval_both`, `overval_pbr3`), 04번 실전정합 결합 검증, 실제 발동 종목 1년 후 수익률 적중률 검증 동기화.

## 2026-12-05 동기화 및 v2·모바일 HTML 패치 내역 (`04` · `11`번)

* **신규 노트북 추가 (`notebooks/colab_b_cycle_rotation_21y.ipynb`)**: 11번 B층(반도체·AI) 사이클 출구·주도주 로테이션 21년 검증 추가(강세 구간 한·미 반도체 유지 vs 확정 EPS 감소 매도 선반영 함정 vs 본업 안착 A50/C50 출구 1순위 비교, 한국 대장주 로테이션·코스피200 ETF 중복 기각).
* **04번 (`colab_screener.ipynb`) v2 고도화 및 모바일 HTML 패치 반영**:
  * 업종분리 절대밸류(30%) + 저변동(30%) + 통합 총주주환원수익률(올해 배당률+3년 평균 순자사주 소각수익률, 40%) 알파점수 개편, 밸류업 금융주 절대 저평가 구간(`PER≤10 & PBR≤1.0`) 9번 상대 WARN → 중간 완화, 총환원형(자사주 소각 중심) 별도 레이더(`TR_RADAR_VIEW`) 분리 추가.
  * Cell 5 `merge_long_quarters` DART+네이버 최종 병합 후 분기 매출 이상치 2차 방어(`_sanitized_rev`) 및 Cell 6 `_build_strength_caution` `forward_sh_yield` 우선 참조 통일.
  * Cell 8·9 `(55%)(상한 55%)` 변동성 상한 중복 표기 제거(`.removesuffix`).
  * Cell 9 모바일 HTML 패치: `.seg-bar` 5탭 1줄 정렬(`repeat(5,minmax(0,1fr))` + `min-width:0; text-overflow:ellipsis`), `_mob_clean_str` + JS 이중 가드로 `nan`/`None` 문자열 0건화(`plan_df` 포함), `<span class="dq-d">` 분할 파싱으로 `qItems` 괄호 미닫힘/YoY 중복 0건화, 상세시트 `"-억"` 방어, Self-Check 4항목(`candidates` + `holdings` 전수 검사) 보강.


