# Domain Model — WM-811K 기반 분석 및 설계

Status: **실측 완료.** WM-811K 원본 파일(`WM811K.pkl`, 811,457 rows)을 직접 다운로드해서 `pandas`로 로드하고 프로파일링했다 — 아래 수치는 문헌 인용이 아니라 실측 결과다(문헌과 다르면 실측이 이긴다). Logical Data Model은 이 실측을 근거로 확정했다. Physical DDL은 `docs/data-dictionary.md`(SSOT)로 옮겨졌다 — 이 문서는 그 근거 자료로 남는다.

## 0. 조사 방법과 한계

**갱신(Phase "Data Dictionary" 작업 중):** 최초 조사 시점에는 `mirlab.org` 접속이 안 됐지만(`connect ECONNREFUSED`), 이후 재시도에서 정상 접속됐다. **`MIR-WM811K.zip`(약 344MB)을 실제로 내려받아 `MIR-WM811K/Python/WM811K.pkl`(압축 해제 시 약 1.9GB)을 `pandas`로 직접 로드해서 실측했다.** 아래 §1~§2는 이제 문헌 인용이 아니라 **실측 결과**다. 파일은 Git 저장소 밖(로컬 scratchpad)에만 두었고 커밋하지 않았다 — 이유는 §1의 License 항목 참고.

최초 조사 당시 문헌만으로 확인했던 부분(원 논문 인용, GitHub README 등)은 실측과 대조해 맞으면 유지하고 틀리면 고쳤다 — 어디가 실측이고 어디가 여전히 미실측인지는 각 항목에 표시한다.

## 1. WM-811K 조사

