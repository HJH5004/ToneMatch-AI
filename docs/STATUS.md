# Status

## 현재 단계
Phase 0 — 프로젝트 skeleton 및 실행 가능한 진단/fixture CLI 준비 완료.
Phase 1 — WAV 분석, 음색 손실, JSON CLI 및 합성 신호 검증 완료.
Phase 2 — Windows에서 TH3와 Helix Native의 실제 파라미터 변경 및 반복 렌더 검증 완료.
Phase 3 — `match`, 탐색 기록, 재렌더 구현 완료. Helix Native와 TH3의 실제 100회 통제 실험 완료.

## Next task
Helix Native 합성 통제 실험의 블라인드 청취 파일을 생성했다. 사용자 청취 판정과 실제 기타 DI를 사용한 Drive·Bass·Treble 평가가 남아 있다. 실제 기타 평가에는 세 노브가 매핑된 Helix 프리셋과 권한 있는 로컬 레퍼런스 및 DI WAV가 필요하다.

## 검증 및 환경
- 목표 환경: Windows 64-bit / Python 3.11.
- 현재 검증 환경: Windows AMD64, OS 빌드 10.0.26300.0.
- Phase 1과 Phase 2 검증 당시에는 Git 메타데이터가 없었다. 이후 로컬 Git 저장소를 초기화했다.

## Decisions
- Python prototype 우선, native C++/JUCE는 필요성 검증 후.
- Pedalboard는 후보 호스트이며 실제 plugin compatibility를 가정하지 않음.
- 오디오 엔진은 기본 패키지와 optional extras로 분리해서 환경 테스트 및 개발 시작이 쉬움.
- MVP는 링크 대신 직접 제공된 WAV, 단일 VST3, 3~5개 파라미터.
- 실험 기록에서 score는 손실값으로만 표시하며 검증되지 않은 정확도 수치 사용 금지.

## 실제 Phase 0 검증 (2026-12-29)
- Linux x86_64, Python 3.12.16, setuptools 84.2.1.
- `PYTHONPATH=src python -m unittest discover -s tests -v`: 5/5 passed.
- 임시 venv에서 `pip install --no-build-isolation --no-deps -e .`: 성공.
- 설치된 `tonematch --version`: 0.1.0.
- `tonematch doctor --json`: 정상 (numpy 2.3.5, scipy 1.17.0 검출; librosa/soundfile/pedalboard/optuna/pytest 미설치).
- `tonematch make-fixtures --output <temporary-dir>`: 4개 측정 WAV와 manifest.json 정상 생성.
- 설치된 임시 venv에서 `python -m unittest discover -s tests -v`: 5/5 passed.
- Windows bootstrap, optional extras, 실제 VST 로드/렌더는 미검증. 해당 환경에서 확인 필요.

## 실제 Phase 1 검증 (2026-12-29)

