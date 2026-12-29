# Architecture

## 데이터 플로우

```mermaid
flowchart TD
  R[User reference WAV] --> A[Analysis feature extraction]
  D[User clean DI WAV] --> V[VST worker render]
  P[User-approved parameter search space] --> O[Optuna optimizer]
  O --> V
  V --> B[Candidate feature extraction]
  A --> L[Loss calculator]
  B --> L
  L --> O
  O --> S[Best candidate artifacts]
```

## 단계별 패키지
```
src/tonematch/
  __init__.py
  __main__.py
  cli.py              # doctor / make-fixtures / analyze / compare / inspect-vst / render
  doctor.py           # 현재 환경 진단
  fixtures.py         # 현재 합성 DSP 측정 fixture
  audio/              # Phase 1: AudioBuffer, loading, preprocessing, writing
  analysis/           # Phase 1: frame masking and feature summaries
  similarity/         # Phase 1: LossConfig, component breakdown
  vst/                # Phase 2: typed parameter metadata, host, worker
  optimizer/          # Phase 3: search space, trials, objective
  pipeline/           # Phase 3: run lifecycle, artifact persistence
```
점진적으로 추가한다. 존재하지 않는 패키지를 이미 구현했다고 가정하지 않는다.

## 오디오 계약
- 내부: contiguous float32 배열 (channels, frames), 양수 integer sample_rate.
- 1/2채널 우선. 지원하지 않는 채널 수는 명시적으로 거부.
- loader 검증: 비어 있음, 길이 부족, NaN/Inf, 전 채널 무음.
- sample rate 변환은 명시적이고 anti-aliasing을 적용한다.
- VST 입력 신호는 원래의 연주 다이내믹과 입력 gain을 보존한다.
- 분석 복사본의 음량 보정은 feature별로 정의한다. 출력 레벨/클리핑은 별도 보고한다.
- 스테레오 분석 시 채널간 상쇄로 실제 유효 신호가 사라지지 않도록 검증한다.
- WAV 읽기는 원래 샘플레이트와 채널을 보존한다. WAV 쓰기는 32-bit float이고, 경로가 이미 존재하면 실패한다.
- 분석은 44,100 Hz로 변환된 2,048 샘플(약 46 ms) 이상을 요구한다. 샘플레이트 변환은 Kaiser FIR polyphase 방식이며 기약 변환비의 분자나 분모가 100,000을 넘으면 거부한다.

## 분석 계약
FeatureSet은 고정된 설정 및 집계 방식으로 비교한다.
기본 설정은 44,100 Hz, FFT 2,048, hop 512, Slaney mel 40개, MFCC 13개(C1–C13), rolloff 85%, 상대 전력 바닥값 1e-12이다.
프레임 분석은 피크를 정규화한 복사본을 사용한다. 마지막 hop 뒤의 나머지 샘플은 0으로 패딩해 포함한다.
최대 프레임 RMS보다 60 dB 넘게 낮은 프레임을 제외한다. RMS는 채널과 샘플의 평균 제곱으로 계산한다.
반 샘플 이동 Hann 창을 적용한 뒤 채널별 전력 스펙트럼을 평균한다. 프레임별 총 전력으로 나누어 centroid, rolloff, flatness를 계산한다.
멜 밴드 전력도 프레임별로 정규화하고 dB로 바꾼 뒤 정규직교 DCT-II로 MFCC를 계산한다.
특징은 유효 프레임의 평균과 모표준편차로 저장한다. RMS는 최대 프레임 대비 dB, crest는 프레임 내 채널 전체의 peak/RMS를 dB로 기록한다.
원본 샘플의 RMS와 peak는 dBFS로 기록하며 JSON에는 설정, 프레임 수, 원본 메타데이터도 포함한다.
동일 DI 통제 실험에서는 시간 정렬 기반 spectral loss를 보조 metric으로 비교할 수 있다.
다른 연주에서는 pitch/연주 스타일이 feature에 영향을 주므로 자동 유사도를 과신하지 않는다.

## Loss 계약
- 유한하고 비음수인 scalar, 낮을수록 좋다.
- 같은 신호는 오차 내 0, component별 점수와 사용 가중치 기록.
- `tone_loss`는 MFCC 0.35 / log-mel 0.30 / brightness 0.20 / dynamics 0.15의 가중 평균이다.
- 각 특징의 평균·표준편차 차이를 척도로 나눈 뒤 RMS 거리를 계산한다. brightness는 centroid·rolloff·flatness 거리의 평균이고 dynamics는 상대 RMS·crest 거리의 평균이다.
- 척도는 MFCC 10 계수 단위, log-mel·flatness·상대 RMS 10 dB, crest 6 dB, centroid·rolloff는 분석 샘플레이트의 절반이다. 가중치와 척도는 초기 가설이며 JSON에 기록한다.
- `level_delta_db`는 후보 RMS dBFS에서 레퍼런스 값을 뺀 값이다. `loss`는 `tone_loss`와 풀스케일 근접 비율 증가분의 합이다.
- 풀스케일 근접 비율은 절댓값이 32767/32768 이상인 원본 샘플의 비율이다. 소프트 클리핑 여부와 과거 증폭 이력을 판별하려면 별도 확인이 필요하다. 무음과 비정상 입력은 오류 처리한다.
- loss를 근거 없이 0~100% "정확도"로 변환하지 않는다.

