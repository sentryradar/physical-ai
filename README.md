# physical-ai

SENTRYRADAR 피지컬 AI(Physical AI) 뉴스 브리핑 저장소입니다.

- GitHub Pages: https://sentryradar.github.io/physical-ai/
- 브랜치 계층: `main` ← `develop` ← 작업 브랜치(`feat/*`, `fix/*`, `docs/*`, `chore/*`)
- 정기 트리거 슬롯: `27 * * * *` (Cloudflare Worker `sentryradar-cron-dispatcher`)

## 확정 필터 (도메인 기반)

- `휴머노이드`
- `자율주행`
- `산업로보틱스`
- `월드모델`
- `무인이동체`

## Phase 상태

- Phase 1: 저장소 부트스트랩, GitHub Pages, Actions 기본 골격, Cloudflare Worker 크론 슬롯 확장
- Phase 2: 수집·선별·요약 스크립트 및 전용 UI 연결 예정
