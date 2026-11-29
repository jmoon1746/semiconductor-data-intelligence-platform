# Glossary

이 프로젝트 문서 전반에서 쓰는 용어. 두 범주로 나눕니다: 제조 도메인 용어(소프트웨어 배경 독자를 위해)와 인프라/데이터 용어(제조 배경 독자를 위해) — 이 프로젝트는 의도적으로 두 독자층 사이에 걸쳐 있습니다.

## 제조 도메인

| 용어 | 의미 |
|---|---|
| **Wafer** | 여러 개의 Chip(Die)이 동시에 만들어지는, 얇게 자른 반도체 소재 원판. |
| **Die** | Wafer 위에 있는 개별 Chip 하나 분량의 회로; Wafer 하나에는 Grid 형태로 여러 Die가 있음. |
| **Lot** | 같은 장비/레시피 순서로 함께 처리되는 Wafer 묶음. 생산 추적의 중심 단위. |
| **Recipe** | 장비가 Lot을 처리할 때 적용하는 공정 파라미터 집합(시간, 온도, 압력 등). |
| **Yield** | 생산된 전체 대비 검사를 통과/규격을 만족한 Die(또는 Wafer)의 비율. 이 프로젝트가 분석하는 핵심 제조 KPI. |
| **Defect Pattern** | Wafer Map 위에서 불량 Die가 만드는 공간적 패턴(예: 가장자리에 집중, 고리 모양, 무작위 분산) — 특정 장비/공정 문제를 진단하는 단서가 되는 경우가 많음. WM-811K는 이를 Center, Donut, Edge-Loc, Edge-Ring, Loc, Near-full, Random, Scratch, none으로 라벨링함. |
| **Equipment** | 하나의 공정 단계(Etching, Deposition, Inspection 등)를 수행하는 물리적 장비. |
| **Fab** | "Fabrication Plant"의 줄임말 — Wafer를 제조하는 시설. |
| **SECS/GEM** | 실제 반도체 장비가 상태/데이터를 보고할 때 쓰는 표준 통신 Protocol. 이 프로젝트에서는 구현하지 않음(대신 Synthetic Generator 사용) — 비판적 리뷰에서 실제 Protocol 관련 Gap으로 지적된 부분. |

## 인프라 / Data Engineering

| 용어 | 의미 |
|---|---|
| **OLTP** | Online Transaction Processing — 강한 일관성을 가진 다수의 작은 읽기/쓰기에 최적화 (이 프로젝트: PostgreSQL). |
| **OLAP** | Online Analytical Processing — 과거 데이터에 대한 대규모 Scan/집계에 최적화 (이 프로젝트: ClickHouse). |
| **MergeTree** | ClickHouse의 핵심 저장 엔진 계열; Append 최적화, Background에서 Part를 Merge, 정의된 Sort Key로 정렬. |
| **Kafka Topic/Partition** | 이름이 있는 Stream(Topic)을 병렬 처리를 위해 순서가 있고 독립적으로 소비 가능한 Partition으로 나눈 것. |
| **Consumer Lag** | Kafka Consumer가 가장 최근에 발행된 메시지로부터 얼마나 뒤처져 있는지 — Streaming 상태의 핵심 지표. |
| **ADR** | Architecture Decision Record — 결정, 배경, 검토한 대안, 결과를 담은 짧은 문서. → `decisions/`. |
| **SCD (Slowly Changing Dimension)** | Reference 데이터의 이력 변경을 추적하는 데이터 모델링 패턴 (`equipment_configuration`에 Type 2 방식으로 적용). |
| **Materialized View** | 미리 계산되어 저장되고 점진적으로 갱신되는 Query 결과 — 여기서는 `yield_daily` Rollup에 사용. |

*(이 Glossary는 문서에서 새 용어가 쓰일 때마다 자라납니다 — 나중에 한꺼번에 갱신하는 대신, 그 용어를 도입하는 Phase와 함께 바로 추가합니다.)*
