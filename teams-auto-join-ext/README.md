# Teams 자동 회의 참석 (Chrome 확장프로그램)

Python이나 별도 브라우저 프로세스 없이, **지금 사용 중인 Chrome에 로그인된 Teams 계정을 그대로 사용**하여 지정한 회의 ID·비밀번호(또는 회의 링크)로 자동 입장하는 초경량 Chrome 확장프로그램입니다.

## 주요 특징
- **기존 Chrome Teams 계정 그대로 사용**: 별도 재로그인 불필요
- **초경량 (총 용량 ~30KB)**: Python/Playwright/별도 Chrome 프로세스 없이 동작하여 PC 부하 없음
- **회의 ID + 비밀번호(암호) 기본 지원** *(회의 링크 URL 방식도 탭 전환으로 지원)*
- **마이크/카메라 OFF 자동 확인 후 참가** + 종료 시간 자동 퇴장 + 반복 회의 지원
- **`Win + L` 화면 잠금 지원**: 예약이 등록되어 있으면 Chrome 공식 `chrome.power` API로 시스템 절전 자동 방지
- **웹 Teams 활성 화자 타임스탬프 자동 기록**: 회의 중 현재 발언 중인 참가자 변경 이력을 로컬 JSONL 파일로 기록

## 웹 Teams 활성 화자 로깅
Teams 웹 회의(`teams.cloud.microsoft`, `teams.microsoft.com`, `teams.live.com`)에 참여 중일 때 활성 화자 변화를 감지하여 기존 Native Messaging Host(`native-host/host.ps1`)를 통해 로컬에 기록합니다.

- **출력 경로**: `%LOCALAPPDATA%\MeetingRecorder\teams_speakers.jsonl`
- **기록 형식**: UTF-8(BOM 없음) JSON Lines — `{"ts_ms": <epoch_ms>, "speakers": ["이름", ...], "meeting_title": "회의 제목"}`
- **동작 방식**: 통화 화면이 활성화된 동안 400ms 간격으로 화자를 감지하며, 화자 구성이 바뀔 때(모두 발언 종료 시 `speakers: []` 포함) 또는 발언 지속 시 5초 하트비트로 기록합니다.
- **자동 용량 관리**: 로그 파일이 5MB를 초과하면 최근 20,000줄만 유지하도록 자동 정리합니다. Native Host가 미설치된 환경에서도 기존 자동 입장 기능에 영향을 주지 않습니다.
- **필수 연동 확인**: 예전에 PC 종료용으로 Native Host를 설치하셨다면, 확장 업데이트 후 팝업의 **[연동 명령어 복사]**로 `install_host.ps1`을 **1회 다시 실행**해야 `%LOCALAPPDATA%\TeamsAutoJoinHost\host.ps1`이 최신화되어 화자 로그(`teams_speakers.jsonl`)가 기록됩니다. 팝업 상태가 **"연동됨 (PC 종료 + 화자 로그 준비 완료)"**로 표시되면 정상입니다.

## 설치 방법 (30초)
1. Chrome 주소창에 `chrome://extensions` 입력 후 Enter
2. 오른쪽 위 **개발자 모드** 토글 ON
3. 왼쪽 위 **압축해제된 확장 프로그램을 로드합니다** 클릭
4. `teams-auto-join-ext` 폴더 선택 (이미 설치된 경우 새로고침 아이콘 클릭)
5. Chrome 오른쪽 위 퍼즐 모양(확장 프로그램) 아이콘 클릭 → **Teams 자동 회의 참석**을 핀(고정) → 팝업의 **[연동 명령어 복사]**를 PowerShell에서 1회 실행합니다.
