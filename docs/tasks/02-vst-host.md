# Phase 2 — VST Host

## 목표
실제 설치된 단일 VST3 오디오 이펙트의 노출된 파라미터를 조회, 변경하고 오프라인 렌더링한다.

## 작업
1. Phase 1 완료 확인. Python 3.11 64-bit Windows에서 Pedalboard 설치 및 import/문서 확인.
2. 사용자가 승인한 VST3 경로를 입력받아 path 검증. VST3 디렉터리 bundle도 허용.
3. 실제 load와 get/set 가능한 파라미터/지원 범위를 검사한다.
4. typed metadata 및 raw value/표시 value의 구분·validation을 구현한다.
5. host/worker 분리: codec-independent 모델, subprocess timeout/종료, 구조화된 오류.
6. 반복 렌더 시 baseline 복원과 state reset을 검증한다.
7. `inspect-vst --vst PATH`와 `render --vst PATH --input PATH --preset PATH --output PATH` CLI를 추가.
8. 설정 JSON, sample rate/channel/latency/tail 처리 정책을 문서화한다.
9. dry-runs 및 mock 단위 테스트와 실제 사용자 VST opt-in integration 테스트를 구분한다.

## 완료 조건
- 실제 VST3 하나 로딩 및 메타데이터 조회 성공.
- 실제 연속형 파라미터 하나 변경으로 렌더에 차이가 생김.
- 반복적인 같은 설정 렌더가 허용 오차 또는 측정 편차 내 재현됨.
- 입력/설치/인증 파일을 변경하지 않는다.
- path errors, unsupported plugin, empty output, crash/timeout의 실패가 명시적으로 보고됨.
- 상용 VST가 없다면 mock 테스트를 먼저 완성하고 실제 VST gate는 BLOCKED로 표시한다.
- docs/STATUS.md 갱신 후 Phase 3으로 넘어간다.
