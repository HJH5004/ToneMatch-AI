# Phase 1 — Audio Analysis Engine

## 목표
상용 VST 없이 실행 가능한 오디오 처리/특징 비교 엔진을 완성한다.

## 구현
- audio/model.py, audio/io.py, audio/preprocess.py: AudioBuffer, WAV read/write, native sample rate, resampling, channel handling, input validation.
- analysis/features.py: configuration, frame masking, MFCC, mel, centroid, rolloff, flatness, RMS, crest factor, finite feature summaries.
- similarity/loss.py: nonnegative scalar + component breakdown, stable scales, weights, gain-only 차이 분리, invalid output 정책.
- cli.py에 `analyze --audio PATH --output PATH`, `compare --reference PATH --candidate PATH --output PATH` 추가.
- 초기 분석 sample rate/FFT/hop 및 silence threshold는 합리적인 default를 정하되 문서와 JSON에 포함한다.
- 서로 다른 길이의 음원을 비교한다. shape mismatch를 잘못 broadcasting하지 않는다.
- 테스트 fixture는 기존 make-fixtures 및 테스트에서 만든 신호를 활용한다.

## 완료 조건
- 같은 WAV의 loss는 수치 오차 내 0.
- EQ/필터와 saturation 변경을 유의미한 차이로 검출.
- gain-only 차이와 tone change를 분리 (separate level metric, tone metric의 level invariance 검사).
- 44.1/48 kHz, mono/stereo, 짧은 파일과 서로 다른 길이를 처리 또는 명확하게 거부.
- 무음, 비정상 NaN/Inf, 손상된 파일은 안전하게 오류 처리.
- JSON 결과는 finite 숫자만 포함.
- 단위 테스트에서 외부 VST 및 다운로드한 음악을 요구하지 않는다.
- 실제 테스트 명령과 결과, 사용한 분석 설정·한계를 docs/STATUS.md에 기록한다.

## 기술 확인
Librosa, SoundFile, SciPy 및 NumPy의 설치 버전/공식 API를 확인하고 데이터 축과 dtype을 테스트한다.
임의 tolerance로 테스트를 통과시키지 말고 근거를 기록한다.
Phase 2 VST와 Optuna, UI 구현은 아직 하지 않는다.
