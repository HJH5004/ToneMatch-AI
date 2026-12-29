# ToneMatch AI — Codex 개발 규칙

## 시작 규칙
사용자가 "개발 시작해", "진행해", "다음 단계"라고 하면 질문부터 하지 말고 아래 순서로 진행한다.
1. README.md, docs/STATUS.md, docs/PRD.md, docs/ARCHITECTURE.md, docs/ROADMAP.md를 읽는다.
2. STATUS.md의 Next task와 해당 docs/tasks/ 문서를 확인한다.
3. 현재 OS, Python, 의존성, Git 상태를 점검하고 변경 전 테스트를 실행한다.
4. 해당 단계의 구현·테스트·문서 갱신까지 완료한다. 완료 조건을 충족하지 못하면 정확히 기록한다.
5. STATUS.md에 구현 사항, 실제 테스트 명령과 결과, 미해결 이슈, 다음 작업을 업데이트한다.
6. 변경한 파일과 실행 방법을 사용자에게 보고한다. 다음 단계는 검증 결과에 따라 진행한다.

## 목표와 제약
- 사용자 제공 기타 레퍼런스 WAV + 클린 DI WAV + 사용자 지정 단일 VST3 효과 플러그인 → 자동 최적화된 설정, 렌더 WAV, 분석/실험 기록.
- 초기 목표: 동일 DI에서 알려진 설정으로 만든 reference를 재현하는 통제 실험.
- 타깃은 Windows 64-bit / Python 3.11. Python 3.12도 후보이며 실제 호환성을 확인한다.
- 초기 CLI 엔진에 집중. GUI, Ableton 연동, 음원 분리, 링크 다운로드, LLM, MCP, DB, 클라우드 서비스는 MVP 제외.
- 사용자가 접근 권한이 있는 로컬 음원만 입력받는다. 보호 음악을 외부에서 추출하거나 다운로드하지 않는다.
- VST 설치 파일, 유저 프리셋, 원본 음원은 읽기 전용으로 취급한다. 인증 우회 금지.
- 실제 사용자의 VST 경로와 지원 여부를 가정하지 않는다. VST가 없어도 가능한 구현과 테스트를 우선 진행한 후 필요한 경우 요청한다.

## 코드 원칙
- src/tonematch의 모듈은 입출력, 분석, loss, 호스트, 최적화, CLI 책임을 분리한다.
- Python type hint, pathlib, dataclass 등 표준 도구 우선. PEP 8, 4-space indentation, 명확한 영어 식별자.
- 라이브러리의 실제 문서와 설치된 버전의 API를 확인한다. 추정한 메서드나 파라미터를 호출하지 않는다.
- 샘플 축과 채널 축을 혼동하지 않는다. 내부 오디오 표준은 float32 (channels, frames), sample_rate는 별도 필드.
- 오디오 입력 레벨은 VST 렌더 경로에서 임의로 정규화하지 않는다. 분석 정규화는 별도 경로로 분리한다.
- 산출물은 명시된 출력 디렉터리에만 저장한다. 기존 파일 덮어쓰기는 명시적 동의/옵션 없이는 하지 않는다.
- 재현 가능성: seed, trial별 설정/점수/시간/실패 원인, 플러그인 식별자/버전, 분석 설정을 기록한다.
- 무음, NaN/Inf, 너무 짧은 입력, 비정상 플러그인 출력, timeout/크래시를 안전하게 처리한다.
- VST 제어 후보마다 baseline 상태를 복원하고 처리 순서가 점수에 영향을 주는지 확인한다.
- 실제 음악 유사도와 정확한 파라미터 복원을 구분하고, 검증되지 않은 백분율 정확도를 사용자에게 제시하지 않는다.
- 테스트 fixture는 합성 측정 신호 또는 사용자 제공 음원만 사용한다. 테스트에서 네트워크나 상용 VST를 요구하지 않는다.
- 상용 VST 통합 테스트는 opt-in이며 일반 단위 테스트와 결과를 구분한다.
- 특정 단계의 완료 조건을 충족하지 못했으면 성공했다고 표시하지 않는다.
- Git은 사용자 작업을 보존한다. destructive 명령, 임의 원격 저장소 연결/푸시, 커밋을 하지 않는다.

## 검증 명령
Windows (가상환경):
- .\.venv\Scripts\python.exe -m tonematch doctor --json
- .\.venv\Scripts\python.exe -m unittest discover -s tests -v
- pytest가 설치되어 있다면 .\.venv\Scripts\python.exe -m pytest -q

Linux/macOS (가상환경):
- .venv/bin/python -m tonematch doctor --json
- .venv/bin/python -m unittest discover -s tests -v
- pytest가 설치되어 있다면 .venv/bin/python -m pytest -q