| 항목 | 내용 | 근거 |
|---|---|---|
| 이름 | WM-811K (LSWMD, Large-Scale Wafer Map Dataset) | 다수 출처 |
| 원 출처 | 2차 출처에 따르면 TSMC가 제공한 실제 Fab 데이터를 기반으로(원 논문으로 직접 확인하지는 않음) Wu, Jang, Chen이 구축, National Taiwan University MIR Lab(Prof. Roger Jang)이 공개 배포 | [DeepWiki](https://deepwiki.com/makinarocks/awesome-industrial-machine-datasets/4.1-wm-811k-wafer-map-dataset) |
| 원논문 | Wu, M.-J., Jang, J.-S. R., & Chen, J.-L. (2015). *Wafer Map Failure Pattern Recognition and Similarity Ranking for Large-Scale Data Sets.* | [ResearchGate](https://www.researchgate.net/publication/273393496_Wafer_Map_Failure_Pattern_Recognition_and_Similarity_Ranking_for_Large-Scale_Data_Sets) |
| 배포 형태 | **정정(실측):** 파일명은 `LSWMD.pkl`이 아니라 `WM811K.pkl` (Python 버전 기준, MATLAB용 파일은 별도). `MIR-WM811K.zip` 압축 해제 시 약 1.9GB, 압축 상태로는 약 344MB(문헌의 "214MB"는 부정확했음 — 실측치로 정정) | 실측: 직접 다운로드/압축 해제 |
| 미러 | Kaggle에 여러 사용자가 재업로드(`qingyi/wm811k-wafer-map` 등) | Kaggle |
| License | **확인 완료(실측).** `MIR-WM811K.zip` 안의 `readme.txt`에 명시된 원문: "Copyright 2015 Jyh-Shing Roger Jang. Redistribution and use of this data set, with or without modification, are permitted provided that: (1) 저작권 고지와 이 조건을 유지할 것, (2) 재배포/사용 시 반드시 아래 두 인용을 포함할 것 — [1] Wu, Jang, Chen, *Wafer Map Failure Pattern Recognition and Similarity Ranking for Large-Scale Data Sets*, IEEE Trans. Semiconductor Manufacturing, vol.28 no.1, pp.1-12, Feb. 2015, doi:10.1109/TSM.2014.2364237. [2] MIR-WM811K: Dataset for wafer map failure pattern recognition, 2015, http://mirlab.org/dataset/public/". 사실상 BSD류의 permissive License — 재배포/가공 허용, 조건은 저작권 고지 + 2건 인용. **이 프로젝트는 원본 `.pkl`을 Git에 커밋하지 않고(용량도 1.9GB로 부적합), 원본은 직접 내려받아 `data/raw/`에 둘 것(처음에는 Loader가 내려받게 할 계획이었으나 수동 배치로 정했다) — README/AI_ENGINEERING 등 어디에도 인용 누락 없이 위 두 인용을 표기해야 함(→ `README.md` Data 섹션에 반영).** | 실측: `MIR-WM811K/Python/readme.txt` |
| 총 개수 | 811,457개 Wafer Map — **실측 일치** (`df.shape == (811457, 6)`) | 실측 |
| Label 보유 | 172,950개(21.31%) 라벨, 638,507개(78.69%) 무라벨 — **실측 일치**, 문헌 수치와 정확히 동일 | 실측 |

### 컬럼 구조 (실측: `df.dtypes`, 6개 컬럼)

| 컬럼 | pandas dtype | 의미 | 실측 세부사항 |
|---|---|---|---|
| `waferMap` | object (개별 값은 `numpy.ndarray`, dtype `uint8`) | Die 단위 Grid | 값은 정확히 `{0, 1, 2}` 세 가지뿐(3,000개 Wafer 전수 확인) — **0: Die 없음(웨이퍼 원형 밖 여백), 1: Pass, 2: Fail**. Grid 크기는 Wafer마다 다름 — 실측 예: (45,48), (26,26), (53,58) 등 |
| `dieSize` | float64 | Wafer의 전체 Die 개수 | 실측 분포: min 3, 25% 710, 중앙값 953, 75% 1902, **max 48,099**, 서로 다른 값 1,266종. 정수 값이지만 float으로 저장됨. `dieSize=3`처럼 극단적으로 작은 값도 실존 — Historical Loader가 예외 없이 처리해야 함 |
| `lotName` | object (str) | Lot 식별자 | 실측 형식: `"lot1"`, `"lot2"` … 단순 순번 문자열(익명화/해시 아님). **46,293개**의 고유 Lot |
| `waferIndex` | float64 | Lot 내 Wafer 순번 | 실측: 정확히 **1~25** 범위의 정수값(float로 저장). Lot당 실제 Wafer 개수는 문헌 추정("보통 25")보다 훨씬 다양함 — 아래 참고 |
| `trainTestLabel` | object | ML Train/Test Split 표시 | `'Training'`(54,355) / `'Test'`(118,595) / **무라벨 638,507건은 Null이 아니라 `numpy.ndarray([0, 0], dtype=uint64)`라는 Sentinel 값** — 아래 "중요 발견" 참고 |
| `failureType` | object | Failure Pattern 라벨 | 9종 문자열 라벨 또는 위와 동일한 `[0, 0]` Sentinel(무라벨) |

### ⚠️ 중요 발견 (문헌으로는 알 수 없었던 것): "무라벨"이 NaN이 아니다

`failureType`/`trainTestLabel`이 비어 있는 638,507건은 pandas의 `NaN`이 아니라 **`numpy.ndarray([0, 0], dtype=uint64)`라는 2-원소 Sentinel 배열**로 저장되어 있다. 실제로 `df[['failureType','trainTestLabel']].isna().sum()`을 실행하면 **0**이 나온다 — 즉 표준적인 Null 체크로는 이 무라벨 행들을 전혀 걸러내지 못한다. Historical Loader는 값이 `str`인지 `numpy.ndarray`인지로 분기해서 판단해야 한다(`isinstance(v, np.ndarray)` → 무라벨로 취급). 이건 실제 파일을 열어보지 않았다면 절대 알 수 없었던 종류의 함정이고, "충분히 데이터를 이해한 뒤 DDL을 쓴다"는 이번 Phase 원칙이 실제로 값어치를 한 지점이다.

### Lot당 Wafer 개수 (실측)

46,293개 Lot 기준 — 평균 17.5개, 중앙값 24개, **정확히 25개인 Lot이 21,762개(약 47%)로 가장 흔하지만, 1개뿐인 Lot도 3,461개** 존재. 문헌의 "보통 25장 내외"는 최빈값 기준으로는 맞지만 실제 분포는 훨씬 넓게 퍼져 있다 — PostgreSQL `lot.wafer_count`는 고정값을 가정하지 않고 Historical Loader가 매번 실제로 세어서 채운다.

### 데이터 품질 / NULL — 종합 (실측 반영)

- `failureType`/`trainTestLabel`의 "무라벨"은 결측이 아니라 "분류를 안 한 것"이며, 저장 형태가 `[0,0]` Sentinel이라는 것까지 실측으로 확인(위 참고). Historical Loader의 파싱 로직에 정확히 반영해야 함.
- `waferMap` Grid 크기가 실제로 Wafer마다 다름을 3개 이상의 서로 다른 크기로 실측 확인 — 이 프로젝트는 이미지 분류를 하지 않고 Array 그대로 저장하므로(ClickHouse `Array(Array(UInt8))`) 문제가 되지 않는다.
- `dieSize`(=Die 총 개수)가 3부터 48,099까지 넓게 분포 — Yield 계산의 분모가 항상 가변적이라는 뜻이고, 극단적으로 작은 값(3)도 예외 처리 없이 정상 데이터로 받아들여야 한다.
- `lotName`은 익명화되지 않은 단순 순번 형식 — License(§ 위 표)가 요구하는 인용만 지키면 재배포/가공에 특별한 개인정보/보안 이슈는 없어 보인다(법률 자문은 아님).

## 2. Data Profiling — Failure Pattern 분포

라벨이 있는 172,950개 기준 — **실측치, 문헌 인용 수치와 완전히 일치**(아래 합산 시 정확히 172,950):

| Failure Pattern | 개수 | 비율 |
|---|---|---|
| none (정상) | 147,431 | 85.2% |
| Edge-Ring | 9,680 | 5.6% |
| Edge-Loc | 5,189 | 3.0% |
| Center | 4,294 | 2.5% |
| Loc | 3,593 | 2.1% |
| Scratch | 1,193 | 0.7% |
| Random | 866 | 0.5% |
| Donut | 555 | 0.3% |
| Near-full | 149 | 0.1% |

### 해석

- **심각한 Class 불균형**: 라벨된 것 중에서도 85%가 "정상"이고, 나머지 8개 결함 Pattern에 전체의 15%만 분포. 그중에서도 Near-full(0.1%)·Donut(0.3%)은 표본이 극히 적다 — 이 두 Pattern에 대한 통계(예: "이번 주 Donut 발생률 증가")는 표본 크기가 작아 노이즈에 취약하다는 걸 항상 염두에 둬야 함.
- **Pass/Fail 비율(Die 단위)과 Failure Pattern 비율(Wafer 단위)은 다른 지표**: `failureType=none`은 "그 웨이퍼에 유의미한 결함 Pattern이 없다"는 뜻이지 "모든 Die가 100% Pass"라는 뜻이 아님(정상 웨이퍼도 Random하게 소수의 Die는 Fail일 수 있음). Die 단위 Pass/Fail 비율(Yield)은 `waferMap`을 직접 집계해서 계산해야 하는, Failure Pattern 라벨과는 별개의 지표.
- **Label 품질**: 라벨링을 "Domain Expert"가 수행했다고 여러 출처가 명시 — 라벨 자체의 신뢰도는 비교적 높다고 볼 수 있으나, 정확히 어떤 기준/가이드라인으로 분류했는지는 원 논문을 봐야 확인 가능(이번 조사에서는 미확인).
- **향후 AI 분석 시 고려사항**:
  1. Defect Pattern 관련 Analytics/Dashboard는 항상 "라벨된 21.3%만의 분포"임을 명시해야 함 — 전체 811K에 대한 결함 분포인 것처럼 보이면 안 된다.
  2. 소표본 Pattern(Near-full, Donut)에 대한 AI Insight는 `docs/ai-insight.md` §7의 Confidence 기준(독립 근거 신호 개수)에서 표본 크기를 반드시 고려해야 함 — 표본이 적을수록 우연에 의한 변동일 가능성이 커짐.
  3. `none`이 85%를 차지하므로, 단순 "가장 흔한 Pattern"을 보여주는 대시보드는 항상 `none`만 보여주는 무의미한 결과가 됨 — Yield Trend/Defect Pareto는 `none`을 제외한 실제 결함 Pattern들 사이의 비교로 설계해야 함.

## 3. Domain 이해 — 반도체 제조 관점

| 개념 | 반도체 제조 관점 정의 | WM-811K에 실존하는가 |
|---|---|---|
| **Wafer** | 여러 Die가 동시에 만들어지는 원형 실리콘 기판 한 장. Fab 공정 전체를 거친 뒤 최종 Test(E-test/Wafer Sort)에서 Die 단위 Pass/Fail이 결정됨 | ✅ 실존 — `waferMap` 자체가 이것 |
| **Lot** | 여러 Wafer(보통 25장 내외)를 하나의 단위로 묶어 같은 장비/Recipe로 함께 처리하는 생산 단위 | ✅ 부분 실존 — `lotName`+`waferIndex`로 "몇 번째 Lot의 몇 번째 웨이퍼"라는 **그룹핑**은 실제 데이터. 단, 그 Lot이 어떤 장비/Recipe로 처리됐는지는 **데이터에 없음** |
| **Equipment** | Etch, Deposition, Inspection 등 하나의 공정 단계를 수행하는 실제 장비 | ❌ 부재 — WM-811K는 Equipment 정보를 전혀 제공하지 않음. **Synthetic 필요** |
| **Recipe** | 장비가 그 공정 단계에서 적용하는 파라미터(시간/온도/압력 등) 집합 | ❌ 부재 — 마찬가지로 데이터에 없음. **Synthetic 필요** |
| **Product** | 그 Lot이 만들고 있는 제품/칩 종류 | ❌ 부재 — Logic/Memory 등 구분 정보 없음. **Synthetic 필요** |
| **Defect** | Die 단위의 결함 — Fail로 판정된 개별 Die | ✅ 실존 — `waferMap`의 값 2가 Fail Die |
| **Failure Pattern** | 웨이퍼 위 Fail Die들이 만드는 공간적 패턴 — 특정 공정/장비 문제를 시사하는 진단 단서 | ✅ 부분 실존 — 172,950개(21.3%)에만 `failureType` 라벨 존재 |
| **Yield** | (Pass Die 수) / (전체 Die 수) — 제조 KPI | ⚠️ **직접 필드로는 없지만 `waferMap`에서 계산 가능** (Synthetic이 아니라 Derived) |

### Failure Pattern과 실제 공정 문제의 대응 (일반적으로 알려진 해석)

이 프로젝트의 AI Insight Layer가 나중에 "Candidate Cause"를 제안할 때 참고할 수 있는, 업계에서 통상적으로 이야기되는 대응 관계(WM-811K 자체가 원인을 알려주는 건 아니고, 반도체 도메인 지식으로 흔히 논의되는 해석):

- **Edge-Ring / Edge-Loc**: 웨이퍼 가장자리에 집중 — Edge Bead Removal, CMP(화학적 기계 연마) Edge 균일도, Chuck 접촉 불량과 자주 연관.
- **Center**: 중심부에 집중 — 노(Furnace)/CVD 공정의 온도 비균일, Chucking 문제와 자주 연관.
- **Donut**: 중심도 가장자리도 아닌 고리 모양 — 특정 증착/식각 비균일성 패턴.
- **Scratch**: 선형 패턴 — 웨이퍼 이송/취급(Handling Robot, Cassette) 중 물리적 손상 가능성.
- **Random**: 무작위 산재 — Particle 오염과 자주 연관.
- **Near-full**: 웨이퍼 대부분이 Fail — 잘못된 Recipe 적용, 장비 이상 등 심각한 공정 이탈을 시사.

이 대응 관계는 `docs/ai-insight.md`가 이미 요구하는 "근거 있는 Candidate Cause"의 원천이 될 수 있지만, WM-811K 자체는 이 인과관계를 검증해주지 않으므로 — AI Insight가 "Edge-Ring이니까 CMP 문제"라고 **확정** 짓지 않고 어디까지나 Candidate로만 제안해야 한다는 기존 원칙([ADR-004](decisions/004-ai-insight-decision-support-not-automation.md))이 여기서도 그대로 적용된다.

## 4. WM-811K 실존 정보 vs. 프로젝트에서 Synthetic하게 만들어야 하는 정보

| 데이터 | 출처 |
|---|---|
| Wafer, Wafer Map(Die Grid), Lot 그룹핑(`lotName`/`waferIndex`), Failure Pattern 라벨(일부), Yield(계산값) | **WM-811K 실존** |
| Equipment, Recipe, Product, Equipment Configuration | **전부 Synthetic** — WM-811K에는 어떤 단서도 없음 |
| Sensor Event(Streaming) | **전부 Synthetic** — 완전히 별도 Synthetic Sensor Generator가 생성 (WM-811K와 무관) |
| `trainTestLabel` | WM-811K에 존재하지만 **이 프로젝트에서는 채택하지 않음** — ML 학습/평가 Split이라는 개념 자체가 이 프로젝트의 목적(Analytics/Insight)과 무관. Historical Loader가 이 컬럼은 버림(또는 원본 보존용으로만 별도 보관, Domain Model에는 포함하지 않음). |

**결론:** PostgreSQL의 Equipment/Recipe/Product/Configuration Entity는 WM-811K가 요구해서 만드는 게 아니라, ① Yield/Defect를 "어떤 장비/Recipe/제품에서 발생했는가"로 분석하고 싶은 이 프로젝트의 Analytics 목적, 그리고 ② Streaming(Synthetic Sensor) 쪽이 실제로 Equipment/Recipe를 참조해야 한다는 요구사항 때문에 존재한다. WM-811K의 실제 Lot(`lotName`)들은 이 Synthetic Equipment/Recipe/Product 중 하나에 (예: 순환 배정 또는 일관된 Hash 기반 배정으로) 연결한다 — 이게 `docs/data-model.md`에 있던 "열린 질문"(`wafer_map.lot_id`를 Synthetic Lot에 연결할지)의 답이다.

## 5. Logical Data Model

Physical Column이 아니라 Entity·Relationship·Cardinality 수준.

| Entity | 설명 | 저장소 |
|---|---|---|
| Product | Synthetic. 제품 종류 | PostgreSQL |
| Recipe | Synthetic. Product에 적용하는 공정 파라미터 집합 | PostgreSQL |
| Equipment | Synthetic. 물리 장비 | PostgreSQL |
| EquipmentConfiguration | Synthetic. Equipment 설정의 시간 이력 | PostgreSQL |
| Lot | 실제 `lotName` 기반 + Synthetic하게 Product/Recipe/Equipment에 연결 | PostgreSQL (식별자), ClickHouse(웨이퍼 연결) |
| Wafer | 실제 WM-811K `waferMap`/`dieSize`/`waferIndex` | ClickHouse |
| FailurePattern | 실제 WM-811K `failureType` (Wafer의 속성으로 저장, 별도 테이블 아님 — 9개 고정 Category라 정규화 이득이 적음) | ClickHouse (Wafer의 컬럼) |
| SensorEvent | 전부 Synthetic, Kafka로 유입 | ClickHouse |

### Relationship / Cardinality

```
Product        (1) ── (N) Recipe              "제품은 여러 버전의 Recipe를 가진다"
Recipe         (1) ── (N) Lot                  "하나의 Recipe는 여러 Lot에 적용된다"
Equipment      (1) ── (N) Lot                  "하나의 장비는 여러 Lot을 처리한다"
Equipment      (1) ── (N) EquipmentConfiguration "장비 설정은 시간에 따라 이력을 가진다"
Lot            (1) ── (N) Wafer                "하나의 Lot은 여러(보통 ~25장) Wafer를 포함한다"
Lot            (1) ── (N) SensorEvent          "Lot 처리 중 여러 Sensor Event가 발생한다"
Equipment      (1) ── (N) SensorEvent          "장비는 여러 Sensor Event를 발생시킨다"
Wafer          (0..1)── FailurePattern         "Wafer는 Failure Pattern 라벨을 가질 수도, 안 가질 수도 있다 (약 78.7%는 없음)"
```

Wafer↔Lot, SensorEvent↔Lot/Equipment 연결은 PostgreSQL↔ClickHouse Cross-store 관계이므로 FK로 강제되지 않는다(`architecture.md` §8과 동일한 이유).

### Factory Metadata 배정 규칙 및 Synthetic Timeline (ADR-010)

Lot의 Product/Recipe/Equipment 배정과 `start_time`/`end_time`은 전부 [ADR-010](decisions/010-factory-metadata-design.md)에 정의된 규칙으로 **결정적으로** 생성한다 — 핵심 원칙은 **`failure_pattern`을 배정 로직의 입력으로 쓰지 않는 것**(Label Leakage 방지). 요약:

- Product: Lot 내 최빈 die_count → 상위 10개 값 + Misc 1개(총 11개)
- **Equipment**: `stable_hash(lot_code) % 21`로 Type(`//3`)과 개별 대수(`%3`)를 직접 결정 — SHA-256 기반, 환경/런타임 독립적. Recipe/Product를 거치지 않는다(카디널리티 11인 Product/Recipe를 거치면 쏠림이 생김을 실측으로 확인, ADR-010 §A).
- **Scheduling**: 21개 Equipment 각각을 독립 Queue로 취급, `lot_code` 오름차순으로 2025-01-01T00:00:00Z부터 순차 배치(Lot 처리 시간 2h 고정) — 같은 Equipment에서 Lot 시간이 겹치지 않음을 보장 (ADR-010 §B~§C)
- Recipe: (Equipment 배정과 무관하게) 같은 Product의 Lot을 스케줄링 후 확정된 `start_time` 순으로 반씩 나눠 v1/v2 (`valid_from`/`valid_to`로 유효 기간 관리, `DEFAULT now()` 미사용 — Synthetic Timeline과 실제 시각 혼용 방지)

**⚠️ `lot.start_time`/`end_time`은 WM-811K의 실제 생산 시각이 아니라 Synthetic Timeline이다** — Equipment별 Queue 순차 스케줄링으로 결정적으로 계산한 값(전체를 날짜 범위에 단순 균등 배치하는 게 아니라, Equipment 용량과 겹침 없음을 실측 검증해서 나온 값 — ADR-010 §B~§C). 결함과 공정 조건의 상관관계가 필요해지면, 이 Synthetic Timeline 위에 Synthetic Sensor Generator/Configuration 단계에서 원인 조건을 먼저 주입하고 결과가 거기서 나오게 한다(ADR-010) — WM-811K의 이미 확정된 실제 라벨에 원인을 거꾸로 끼워 맞추지 않는다.

## 6. ERD (Logical)

```mermaid
erDiagram
    PRODUCT ||--o{ RECIPE : "has versions"
    RECIPE ||--o{ LOT : "applied to"
    EQUIPMENT ||--o{ LOT : "processes"
    EQUIPMENT ||--o{ EQUIPMENT_CONFIGURATION : "has history"
    LOT ||--o{ WAFER : "contains (~25)"
    LOT ||--o{ SENSOR_EVENT : "generates"
    EQUIPMENT ||--o{ SENSOR_EVENT : "emits"

    PRODUCT {
        string product_code
        string name
    }
    RECIPE {
        string recipe_code
        int version
    }
    EQUIPMENT {
        string equipment_code
        string equipment_type
    }
    EQUIPMENT_CONFIGURATION {
        string config_key
        string config_value
        datetime effective_from
    }
    LOT {
        string lot_code "WM-811K lotName 기반, 실제"
        int wafer_count
    }
    WAFER {
        string wafer_id "실제, WM-811K"
        int wafer_index "실제"
        array die_grid "실제, waferMap"
        int die_count "실제, dieSize"
        string failure_pattern "실제, ~21.3%만 값 있음"
    }
    SENSOR_EVENT {
        datetime event_time "전부 Synthetic"
        string sensor_name
        float value
    }
```

## 7. PostgreSQL 역할 — 재확인

Metadata DB. WM-811K 기준으로 불필요한 Entity는 만들지 않는다는 원칙에 따라, Product/Recipe/Equipment/Configuration/Lot **5개만** 유지한다(추가 확장 없음). 이 중 Lot만 WM-811K의 실제 `lotName`에 뿌리를 두고, 나머지 4개는 §4에서 설명한 이유로 Synthetic이다.

## 8. ClickHouse 역할 — Raw Event vs. Analytics Layer 구분

| 계층 | 내용 | 비고 |
|---|---|---|
| Raw Event | `sensor_events`(Synthetic Streaming), `wafer_map`(WM-811K 실제 Wafer 단위 결과) | 원본 그대로, 변형 없음 |
| Analytics Layer | `yield_daily` 등 Materialized View 집계 | `architecture.md` §6, [ADR-005](decisions/005-analytics-pipeline-materialized-views.md)에 정의된 대로 Raw Event를 집계해서 만듦 |
| AI Insight Input | Analytics Layer의 집계 결과만 | `wafer_map`/`sensor_events` Raw를 AI Insight가 직접 읽지 않음 ([ADR-005](decisions/005-analytics-pipeline-materialized-views.md) §AI Insight와의 관계) |

## 9. DDL — 실측 완료로 보류 해제

최초 조사(문헌 기반) 시점에는 WM-811K 유래 `lot`/`wafer_map` 관련 Physical DDL을 "실측 대기"로 보류했다. 이후 원본 파일을 실제로 다운로드해서 프로파일링을 완료했으므로(§1의 실측 표), 이 보류는 해제한다. Physical DDL의 SSOT는 이제 이 문서가 아니라 **[`data-dictionary.md`](data-dictionary.md)** — 모든 컬럼 타입/제약/출처가 실측 근거와 함께 거기 정리되어 있다.