## VST host 계약
- `inspect-vst`는 명시적으로 지정한 로컬 VST3 파일 또는 번들의 이름, Pedalboard 식별자, 플러그인 버전과 노출된 파라미터를 반환한다. 표시 타입과 범위는 Pedalboard의 추정치다. raw 설정은 [0, 1] 숫자로 받으며 적용 후 다시 읽어 값의 변경이나 양자화를 검출한다.
- `render`는 실행마다 새 워커에서 플러그인을 로드한다. 로드 직후의 바이너리 상태를 메모리에 보관하고 DSP 초기화, 초기 상태 복원, raw 설정 적용 순서로 렌더를 시작한다. 결과 JSON에는 초기 상태의 SHA-256과 적용한 raw·표시 값, 플러그인과 Pedalboard 버전, 경과 시간을 기록한다.
- 입력 샘플레이트와 레벨을 유지한다. 채널 배열은 원본을 사용하며 `--dual-mono`를 지정한 mono 입력은 양 채널에 동일한 샘플을 전달한다. Pedalboard가 채널 방향을 결정할 수 있도록 입력 프레임 수가 처리 채널 수보다 커야 한다. 처리 버퍼는 8,192 프레임이며 결과는 동일 길이의 float32 WAV다.
- `--initial-preset`은 사용자 지정 `.vstpreset`을 읽어서 플러그인 초기 상태로 사용한다. `match`는 프리셋과 입력 WAV를 임시 복사해 전체 실행 동안 고정하며 `run.json`에 해시를 기록한다.
- 레이턴시 보정은 Pedalboard에 맡기며 플러그인이 보고한 샘플 수는 정보용으로 기록한다. 출력 길이가 입력과 다르면 오류로 처리하고, 딜레이나 리버브 tail을 위한 추가 무음은 붙이지 않는다. 출력 피크 및 풀스케일 이상 비율을 기록한다.
- 워커 시간 제한은 기본 60초이며 `--timeout`으로 변경할 수 있다. 비정상 종료와 타임아웃은 별도 오류 코드로 반환한다. 임시 WAV가 생성되고 워커가 정상 종료한 뒤에만 최종 파일을 새로 만든다. 워커는 호출 프로세스와 격리되며 OS 파일 권한은 현재 사용자와 같다.
- 실제 플러그인의 호환성, 지연 보고값의 정확성, 반복 렌더 편차는 승인된 로컬 플러그인으로 검증한다.

## 최적화
- `match`는 노출된 키 중 3~5개를 선택하고 Optuna의 seed 지정 TPE sampler로 순차 탐색한다. [Optuna Ask-and-Tell](https://optuna.readthedocs.io/en/v4.9.0/tutorial/20_recipes/009_ask_and_tell.html)
- manifest의 `float`는 `low`/`high`가 0~1인 연속 raw 범위, `int`는 `low`부터 `high`까지의 정수 각각에 대응하는 `raw_values`, `choice`는 raw 숫자의 `choices`다. 선택적 `baseline_raw_parameters`는 첫 평가값이며, 탐색 중 선택되지 않은 항목의 고정값으로도 사용한다.
- reference 특징은 한 번 계산한다. 총 trial 예산에는 baseline이 포함된다. baseline은 탐색 범위를 벗어날 수 있고 최종 결과의 후보로 유지된다. TPE는 이후 탐색에서 얻은 손실을 학습한다.
- 각 trial은 새 워커에서 초기 상태를 복원한다. 플러그인 식별자·버전이나 초기 상태 해시가 달라진 렌더, 풀스케일에 닿은 출력, 비정상 출력은 유효 후보에서 제외한다.
- CSV와 `run.json`은 trial마다 갱신한다. 취소 시 평가한 baseline과 유효 후보를 보존한다. 모든 탐색 후보가 실패하면 baseline과 오류를 남긴다. 최종 `run.json`은 완료, 일부 실패, 실패 또는 취소 상태를 기록한다.

## 산출물 계약
| 파일 | 정보 |
|---|---|
| run.json | 실행 상태, 사용 버전/플러그인 식별, 입력 해시, seed, 설정, 실패 이유 |
| analysis.json | 분석 설정, 레퍼런스 요약, baseline/best loss 및 component |
| trials.csv | index, status, params JSON, loss, duration, error |
| baseline.wav | 초기 설정으로 DI 렌더 |
| best_tone.wav | 최저 loss의 유효 렌더 |
| best_preset.json | 버전, 플러그인 ID와 raw/표시 단위, 승인된 설정, 필요한 baseline 상태 |

`best_preset.json` schema 2는 raw 제안값과 플러그인 적용 후 읽은 값, 플러그인·호스트 버전 및 초기 상태의 SHA-256을 보관한다. `render`는 기록된 채널 옵션을 사용하며, 렌더한 플러그인과 초기 상태가 달라졌으면 최종 WAV를 저장하기 전에 실패를 반환한다. `--dry-run`에서는 파일과 초기 프리셋 SHA-256까지 확인한다. 기존 schema 1 raw JSON도 렌더에 계속 사용할 수 있다.

`prepare-listening`은 실행 기록에 있는 레퍼런스 SHA-256을 확인하고, 레퍼런스·baseline·best를 공통 RMS로 낮춘다. 모든 출력의 샘플 피크가 −1 dBFS 이하가 되도록 공통 RMS를 결정하며 샘플레이트, 채널, 길이는 유지한다. seed로 A/B를 배정하고 매핑과 gain은 `listening.json`에 기록한다.
