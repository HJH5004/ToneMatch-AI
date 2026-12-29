# ToneMatch AI

**레퍼런스 기타 톤을 내가 보유한 VST3로 자동 매칭하는 로컬 오디오 엔진.**

최종 제품은 Ableton Live에서 곡/구간을 선택하고 보유한 VST 체인을 자동 구성하는 도구다.
현재 CLI에서 로컬 WAV의 음색 특징을 비교하고, 선택한 VST3로 렌더하거나 레퍼런스에 가까운 파라미터 조합을 탐색할 수 있다. Windows에서 Helix Native와 TH3의 실제 렌더를 검증했다. [STATUS.md](docs/STATUS.md)

## Codex 시작하기

1. 이 폴더를 Windows의 `F:\0_DevProject\ToneMatch-AI`에 배치한다.
2. 해당 폴더를 Codex의 작업 디렉터리로 연다.
3. 다음처럼 입력한다.

> 개발 시작해. AGENTS.md와 docs/STATUS.md를 기준으로 현재 단계의 구현과 테스트를 진행해.

현재 진행 단계와 다음 작업은 [STATUS.md](docs/STATUS.md)에서 확인한다.

## Windows 개발 환경

Python 3.11 64-bit 권장. PowerShell에서:

```powershell
cd F:\0_DevProject\ToneMatch-AI
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[analysis,vst,optimizer,dev]"
.\.venv\Scripts\python.exe -m tonematch doctor
.\.venv\Scripts\python.exe -m pytest -q
```

또는 `powershell -ExecutionPolicy Bypass -File scripts\bootstrap.ps1 -Full`을 사용한다.
기본 패키지/CLI만 설치하려면 `-Full`을 생략한다. 설치에 인터넷 연결이 필요할 수 있다.
WAV 분석과 테스트에는 `.[analysis,dev]`만 설치해도 된다. 검증한 Python 및 라이브러리 버전은 [STATUS.md](docs/STATUS.md)에 기록한다.

## 지금 실행 가능한 명령

