# data/

이 디렉터리는 [Data Management Policy](../CLAUDE.md#data-management-policy-2026-08-17부터-적용)를 따릅니다. Raw Data와 Generated Data를 명확히 구분합니다.

## 구조

```
data/
├── raw/         # 원본 데이터. Git에 커밋하지 않음(.gitignore 대상)
├── processed/   # Loader 실행 후 생성되는 전처리 중간 산출물. Git에 커밋하지 않음
├── sample/      # 프로젝트 설명용 소규모 공개 샘플. Git에 커밋함
└── README.md    # 이 파일
```

`raw/`, `processed/`는 로컬에만 존재합니다 — 이 Repository를 Clone해도 비어 있습니다. 아래 방법으로 직접 채워야 합니다.

## 원본 데이터: WM-811K

- **원본 위치:** http://mirlab.org/dataSet/public/MIR-WM811K.zip (National Taiwan University MIR Lab)
- **다운로드 방법:**
  ```bash
  curl -o /tmp/MIR-WM811K.zip http://mirlab.org/dataSet/public/MIR-WM811K.zip
  unzip /tmp/MIR-WM811K.zip -d data/raw/
  # 실제 파일 위치: data/raw/MIR-WM811K/Python/WM811K.pkl (약 1.9GB)
  ```
- **구조/컬럼/실측 통계:** [`docs/domain-model.md`](../docs/domain-model.md), [`docs/data-dictionary.md`](../docs/data-dictionary.md) 참고 — 총 811,457개 Wafer Map, 172,950개(21.31%)만 라벨링됨.

### License / 인용 요구사항

WM-811K는 Copyright 2015 Jyh-Shing Roger Jang. 재배포/가공은 허용되지만(원본 `readme.txt` 기준), **저작권 고지 유지 + 아래 두 인용을 포함**해야 합니다.

> Ming-Ju Wu, Jyh-Shing Roger Jang, and Jui-Long Chen, "Wafer Map Failure Pattern Recognition and Similarity Ranking for Large-Scale Data Sets," in IEEE Transactions on Semiconductor Manufacturing, vol. 28, no. 1, pp. 1-12, Feb. 2015, doi: 10.1109/TSM.2014.2364237.
>
> MIR-WM811K: Dataset for wafer map failure pattern recognition, 2015. http://mirlab.org/dataset/public/

이 인용은 [`README.md`](../README.md)의 Data 섹션에도 표시되어 있습니다. `data/raw/`의 원본 `.pkl` 파일 자체(약 1.9GB)는 용량 때문에, 그리고 이 Repository가 직접 재배포처가 될 필요는 없기 때문에 Git에 커밋하지 않습니다 — 위 다운로드 방법으로 각자 받습니다.

## Loader 실행 방법

Historical Loader(`ingestion/historical_loader.py`, WM-811K → ClickHouse 적재)의 실행 순서는 [`docs/runbook.md`](../docs/runbook.md)에 있습니다. Profiling 스크립트는 아래와 같이 실행합니다:

```bash
python3 ingestion/profile_wm811k.py
# data/raw/MIR-WM811K/Python/WM811K.pkl 을 읽어 analysis/ 에 Profiling 결과를 생성
```

## `sample/`

`data/sample/wafer_sample.json`은 **실제 WM-811K 데이터가 아니라 절차적으로 생성한 Synthetic Sample**입니다 (`_synthetic: true`로 명시). 실제 데이터를 노출하지 않아 License 리스크가 없고, 원본을 내려받지 않은 사람도 재현할 수 있습니다.

```bash
python3 ingestion/generate_synthetic_sample.py
# data/sample/wafer_sample.json 재생성 (고정 Seed=42, 매번 동일한 결과)
```

Die Grid 값 인코딩(0=Die 없음/1=Pass/2=Fail)과 대략적인 Grid 크기/Die 개수 범위는 WM-811K 실측 통계(`docs/domain-model.md`, `analysis/dataset_summary.csv`)를 참고해 "그럴듯하게" 맞췄지만, 실제 Wafer 값을 복사한 것은 아닙니다 — 포트폴리오를 보는 사람이 데이터 형태를 바로 확인할 수 있게 하는 용도이지, 원본 데이터를 대체하거나 분석 근거로 쓰이는 용도가 아닙니다.
