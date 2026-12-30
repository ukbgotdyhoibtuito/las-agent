# Local AI Studio Agent (가칭)

내 PC에서 선택한 GGUF 모델을 llama.cpp `llama-server`로 실행하는 Windows 개인 AI 에이전트의 초기 뼈대입니다.

## 현재 범위
- PySide6 단일 창: 대화, 진행 타임라인, 중지, GGUF 선택 및 엔진 시작/종료
- llama.cpp `llama-server`: `127.0.0.1:11437` 사용. las-desktop의 11435와 분리
- 에이전트 루프: 모델 판단 → JSON 도구 호출 → 도구 결과 전달 → 최종 답변
- 고정 JSON 프로토콜: 모든 GGUF 모델에 동일하게 적용하며 모델별 예외·네이티브 tool calling 분기는 없음
- 도구 3종: 작업 폴더 파일 읽기/쓰기, 기억 저장/조회, 할 일 목록·추가·완료
- 변경 작업은 실행 전에 UI에서 사용자 승인을 받음. 작업 폴더 밖 파일 경로는 거부
- 앱 데이터는 실행 파일 옆 `data/`에 저장. 모델은 `data/models/`, 작업 폴더는 `data/workspace/`
- GitHub Actions에서 `agent-build-N` 태그로 Windows x64 포터블 ZIP 생성

## 쓸 수 있는 것
- 화면: 대화 + 오른쪽 현황판(맡은 목표, 다음 예약, 최근에 한 일). 이전 6개 탭은 이것으로 대체
- 능동 동작: 하루 첫 브리핑, 맡은 목표를 3시간마다 한 단계씩 진행(끌 수 있음, 변경 작업은 승인 필요)
- 웹 검색·페이지 읽기(승인 필요, `web.py`)
- 예약한 시각에 모델이 그 일을 직접 수행(매일 반복 가능)
- 메신저형 단일 대화와 별도 승인 카드
- 대화 안 승인 카드
- 예약: "내일 9시에 알려줘" → 그 시각에 먼저 메시지. 창을 닫으면 트레이에 남음(앱이 켜져 있을 때만 알림, 종료는 트레이 메뉴)
- 모델 받기: `모델 선택` 에서 추천 GGUF 를 내려받거나 내 파일 선택 (`download.py`)
- 대화(앱을 껐다 켜도 유지, 최근 50번), 새 대화
- 도구: 작업 폴더 파일 목록·읽기·쓰기, 기억 저장·조회, 할 일 목록·추가·완료, 현재 시각
- 기억·할 일 보기·삭제, 작업 폴더 열기
- 업데이트: 실행 시 새 `agent-build-N` 이 있으면 알림, `업데이트 확인` 버튼. `data/` 는 보존 (`updater.py`)

## 아이콘
Local AI Studio 의 파랑 + ✳ 에 도는 궤도와 점을 더함. 그림은 `app_icon.py`, `python app_icon.py` 로 `assets/app.ico` 재생성(Pillow 필요).

## 구조
| 경로 | 역할 |
|---|---|
| `main.py` | PySide6 창, 채팅, 승인 UI |
| `engine.py` | 별도 데이터 경로·포트, llama-server 실행, OpenAI 호환 API |
| `agent.py` | 모델 응답 JSON 파싱과 에이전트 반복 실행 |
| `tools.py` | 세 도구의 스키마·실행, 경로 제한, SQLite 기억/할 일 |
| `scripts/prepare-engine.ps1` | 공식 llama.cpp Windows CPU 런타임 준비 |
| `.github/workflows/windows-portable.yml` | 태그 기반 Windows 포터블 ZIP 빌드 |

## 실행 (Windows)
1. Python 3.11 이상 설치
2. `setup.bat` 실행: 가상환경·PySide6 설치 및 llama.cpp CPU `llama-server.exe` 준비
3. GGUF 파일을 `data/models/`에 넣거나 앱의 모델 선택에서 파일 선택
4. `run.bat` 실행
5. 모델을 선택하고 시작한 뒤 대화 입력

별도 Ollama 설치는 필요하지 않습니다. 최초 런타임 준비에는 인터넷 연결이 필요하며, 모델 추론은 로컬에서 수행됩니다. GPU 백엔드 선택은 현재 범위에 포함하지 않았습니다.

