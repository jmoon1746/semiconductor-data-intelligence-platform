# Benchmark 기록

개별 Benchmark 실행 결과는 이 디렉터리에 파일 하나씩 남긴다. [`docs/performance.md`](../performance.md)는 "무엇을 언제 측정할 계획인지"에 대한 요약/인덱스 역할만 하고, 실제 숫자와 재현 방법은 항상 여기에 있다.

## 파일명 규칙

`YYYY-MM-DD-<슬러그>.md` (예: `2026-08-17-wm811k-profiling.md`)

## 템플릿

```
### <이름> — YYYY-MM-DD

**질문:** 무엇을 알아내려 하는가?
**환경:** 하드웨어/환경, 데이터 규모, 설정 (재현 가능할 만큼 구체적으로)
**방법:** 어떻게 측정했는가 (도구, 쿼리, 실행 횟수, Cold vs. Warm)
**결과:** 실제 숫자 — 처리 시간 / Rows per sec / Batch Size / Memory / CPU / Retry / Error Count 중 해당하는 것
**해석:** 무엇을 의미하고, 무엇을 의미하지 않는가
**Follow-up:** 이 결과가 다음에 무엇을 하게 만드는가 (튜닝, ADR, 재측정)
```

재현 가능한 방법이 없는 Benchmark는 엔지니어링 근거가 아니라 마케팅 주장이다 — 반드시 실행 명령/스크립트를 명시한다.

## 기록 목록

| 날짜 | 이름 | 요약 |
|---|---|---|
| 2026-08-17 | [WM-811K Profiling](2026-08-17-wm811k-profiling.md) | 811,457건 pkl 로딩+집계, 5.69s, 142,573 rows/sec |
| 2026-08-17 | [Historical Loader Full Load](2026-08-17-historical-loader.md) | 811,457건 ClickHouse 적재 185.29s(4,379 rows/sec), 재실행 시 Idempotency 실증(신규 0건, 811,457건 Skip), 실패 0건 |
| 2026-08-30 | [Factory Metadata Generator](2026-08-30-factory-metadata.md) | 46,293 Lot에 Product/Recipe/Equipment 결정적 배정, Equipment 겹침 0건, 최대 가동률 53.2%, 재실행 Idempotency 확인 |
