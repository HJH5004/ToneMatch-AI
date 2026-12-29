# Validation protocol

## A. 분석 엔진 단위 실험 (VST 불필요)
`tonematch make-fixtures --output samples/generated`로 테스트 측정용 WAV를 생성한다.
- raw.wav: seeded noise + chirp + envelope를 결합한 비음악적 테스트 신호.
- target.wav: 알려진 1차 필터와 soft clipping을 적용한 신호.
- quiet.wav: raw 신호의 gain만 감소.
- silence.wav: 전 구간 0.
- manifest.json: 생성 설정과 파일 설명.

동일 신호 loss ≈ 0, raw vs target 양수, invalid/silence 정책, gain-only 대비 tone change, finite feature, 길이 차이 검증.
짧은 입력/스테레오/샘플레이트/NaN도 별도 테스트한다.

테스트는 `.[analysis,dev]`를 설치한 가상환경에서 `python -m unittest discover -s tests -v` 또는 `python -m pytest -q`로 실행한다.
gain-only 실험은 float32에 0.25를 곱한 경우 음색 손실 0과 분석식 `20 × log10(0.25)`의 레벨 차이를 확인한다.
독립 양자화된 PCM16 fixture는 10 dB 로그 멜 척도에서 0.1 dB RMS 미만의 차이와 gain 오차 0.01 dB 이내를 요구한다.
필터와 포화는 raw 신호에 각각 적용한다. 1 kHz 저역통과는 로그 멜 요약 거리 1 dB RMS, soft saturation은 상대 RMS와 crest를 집계한 동역학 거리 0.1을 초과해야 한다.

## B. VST 호환성 검사 (Windows 실제 VST)
1. 사용자가 승인한 실제 VST3 경로로 inspect 한다.
2. 오디오 이펙트가 실제 parameter metadata를 노출하는지 확인한다.
3. 파라미터 한 개를 변경한 두 렌더를 비교한다.
4. 동일 설정 반복 렌더, reset/restore, 출력 유한성, 길이, clipping 및 jitter를 확인한다.
5. timeout/강제 종료 시 다른 프로세스가 계속 동작하는지 확인한다.

실제 VST 테스트는 mock 결과로 대체하지 않는다.

일반 테스트의 mock 효과는 A→B→A 순서에서 앞뒤 A 결과가 같고, 설정을 비우면 로드 시점의 값이 복원되는지 확인한다. 실제 워커를 실행해 dry-run, WAV 생성, 타임아웃, 비정상 종료, 응답 누락도 검사한다.

실제 VST3 검증은 승인된 경로, 조절할 연속형 파라미터 키, 서로 다른 유효 raw 값 두 개를 지정해 실행한다. 여러 효과가 포함된 번들은 `TONEMATCH_TEST_VST_NAME`도 지정한다.

```powershell
$env:TONEMATCH_TEST_VST3 = 'C:\Program Files\Common Files\VST3\MyAmp.vst3'
$env:TONEMATCH_TEST_VST_PARAMETER = 'gain'
$env:TONEMATCH_TEST_VST_RAW_A = '0.25'
$env:TONEMATCH_TEST_VST_RAW_B = '0.75'
.\.venv\Scripts\python.exe -m pytest -q -m vst_integration
```

테스트는 기본적으로 합성 mono WAV를 새 워커에서 A→B→A로 렌더한다. Helix Native처럼 stereo가 필요한 플러그인은 `TONEMATCH_TEST_VST_CHANNELS=2`로 `--dual-mono` 동작을 검증한다. 특정 프리셋의 자동화 노브를 검사하려면 `TONEMATCH_TEST_VST_INITIAL_PRESET`에 `.vstpreset` 경로를 지정한다. 동일 설정의 최대 절대 샘플 차이는 1e-6(풀스케일 대비 −120 dB) 이내, 다른 설정의 차이는 1e-6 초과여야 한다.

