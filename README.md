# Common_Everything

여러 독립 프로젝트·학습 자료·공개 실험실을 폴더 단위로 관리하는 **공개(Public) 모노레포**입니다.

---

## 프로젝트 목차

| 폴더 | 설명 | 주요 기술 / 실행 방법 | 문서 |
|---|---|---|---|
| [`dividend-backtest/`](dividend-backtest/) | 한국·미국 배당성장주 21년 백테스트(Ablation) · 전 종목 스크리너 · 절세/공시 Colab 22종 | Python, Google Colab, OpenDART · 네이버 시세 | [README](dividend-backtest/README.md) · [백테스트 Colab](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_kr_20y_krx_10y_rolling.ipynb) · [전종목 스크리너 Colab](https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/dividend-backtest/notebooks/colab_screener.ipynb) |
| [`corporate-spc/`](corporate-spc/) | 기업 재무 시계열(ROE, 배당커버리지) 통계적 공정관리(SPC) 경량 진단기 | Python 표준 라이브러리, CLI / 모듈 | [README](corporate-spc/README.md) |
| [`research/`](research/) · [`docs/`](docs/) | 관심종목 공시·IR 자동 수집 및 Gemini 3줄 요약 정적 리서치 피드 | Python, OpenDART, Gemini API, GitHub Actions | `research/collect_and_summarize.py` |
| [`meeting-recorder/`](meeting-recorder/) | 오프라인 화상회의 녹음·전사·화자분리 데스크톱 프로그램 | Python, Whisper, Windows exe 빌드(GitHub Actions) | [README](meeting-recorder/README.md) |
| [`teams-auto-join-ext/`](teams-auto-join-ext/) | Microsoft Teams 예약 회의 자동 입장 초경량 Chrome 확장프로그램 | Chrome Extension (Manifest V3) | [README](teams-auto-join-ext/README.md) |
| [`teams-auto-join/`](teams-auto-join/) | 전용 Chrome 프로필 기반 Teams 회의 자동 입장 로컬 웹 프로그램 | Python, Playwright, 로컬 웹 UI | [README](teams-auto-join/README.md) |
| [`ai-coding-curriculum/`](ai-coding-curriculum/) | 비전공자·입문자용 AI 코딩 학습 커리큘럼 (레벨 1~9, 치트시트, 용어사전) | Markdown 학습서 | [README](ai-coding-curriculum/README.md) |

---

## 저장소 운영 규칙

1. **폴더별 독립성 유지:** 각 최상위 폴더는 자체 `README.md`, 코드, 데이터/설정, 테스트를 독립적으로 관리합니다.
2. **Public 저장소 보안 원칙:** 이 저장소는 **공개(Public)**입니다. 개인 보유종목·계좌·금액, API 키(`.env`, `DART_API_KEY`, 텔레그램 토큰 등), 비공개 설정은 절대 커밋하지 않습니다.
3. **브랜치 및 PR 흐름:**
   - 기본 브랜치는 `main`이며, 새 작업은 항상 기능 브랜치(`feat/<폴더명>-<작업>`, `fix/<폴더명>-<작업>`)에서 진행한 뒤 Pull Request로 검토·머지합니다.