```powershell
.\.venv\Scripts\python.exe -m tonematch --help
.\.venv\Scripts\python.exe -m tonematch doctor --json
.\.venv\Scripts\python.exe -m tonematch make-fixtures --output samples\generated
.\.venv\Scripts\python.exe -m tonematch analyze --audio samples\generated\raw.wav --output outputs\raw-analysis.json
.\.venv\Scripts\python.exe -m tonematch compare --reference samples\generated\raw.wav --candidate samples\generated\target.wav --output outputs\comparison.json
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`make-fixtures`는 비음악적 합성 측정 신호 및 가공한 목표 WAV를 생성한다. VST 테스트 결과가 아니다.
원본 DI나 음원을 덮어쓰지 않으며 기존 출력 디렉터리에 fixture 파일이 있으면 실패한다.

`analyze`와 `compare`는 mono/stereo WAV를 읽고 지정한 경로에 JSON을 생성한다. 출력 파일이 이미 있으면 오류를 반환한다.
`compare`의 `tone_loss`는 낮을수록 가깝다. `level_delta_db`는 후보의 RMS dBFS에서 레퍼런스 값을 뺀 차이다.
`loss`에는 후보의 풀스케일 근접 샘플 비율이 더 높을 때 그 차이가 추가된다. 계산 방식은 [ARCHITECTURE.md](docs/ARCHITECTURE.md)에 설명되어 있다.

## VST3 조회와 렌더

Windows에서 `.[vst]`를 설치하고 승인된 실제 VST3 경로와 로컬 DI WAV를 지정한다.

```powershell
.\.venv\Scripts\python.exe -m tonematch inspect-vst --vst "C:\Program Files\Common Files\VST3\MyAmp.vst3"
.\.venv\Scripts\python.exe -m tonematch render --vst "C:\Program Files\Common Files\VST3\MyAmp.vst3" --input samples\guitar_di.wav --preset presets\settings.json --output outputs\render.wav
```

`settings.json`에는 조회 결과의 `key`와 0~1 범위의 raw 값을 사용한다. 다음 예시에서 `gain`을 실제 플러그인의 키로 바꾼다.

```json
{"schema_version": 1, "raw_parameters": {"gain": 0.5}}
```

`raw_parameters`가 빈 객체이면 플러그인 초기 상태로 렌더한다. `render --dry-run`은 경로, 입력 WAV, JSON 형식과 값의 범위를 검사한다. 플러그인 고유의 파라미터 유효성은 실제 렌더에서 검사한다. 여러 효과가 든 번들은 두 명령에 `--plugin-name`을 지정한다.

## Helix Native 톤 매칭

1. Helix Native에서 Drive, Bass, Treble처럼 바꿀 파라미터 3~5개를 고르고 각각 Automation Knob에 할당한다. 같은 앰프와 캐비닛으로 시작하도록 VST3 호스트에서 `.vstpreset`을 저장한다. [Line 6 Helix Native FAQ](https://kb.line6.com/helix-native-faq)
2. `inspect-vst --initial-preset`으로 `knob_1` 등의 키를 확인한다. [검색 설정 예시](configs/search.example.json)의 키와 raw 범위를 실제 할당에 맞춘다. `probe-vst`로 각 raw 범위의 양 끝을 개별 렌더해 어떤 노브가 실제로 파형이나 음색을 바꾸는지 확인한다.
3. 아래 명령으로 사용자 제공 레퍼런스 WAV와 클린 DI WAV를 비교한다. `--dual-mono`는 mono DI를 같은 레벨로 두 채널에 복제하며 stereo DI는 그대로 사용한다.

```powershell
$helix = 'C:\Program Files\Common Files\VST3\Line 6\Helix Native (x64).vst3'
.\.venv\Scripts\python.exe -m tonematch probe-vst --input samples\guitar_di.wav --vst $helix --initial-preset presets\helix.vstpreset --dual-mono --search configs\search.example.json --output outputs\helix-probe.json
.\.venv\Scripts\python.exe -m tonematch match --reference samples\reference.wav --input samples\guitar_di.wav --vst $helix --initial-preset presets\helix.vstpreset --dual-mono --search configs\search.example.json --trials 100 --seed 42 --output outputs\run-001
```

결과는 새 디렉터리에 `baseline.wav`, `best_tone.wav`, `best_preset.json`, `trials.csv`, `analysis.json`, `run.json`으로 저장된다. 새 `best_preset.json`은 적용된 raw·표시값과 플러그인 식별자, 버전, 초기 상태 해시, 채널 옵션을 포함한다. `render`가 이 정보를 읽어 원래 초기 프리셋과 채널 옵션을 적용하고, 초기 프리셋을 옮겼다면 `--initial-preset`에 새 경로를 지정해 내용 해시를 확인한다. 기존 schema 1 프리셋은 초기 프리셋과 채널 옵션을 명시해 재적용한다. `--trials`에는 최초 baseline 렌더 1회가 포함된다.

Helix Native가 노출하는 노브는 프리셋에서 할당한 항목에 따라 소리에 영향을 준다. `probe-vst`의 `no_change`는 현재 입력, 초기 상태, 검사 범위의 양 끝에서 파형이 같았다는 뜻이다. `.hlx` 프리셋은 먼저 Helix Native에서 연 뒤, VST3 호스트에서 해당 인스턴스의 상태를 `.vstpreset`으로 저장한다.

## 레벨을 맞춘 A/B 청취

```powershell
.\.venv\Scripts\python.exe -m tonematch prepare-listening --reference samples\reference.wav --run outputs\run-001 --output outputs\listen-001
```

`reference.wav`, `A.wav`, `B.wav`를 같은 재생 레벨로 듣고, 아래 명령의 선택값을 실제 판단에 맞게 A, B, `indistinguishable` 중 하나로 지정한다. 판정 파일에는 선택과 메모, 실제로 선택한 렌더, 청취 파일의 해시가 저장된다.

```powershell
.\.venv\Scripts\python.exe -m tonematch record-listening --listening outputs\listen-001 --choice A --output outputs\listen-001\judgment.json
```

## 문서
- [프로젝트 개발 규칙](AGENTS.md)
- [현재 진행 상태 / 다음 작업](docs/STATUS.md)
- [제품 요구사항](docs/PRD.md)
- [아키텍처](docs/ARCHITECTURE.md)
- [단계별 로드맵](docs/ROADMAP.md)
- [실험 및 검증 방법](docs/VALIDATION.md)
- [Phase 1 작업 지시서](docs/tasks/01-audio-analysis.md)
- [Phase 2 작업 지시서](docs/tasks/02-vst-host.md)
- [Phase 3 작업 지시서](docs/tasks/03-tone-optimization.md)

## 운영 원칙
로컬 파일만 처리한다. 상용 VST는 사용자 설치본만 사용하고 인증을 우회하지 않는다.
외부 음원 다운로드, 보호된 음악의 재현, 사용자 원본/프리셋 변경은 하지 않는다.
라이브러리 버전은 실환경 통합 검증 후 고정한다.