`probe-vst`는 baseline에서 한 번에 한 파라미터의 raw 범위 양 끝만 바꿔 렌더한다. 음색 손실이 1e-5를 넘으면 `tone_change`, 최대 절대 샘플 차이만 1e-6을 넘으면 `signal_change`로 기록한다. 두 끝점이 모두 유효하고 최대 절대 샘플 차이가 기준을 넘지 않으면 `no_change`다. 일부 렌더에 실패해 무반응 여부를 확정할 수 없으면 `inconclusive`와 오류를 남긴다. 이 판정은 지정한 신호와 baseline에 적용되며 파라미터 조합의 상호작용은 별도 실험으로 확인한다.

## C. 동일 DI 통제 최적화 실험
- 사용자 직접 녹음한 10~20초 clean DI WAV (clip 없이).
- 단일 VST, 고정된 앰프/캐비닛 모델, 승인된 파라미터 3~5개.
- 알려진 목표 설정으로 reference를 렌더한다. 목표 설정은 optimizer 입력에서 제외한다.
- 다른 baseline 설정부터 시작하여 100 trials, seed 42로 탐색.
- 같은 seed로 재실행; 가능하면 3개 seed 비교.
- 기준: baseline loss가 유효한 경우 best loss가 baseline보다 작고, 실용적으로 의미 있는 청감 개선이 있는지 평가.
- 초기 목표 예시로 20% 상대 loss 감소를 실험 가설로 설정할 수 있으나 보편적 성공 기준은 아니다.
- best wav와 reference를 음량을 맞춘 A/B 청취로 비교한다.
- 파라미터 일치가 아니라 음색 유사성 개선을 판단한다. 같은 음색이 여러 파라미터로 표현될 수 있다.

### 사용자 청취 평가

`python -m tonematch prepare-listening --reference <동일 reference WAV> --run <match 결과> --output <새 청취 폴더>`로 청취용 복사본을 만든다. 레퍼런스와 A/B의 RMS를 맞추고 모든 피크를 −1 dBFS 이하로 제한한다. 원본의 채널, 재생 길이 및 샘플레이트를 유지한다.

레퍼런스를 듣고 A와 B를 비교한다. `record-listening --listening <청취 폴더> --choice <A|B|indistinguishable> --output <새 판정 JSON>`에 레퍼런스에 더 가까운 쪽이나 “구분하지 못함”을 입력한다. 저역, 밝기, 다이내믹 등 판단에 사용한 차이는 `--notes`에 적는다. 판정 JSON에는 청취 자료의 SHA-256과 선택한 파일이 baseline과 best 중 무엇인지 저장한다. 렌더 손실과 청취 판정은 별개로 기록한다.

### 합성 신호 재현 기록

Phase 3 확인에는 `make-fixtures`의 2초 `raw.wav`를 5회 이어 붙인 44.1 kHz 입력을 사용했다. 같은 입력을 지정한 목표 프리셋으로 렌더해 reference를 만든 뒤 탐색에는 reference, DI, 목표값을 뺀 검색 설정만 넘겼다.

| 플러그인 | 파라미터 순서 | baseline raw | reference raw | raw 탐색 범위 |
|---|---|---|---|---|
| TH3 | master_low, master_high, master_sensitivity | 0.15, 0.15, 0.15 | 0.43, 0.49, 0.33 | [0.10, 0.65], [0.10, 0.65], [0.10, 0.48] |
| Helix Native | master_input_level_db, master_output_level_db, master_bypass | 0.79, 0.79, 0 | 0.85, 0.80, 0 | [0.76, 0.87], [0.74, 0.84], {0, 1} |

Helix 실험은 당시 로드한 초기 상태의 `.vstpreset`과 `--dual-mono`를 reference 생성과 탐색 모두에 사용했다. 이 세 가지 마스터 컨트롤 실험과 자동화가 할당된 앰프 노브 실험은 적용 프리셋과 파라미터가 다르다.

## D. 일반화 (MVP 이후 검증)
같은 기타 다른 연주 → 다른 기타/픽업 → 사용자 제공 분리 기타 reference.
연주 자체 및 믹스/마스터링 차이가 loss에 미치는 영향과 한계를 기록한다.
