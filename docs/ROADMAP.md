# Roadmap / Definition of Done

| Phase | Scope | Exit Gate |
|---|---|---|
| 0 | Bootstrap | 패키지 골격, 개발 규칙, 진단 CLI, test fixture, 테스트 실행 |
| 1 | Audio Analysis | WAV 처리, 특징 추출, loss, JSON, 측정 fixture 기반 테스트 |
| 2 | VST Host | 실제 사용자 VST 최소 1종 로드·파라미터 변경·반복 렌더 검증 |
| 3 | Optimization | baseline 대비 loss 개선을 통제 실험으로 확인, 결과와 기록 저장 |
| 4 | Catalog & Chains | VST 스캔, 승인, metadata 분류, 복수 VST 체인 제약 검증 |
| 5 | Separation | 사용자가 제공한 권한 있는 음원에서 기타 분리 및 품질 평가 |
| 6 | Ableton Integration | Live 버전/연동 API 검증, Max for Live 또는 외부 호스트 연동 |

Phase 0~3이 기술 검증 MVP다. 이후는 MVP 검증 결과를 바탕으로 별도 설계한다.

## 개발 순서
1. Phase 1을 진행한다. 라이브러리 설치가 불가능하면 환경 문제를 문서화하고 가능한 코드 및 테스트만 진행한다.
2. Phase 2는 Windows 실제 VST3 compatibility spike로 시작한다. 상용 VST 부재 시 mock 통합 테스트와 실제 VST 검증을 분리한다.
3. Phase 3에서 먼저 동일 DI와 알려진 reference 설정을 사용한다. 이후 다른 연주와 실제 사용자 제공 분리 기타 WAV로 확장한다.
4. 이후 단계는 사용자 승인 및 MVP 성공 판단 이후에 진행한다.

모든 Phase는 테스트 실행 결과를 docs/STATUS.md에 기록해야 한다.
