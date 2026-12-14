# Corporate SPC Lite

기업의 재무 시계열(ROE, 배당커버리지)에 **통계적 공정관리(SPC: Statistical Process Control)** 기법을 적용하여 실적의 안정성·하방 리스크·사이클 피크아웃·구조적 훼손 여부를 진단하는 순수 Python 표준 라이브러리 기반 경량 도구입니다.

## 주요 기능

1. **단측 공정능력 지수 (`P_pl`, `P_pl_down`, 95% LCB)**
   - 기본 하한 규격(LSL): ROE `5.0%`, 배당커버리지 `1.0x`
   - 우측 상방 서프라이즈에 대한 과도한 페널티를 보정하는 $\sqrt{2}$-정규화 중앙값 기준 하방 반편차(`P_pl_down`) 및 소표본 보수 하한 신뢰구간(Bissell 95% LCB) 제공
   - 최소 표본 수 `n = 5` 미만 시 `INSUFFICIENT_DATA` 판정 (ROE와 배당커버리지를 독립 평가하여 부분 진단 지원)
   - 분산 0 또는 극소 분산 구간에서 `inf`/`NaN` 없이 `CONSTANT_ABOVE_LSL` / `CONSTANT_BELOW_LSL`로 안전 처리

2. **섹터 잔차 분리 (Self-Exclusion & Series-Wide Fallback)**
   - 각 시점별 비교 중앙값 산출 시 **자기 자신(self)을 엄격히 제외**
   - 유효 구간 중 어느 한 시점이라도 섹터 피어 수가 `3`개 미만이면 구간 중간 기준 전환(regime jump)을 방지하기 위해 전 기간을 **전체 시장 중앙값(`market_fallback`)**으로 통일

3. **Phase I / Phase II I-MR 관리도 & 피크아웃 경보**
   - 최근 시점 $x_t$의 자기 은폐(self-masking)를 막기 위해 $x_1 \dots x_{t-1}$로 Phase I 기준선(`CL`, `LCL`, `UCL`)을 산출하고 $x_t$를 Out-of-Sample 판정
   - 연속된 기간(`is_contiguous_period`)에 대해서만 이동범위(MR)를 계산하여 결측 구간 왜곡 방지
   - **Steady Compounder 가드레일**: 전 기간 ROE가 `LSL + 2.0%p` 이상이고 기준 변동계수(`CV < 0.25`)인 안정 복리형 기업은 피크아웃 오경보를 억제
   - 배당 지급 이력 후 무배당 전환(`DPS <= 0`), 자본잠식(`equity <= 0`) 시 ROE 부호 반전 차단, 엄격한 Point-in-Time(Zero Look-Ahead) 스냅샷 로드 지원

4. **정적 HTML + 인라인 SVG 리포트**
   - 외부 CDN·JavaScript 의존성 없는 단일 HTML 파일 출력
   - 모든 동적 문자열 HTML 이스케이프 처리, 결측 구간 선분 분리, 극단치 소프트 클램프(`▲`/`▼`) 지원

## 디렉터리 구조

```text
corporate-spc/
├── __init__.py
├── adapters.py                 # PIT JSONL 및 CSV/JSONL 어댑터 (Zero Look-Ahead)
├── metrics.py                  # 공정능력, 섹터 잔차, Phase I/II I-MR, 피크아웃 엔진
├── report.py                   # 정적 HTML + 인라인 SVG 리포트 생성기
├── cli.py                      # CLI 실행 진입점
├── sample_data/
│   └── quarterly_sample.jsonl  # 6개 가상 종목 × 24분기(2019Q1~2024Q4) 샘플
├── tests/
│   └── test_corporate_spc.py   # 정량 검증·경계값·Look-Ahead 차단·HTML 위생 테스트
└── output/
    └── spc_report.html         # 기본 5개 PIT 샘플 종목 진단 리포트
```

## 빠른 실행

### 1) PIT 연간 데이터(기본 5개 샘플 종목) 진단
```bash
python3 corporate-spc/cli.py --output corporate-spc/output/spc_report.html
```

특정 종목 및 기준 연도 지정:
```bash
python3 corporate-spc/cli.py \
  --source pit \
  --tickers 033780,005930,005380,029780,105560 \
  --as-of 2024 \
  --output corporate-spc/output/spc_report.html
```

### 2) 분기/연간 JSONL 또는 CSV 데이터 진단
```bash
python3 corporate-spc/cli.py \
  --source jsonl \
  --input corporate-spc/sample_data/quarterly_sample.jsonl \
  --output corporate-spc/output/quarterly_report.html
```

### 3) 테스트 실행
```bash
pytest -v corporate-spc/tests/
```

## 신호 우선순위

1. `LCL_BREACH`: 최신 기수 자본잠식(`equity <= 0`), ROE 또는 배당커버리지의 Phase II 관리하한(`LCL`) 이탈(또는 하한 미만 무변동), 또는 배당 지급 이력 후 무배당 전환(`zero_dps_after_payout`) + 약한 ROE(`P_pl < 1.0`)
2. `INSUFFICIENT_DATA`: 최신 기수 자본잠식이 없으며 ROE와 배당커버리지 모두 유효 표본 `n < 5`
3. `PEAKOUT_RISK`: 사이클 과열 상단 이탈(`PEAKOUT_OVEREXTENDED`) 또는 고점 반락(`PEAKOUT_ROLLOVER`)
4. `WATCH`: 3기 이상 연속 하락, 무배당 전환, MR 급락, 공정능력 `P_pl < 1.0`, 또는 유효 지표의 업종 대비 기업 고유 약세
5. `STABLE`: 상기 경보 미해당 (안정 관리 상태)
