# Phase 3 — Tone Optimization

## 목표
동일 DI 통제 실험에서 baseline보다 낮은 loss의 VST 설정 후보를 탐색하고 결과를 재사용할 수 있도록 저장한다.

## 작업
- Phase 1 loss와 Phase 2 host 구현·검증 확인.
- inspect-vst 출력 기반 search space config 검증: 3~5 active parameters, float/int/choice; invalid range and unknown parameter reject.
- CLI: `match --reference PATH --input PATH --vst PATH --search PATH --trials 100 --seed 42 --output DIR`.
- baseline render 및 reference feature caching. 각 trial baseline restore, deterministic seed, render, score, record.
- Optuna의 실제 sampler API 확인. 첫 후보 baseline 설정 포함, trial count 의미 명시.
- crash/timeout/NaN/silence/clipping 처리, 전체 실패/취소 시 partial artifacts 보존.
- 최소 loss trial을 반영한 best_tone.wav 및 실제 parameter 설정 JSON을 저장한다.
- JSON/CSV 스키마 및 config 예시 갱신. 재적용 렌더를 확인한다.

## 테스트
- mock renderer로 optimizer/파일 산출물/취소/실패 처리 검증.
- 실제 VST 기반 동일 DI에서 알려진 목표 설정 렌더링, 별도 초기 설정에서 탐색 (정답 파라미터 미공개).
- baseline와 best loss 및 component 비교, best_preset 재렌더 확인.
- 가능하면 동일 seed 재실행 및 multiple seed 결과 비교.
- loss 감소와 청감 개선을 구분한다. 정확한 설정 복원이 필수는 아니다.

## 완료 조건
- 100 trial 실험의 재현 기록, 유효 baseline 및 최소 loss 결과.
- 실패/취소 상태를 포함하여 run.json이 실제 상태를 반영.
- baseline.wav / best_tone.wav / best_preset.json / trials.csv / analysis.json / run.json 출력.
- docs/STATUS.md와 README의 사용법을 실제 CLI 기준으로 갱신.
- Windows 실제 VST 검증이 불가능하면 명확히 BLOCKED로 남긴다.
