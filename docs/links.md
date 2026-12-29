# 링크

| 항목 | 주소 | 비고 |
|---|---|---|
| 배포 사이트 | https://evrd.fyi | 집 노트북 서버(Ubuntu Server + Docker Compose), Caddy 자동 HTTPS, Porkbun DDNS |
| 데모 (예시 데이터) | https://evrd.fyi/c/y-DZVuBkvsqQ9fezySV4Aw/report | 30일 기록이 채워진 예시 체험. [매일 기록 화면](https://evrd.fyi/c/y-DZVuBkvsqQ9fezySV4Aw) · 주간 리포트 [1주차](https://evrd.fyi/c/y-DZVuBkvsqQ9fezySV4Aw/week/1) · [2주차](https://evrd.fyi/c/y-DZVuBkvsqQ9fezySV4Aw/week/2) · [3주차](https://evrd.fyi/c/y-DZVuBkvsqQ9fezySV4Aw/week/3) · [4주차](https://evrd.fyi/c/y-DZVuBkvsqQ9fezySV4Aw/week/4). 실제 사용자 기록이 아닙니다 |
| 헬스 체크 | https://evrd.fyi/healthz | `{"ok": true}` |
| GitHub 저장소 (제출용, 공개) | https://github.com/AI-HealthCare-07/watchme | 개발 저장소의 사본. 작성자 이메일·집 네트워크 정보만 가리고 커밋 이력은 그대로(커밋 번호는 원본과 다릅니다) |
| GitHub 원본 (개발용, 비공개) | https://github.com/ynofire/watchme | 제출물에 적힌 커밋 번호는 이 저장소 기준 |
| 운영 지표 | https://evrd.fyi/admin | 관리자만(`ADMIN_KEY` 쿠키) |

## 문서

| 문서 | 위치 |
|---|---|
| 설계(원래) | `docs/superpowers/specs/2026-11-13-watchme-design.md` |
| 1단계 개편 설계 | `docs/superpowers/specs/2026-11-16-watchme-redesign-design.md` |
| 2단계 설계 | `docs/superpowers/specs/2026-11-16-watchme-phase2-design.md` |
| 3단계 설계(AI 한 줄 요청) | `docs/superpowers/specs/2026-11-18-watchme-phase3-ai-design.md` |
| 랜딩 개편·대표 아이콘 설계 | `docs/superpowers/specs/2026-11-18-watchme-landing-icon-design.md` |
| 주간 리포트 설계 | `docs/superpowers/specs/2026-11-18-watchme-weekly-report-design.md` |
| 운영 지표 설계 | `docs/superpowers/specs/2026-11-18-watchme-admin-metrics-design.md` |
| 카톡 알림 시간 선택 설계 | `docs/superpowers/specs/2026-11-23-watchme-notify-time-design.md` |
| 랜딩 모션 설계 | `docs/superpowers/specs/2026-11-24-watchme-landing-motion-design.md` |
| 첫 기록 유도·저녁 폰 알림 설계 | `docs/superpowers/specs/2026-12-28-watchme-first-record-push-design.md` |
| 내 기록 지우기·건강 정보 동의 설계 | `docs/superpowers/specs/2026-12-28-watchme-delete-records-design.md` |
| 구현 계획 | `docs/superpowers/plans/` (1단계·개편·2단계·3단계·랜딩·주간 리포트·운영 지표·첫 기록 유도) |
| 서버 운영 기록 | `docs/server-runbook.md` |
| 제출물 | `deliverables/` |

## 데이터 출처

| 자료 | 용도 |
|---|---|
| 질병관리청 국민건강영양조사(KNHANES) 2022–2024 원시자료 | 성별·연령대별 평균 키·체중, 고혈압·당뇨 유병률, BMI 로지스틱 회귀 계수, 걷기 문항(BE3_31·32·33) 또래 비율 (`scripts/knhanes_stats.py` → `app/data/korea_stats.json`) |
| Google Gemini API (무료 등급) | AI 한 줄 요청: 후보 메뉴·운동 중 뺄 것 고르기 |
| Pretendard / 나눔고딕 (SIL OFL) | 웹 글꼴(자체 호스팅) / PDF 글꼴 |

## 발표 자료

| 항목 | 주소 | 비고 |
|---|---|---|
| 발표 슬라이드 (21장) | [deliverables/](../deliverables/) | 결과보고서 PPTX |
| 시연 영상 (4분 21초) | https://youtu.be/hnwsWzHXcWc | 내레이션·배경음악은 AI 생성(ElevenLabs) |