## JSON 프로토콜
모델은 도구 호출 시 다음 단일 형식을 출력합니다.

```json
{"type":"tool","tool":"workspace","arguments":{"action":"read","path":"notes.txt"}}
```

최종 답변은 다음 형식입니다.

```json
{"type":"answer","content":"사용자에게 보여 줄 답변"}
```

도구 이름은 `workspace`, `memory`, `todo`, `time`, `reminder`, `web` 여섯 가지입니다. 각 도구의 action과 인수는 앱과 동일한 고정 스키마를 사용합니다. 모델 응답은 JSON 객체 하나로 파싱하며 형식이 잘못되면 도구를 실행하지 않고 오류 메시지를 표시합니다. 시스템 프롬프트에는 JSON 사용법과 도구 목록만 포함합니다.

## 보안·승인
- 파일 읽기는 `data/workspace/` 아래의 UTF-8 텍스트 파일만 허용합니다.
- 파일 생성·수정은 매번 사용자 승인을 받은 뒤 실행합니다.
- 기억 저장과 할 일 추가·완료도 변경 작업으로 보고 승인합니다.
- 절대 경로, 드라이브 경로, `..`, 심볼릭 링크를 통한 작업 폴더 탈출을 거부합니다.
- 도구 실행은 앱 내부 코드가 모델의 의도를 추측해서 발생시키지 않습니다. 모델이 JSON 도구 호출을 명시적으로 반환해야 합니다.
- 중지 버튼은 진행 중인 모델 HTTP 요청을 끊고 반복 루프를 종료합니다. 이미 승인 후 실행 중인 짧은 파일/SQLite 작업은 원자적으로 끝날 수 있습니다.

## 빌드
`main` 에 푸시하면(md 만 바뀐 경우 제외) GitHub Actions `Windows portable` 이 빌드하고 `agent-build-N` 릴리스에 `Local-AI-Studio-Agent-Windows-x64.zip` 을 올립니다. N 은 워크플로 실행 번호입니다.

## 확인한 것 / 확인하지 못한 것
- 확인한 것: 참고 저장소의 `PROJECT-CONTEXT.md`, `engine_runtime.py`, `agent_runtime.py`, `scripts/prepare-engine.ps1`, `.github/workflows/qt-windows-package.yml`을 읽고 별도 포트·데이터 폴더·llama-server 준비 방식과 통일 JSON 에이전트 패턴을 참고했습니다. 참고 저장소 파일은 수정하지 않았습니다.
- 변경 전 기준선: 2026-12-30 `main`의 `499e5d0` 커밋과 GitHub Actions `Windows portable` 빌드 11을 확인했습니다. Python 소스 컴파일, llama.cpp CPU 런타임 준비, PyInstaller 포터블 폴더 구성, ZIP 업로드와 `agent-build-11` 릴리스가 성공한 상태였습니다.
- 확인한 것: 이번 변경 커밋 `4b19481`의 GitHub Actions `Windows portable` 빌드 13이 성공했습니다. Python 소스 컴파일, 단위 테스트 9개, llama.cpp CPU 런타임 준비, PyInstaller 빌드, 포터블 ZIP 업로드와 `agent-build-13` 릴리스까지 완료됐습니다.
- 아직 확인하지 못한 것: 실제 Windows PC에서 GUI를 조작하며 GGUF 추론, 승인·거절, 중지, 예약 실행을 직접 확인하는 실기 테스트는 남아 있습니다.
- 코드 정적 검사는 커밋·푸시 전에 수행하도록 워크플로에 포함했습니다.

## 다음 할 일 (12-30 코드 점검 기준, 위에서부터)
- [ ] **능동형 에이전트 아키텍처:** Muse·Pickle 제품 분석을 바탕으로 장기 작업, 목표, 백그라운드 실행, 선제 알림을 구현합니다. 상세 설계는 `docs/ACTIVE_AGENT_RESEARCH.md` 참고.
- [ ] **GPU(Vulkan) 런타임:** 지금은 CPU 전용. las-desktop 방식 재사용.
- [ ] **여러 대화 목록**, 답변 스트리밍, 마크다운 표시.
- [ ] Windows 에서 실제 GGUF 로 채팅·도구 호출·중지·승인 거부 확인.