- 변경 전 기본 환경은 Python 3.13.1로 `$env:PYTHONPATH='src'; py -m tonematch doctor --json`에서 지원 범위 밖(종료 코드 1)으로 확인됐다. `py -m unittest discover -s tests -v`의 기존 5개 테스트는 통과했다.
- Windows AMD64 / Python 3.11.18의 프로젝트 `.venv`에서 `.\.venv\Scripts\python.exe -m pip install -e ".[analysis,dev]"`와 `.\.venv\Scripts\python.exe -m pip check` 성공. NumPy 2.4.6, SciPy 1.17.1, Librosa 0.11.0, Numba 0.68.1, SoundFile 0.14.0, pytest 9.2.0을 사용했다.
- `.\.venv\Scripts\python.exe -m tonematch doctor --json` 정상 종료. 같은 실행 파일로 `-m unittest discover -s tests -v`와 `-m pytest -q`를 실행해 각각 13개가 통과했다. 미설치 extras 상태의 Python 3.13에서도 기존 5개 테스트가 통과했고 분석 테스트 모듈은 건너뛰었다.
- Windows AMD64 / Python 3.12.16의 새 임시 가상환경에서도 `python -m pip install -e ".[analysis,dev]"`, `python -m pip check`, `python -m tonematch doctor --json` 성공. `python -m unittest discover -s tests -v`와 `python -m pytest -q`는 각각 13개가 통과했다. SciPy 1.18.1을 사용했고 나머지 분석 패키지와 pytest 버전은 3.11 환경과 같았다.
- 3.12 초기 시도에서 오래된 Numba와 NumPy 2.6 조합이 Librosa 기능 호출 중 실패했다. 분석 extra에 Numba 0.61.2 하한과 NumPy 2.5 미만 상한을 명시한 뒤 새 환경에서 위 결과를 확인했다.
- 동일 환경에서 `python -m tonematch make-fixtures --output <temp>/fixtures`, `python -m tonematch analyze --audio <raw.wav> --output <analysis.json>`, `python -m tonematch compare --reference <raw.wav> --candidate <wav> --output <comparison.json>`을 실행했다. `raw → raw`의 음색 손실은 0, `raw → target`은 0.75594, `raw → quiet`는 0.00000977이었다. `raw → quiet`의 RMS 레벨 차이는 −12.0412 dB였다.
- 축·dtype·공식 API 확인 및 합성 WAV 검증에 [SoundFile](https://python-soundfile.readthedocs.io/en/latest/), [SciPy resample_poly](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.resample_poly.html), [SciPy rfft](https://docs.scipy.org/doc/scipy/reference/generated/scipy.fft.rfft.html), [NumPy window view](https://numpy.org/doc/stable/reference/generated/numpy.lib.stride_tricks.sliding_window_view.html), [Librosa mel](https://librosa.org/doc/0.11.0/generated/librosa.filters.mel.html), [Librosa MFCC](https://librosa.org/doc/0.11.0/generated/librosa.feature.mfcc.html)을 참고했다.

## Phase 1 설정과 한계

- 기본 설정은 44.1 kHz, FFT 2,048, hop 512, mel 40개, MFCC 13개, 상대 RMS 게이트 −60 dB, 전력 바닥값 1e-12, rolloff 85%이다. 44.1/48 kHz mono/stereo, 길이가 다른 입력, 역위상 stereo, 잘린 WAV, 짧은 입력, 전 구간 디지털 무음과 NaN/Inf를 테스트했다.
- 시간 요약은 입력 길이와 무관하게 비교할 수 있다. 연주·피치·편집 차이도 특징에 반영되며 시간 정렬 및 청감 유사도는 별도 실험이 필요하다. 신호 자체가 매우 작은 경우에는 상대 게이트가 노이즈를 유효 신호로 볼 수 있다.
- 후보의 RMS 레벨 차이는 dB로 따로 보고한다. 풀스케일 근접 비율은 출력 위험 지표로 쓰며 과거 클리핑 이력은 판별할 수 없다. 가중치와 척도의 정의는 [ARCHITECTURE.md](ARCHITECTURE.md), 합성 검증 기준은 [VALIDATION.md](VALIDATION.md)에 기록했다.

## 실제 Phase 2 검증 (2026-12-29)

- Windows AMD64 / Python 3.11.18과 3.12.16에서 `python -m pip install -e ".[analysis,vst,dev]"` 성공. 두 환경 모두 `python -m pip check`와 `python -m tonematch doctor --json` 정상 종료. Pedalboard 0.9.26을 설치했고 실제 클래스의 속성 및 호출 시그니처를 확인했다. 3.11에서 내장 Gain 프로세서의 48 kHz stereo float32 처리와 −6 dB gain을 확인했다. [Pedalboard API](https://spotify.github.io/pedalboard/reference/pedalboard.html)
- 변경 전 Phase 1 테스트 세트는 13개였다. 변경 후 두 가상환경에서 `python -m unittest discover -s tests -v` 23개 통과, `python -m pytest -q` 23개 통과 및 실제 VST opt-in 1개 건너뜀.
- `inspect-vst`의 식별자·버전·파라미터 JSON, 파일·번들 경로 검증, `render`의 raw 프리셋과 `--dry-run`, 32-bit float WAV 저장을 구현했다. mock에서 A→B→A 및 빈 프리셋의 초기 상태 복원을 확인했다.
- 타임아웃, 비정상 종료, 응답 누락, 로드 실패, 잘못된 파라미터, 출력 충돌, 빈·무음·비유한 출력 처리와 실패한 워커의 임시 파일 정리를 검증했다.
- Windows 표준 VST3 폴더에서 Melodyne, Helix Native (x64), TH3-64를 발견했다. TH3 3.4.10과 Helix Native 1.91.0의 `inspect-vst` 메타데이터 조회에 성공했다.
- Python 3.11.18에서 `python -m pytest -q -m vst_integration`을 플러그인별로 실행해 각각 1개 통과했다. TH3는 mono 및 `master_high` raw 0.15/0.55, Helix는 stereo 및 `master_input_level_db` raw 0.78/0.86으로 검증했다. 이 환경에서 Helix Native의 mono 요청은 2채널 입출력이 필요하다는 구조화된 처리 오류를 반환했다.
- TH3 추가 실험에서 동일 설정의 mono 파형은 최대 절대 차이 0이었다. 독립적으로 변경한 `master_low`, `master_high`, `master_sensitivity`의 최대 절대 샘플 차이는 각각 0.208, 0.309, 0.404였다. 검사한 렌더에서 풀스케일 이상 샘플은 없었다. 플러그인별 tail 및 레이턴시 보정의 청감 검증은 남아 있다.

## 실제 Phase 3 검증 (2026-12-29)

- Windows AMD64 / Python 3.11.18과 3.12.16에서 `python -m pip install -e ".[analysis,vst,optimizer,dev]"`, `python -m pip check` 성공. Optuna 4.9.0의 TPE sampler와 ask/tell API 사용. 3.11의 `python -m unittest discover -s tests -v`는 29개 통과했고 두 환경의 `python -m pytest -q`는 각각 29개 통과 및 opt-in 1개 건너뜀.
- TH3 3.4.10에 합성 10초 mono 측정 입력을 사용했다. `match --trials 100 --seed 42 --timeout 30`에서 100/100 성공, baseline loss 0.14153756, best loss 0.00152280, best trial 67. 선택한 키는 `master_low`, `master_high`, `master_sensitivity`다. 새 워커에서 최적 프리셋을 재렌더한 파형의 최대 절대 차이는 0이었다. 같은 seed로 다시 실행한 첫 12회의 raw 제안값과 손실은 모두 일치했다.
- Helix Native 1.91.0에서 초기 상태를 로컬 `.vstpreset`으로 고정하고 `--dual-mono`로 같은 합성 입력을 stereo로 처리했다. `match --trials 100 --seed 42 --timeout 30`은 100/100 성공, baseline loss 0.09580054, best loss 0.00041387, best trial 71이었다. 최적 후보의 RMS 레벨 차이는 레퍼런스 대비 +0.086 dB였다.
- Helix 100회 실험의 처음 18개 후보와 손실은 별도 `match --trials 18 --seed 42 --timeout 30` 실행과 일치했다. `render --initial-preset <helix-initial.vstpreset> --dual-mono --preset <best_preset.json>`으로 100회 실험의 최적 WAV를 다시 렌더한 결과 44.1 kHz, stereo, 441,000 프레임에서 최대 절대 샘플 차이는 0이었다. 같은 초기 프리셋 및 채널 옵션으로 `pytest -q -m vst_integration`을 재실행해 1개 통과했다.
- Helix 실험의 키는 `master_input_level_db`, `master_output_level_db`, `master_bypass`다. 결과 WAV, 프리셋, CSV와 검증 JSON은 로컬 `outputs/phase3-helix-experiment/`에 보관했다.
- Helix 초기 상태에서 `knob_1`과 `snapshot_index`를 각각 변경했을 때 파형은 같았다. 주력 톤의 앰프·EQ 파라미터를 탐색하려면 해당 항목을 자동화 노브에 할당한 .vstpreset이 필요하다. 현재 실험은 합성 신호로 수행했으며 사용자 DI와 청감 검증은 남아 있다.

## Helix 자동화 노브 검사

- 기본 조합은 Helix Native의 US Double Nrm 앰프와 Drive, Bass, Treble이다. 정상 VST3 초기 상태를 복사해 분석했으며 플러그인에서 보이는 `knob_1`, `knob_2`, `knob_3`에 해당 앰프 매핑이 적용됐다고 확인할 수 없었다.
- `probe-vst --initial-preset <helix-initial.vstpreset> --dual-mono --input <raw.wav> --search configs/search.example.json --output <factory-knobs.probe.json> --timeout 30`으로 합성 WAV를 렌더했다. raw 0.15와 0.85 각각에서 세 노브 모두 baseline과의 최대 절대 샘플 차이가 0이었고 `no_change`로 판정됐다.
- 같은 방법으로 이전 100회 실험의 마스터 컨트롤을 다시 검사했다. `master_input_level_db`, `master_output_level_db`, `master_bypass`는 모두 최소 한 끝점에서 음색 손실 기준을 넘었고 `tone_change`로 기록됐다.
- `probe-vst`를 추가해 검색 전에 노브의 음색·파형 변화와 유효하지 않은 렌더를 확인할 수 있다. 검사 결과는 로컬 `outputs/helix-drive-bass-treble/`에 보관한다. 사용자 녹음 WAV와 세 앰프 노브가 실제로 매핑된 초기 프리셋은 이번 실행에 포함되지 않았다.
- Windows / Python 3.11.18의 `python -m unittest discover -s tests -v`와 `python -m pytest -q`는 각각 30개 통과했다. pytest의 실제 VST opt-in 1개는 별도 명령으로 실행하는 항목이다.

## MVP 요구사항 대조

| 요구사항 | 확인한 근거 |
|---|---|
| FR-01 WAV 입력 및 전처리 | 44.1/48 kHz mono/stereo, resampling, 짧은 파일, 무음, NaN/Inf 등 입력 테스트 |
| FR-02 음색 분석 | finite JSON, 동일 신호 손실 0, 필터·포화·레벨 차이 검증 |
| FR-03 VST3 호스팅 | 실제 Helix Native와 TH3 파라미터 조회 및 변경 |
| FR-04 오프라인 렌더 | 신규 schema 2 설정으로 실제 Helix 재렌더 후 최대 절대 샘플 차이 0 확인 |
| FR-05 탐색 설정 | 3~5개 노출 키, float/int/choice와 raw 범위 검증, baseline 평가 테스트 |
| FR-06 최적화 | 실제 두 플러그인의 seed 42 각 100회 CSV를 다시 읽어 유효 점수, baseline 개선, 최저 손실 후보와 실행 요약의 일치 확인. 실패·취소는 모의 테스트로 확인 |
| FR-07 산출물 | 두 100회 실행에 요구된 6개 파일이 존재함을 확인. 신규 best 설정에 플러그인/호스트 버전, raw/표시값, 초기 프리셋 및 상태 해시, 채널 옵션 추가 |
| FR-08 검증 | 합성 측정 신호 및 동일 입력 통제 실험 완료. 사용자 청취 판정과 실제 기타·매핑된 앰프 노브 검증은 미완료 |

- Windows Python 3.11.18에서 `python -m unittest discover -s tests -q` 33개, `python -m pytest -q` 33개 통과. Python 3.12.16에서도 pytest 33개 통과. 기본 pytest 실행에서 opt-in VST 1개를 건너뛰었고 `python -m pip check`를 통과했다.
- `python -m pip wheel --no-deps --no-build-isolation . --wheel-dir outputs/build-audit`로 wheel을 빌드했다. wheel을 별도 설치 디렉터리에 설치한 뒤 그 설치본으로 진단과 청취 내보내기를 실행했다.
- Helix 3회 실행으로 schema 2 프리셋을 만든 뒤 `render --preset best_preset.json`에 기존 입력과 VST를 지정했다. 초기 프리셋과 채널 옵션은 설정에 기록된 값을 사용했고 원래 최적 WAV와 정확히 일치했다.
- 실제 Helix 100회 실행의 `prepare-listening` 결과는 로컬 `outputs/phase3-helix-experiment/listening-seed42/`에 저장했다. 세 파일의 RMS는 −25.32108 dBFS, RMS 간 최대 차이는 8e-10 dB 미만, 최대 피크는 −15.57 dBFS였다.
- `record-listening`으로 청취자의 A/B/구분 불가 판정과 메모를 매니페스트 및 세 WAV의 SHA-256에 연결해 별도 JSON으로 저장한다. 판정 CLI, 파일 누락, 기존 판정 보존 테스트를 추가했다. Python 3.11의 unittest와 Python 3.11/3.12의 pytest에서 각각 34개 통과했고 기본 pytest의 실제 VST opt-in은 1개 건너뛰었다. `python -m pip wheel --no-deps --no-build-isolation . --wheel-dir outputs/build-listening-judgment` 성공. 실제 청취 판정은 아직 없다.
