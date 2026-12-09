# Expression table 분석 의뢰 양식 (연구용)

고객이 아래 3개 파일을 주면 `customer_run.py` 한 번으로 분석 전체가 실행됩니다.

## 1. count 표 (`counts.tsv` 또는 `.csv`)
- 행 = 유전자, 열 = 샘플. 첫 열은 유전자 ID입니다.
- 유전자 ID는 Ensembl(버전 포함 가능, 예: ENSG00000141510.17), Entrez(숫자), HGNC 심볼 중 하나면 되고, 종류는 자동으로 인식합니다.
- **반드시 raw 정수 count**여야 합니다. TPM, FPKM, CPM, log 값은 차등발현 분석에 쓸 수 없으므로 거부됩니다.
- 전체 유전자 표를 받아야 합니다. 유의한 유전자만 거른 표는 받을 수 없습니다.

## 2. 샘플 표 (`samples.tsv`)
- `sample_id` 열이 필수이고, count 표의 열 이름과 같아야 합니다.
- 비교 그룹(예: condition), 보정할 변수(예: sex, batch), 같은 환자의 반복 샘플이면 환자 ID 열을 넣습니다.

## 3. 비교 설정 (`project.json`)
- `factor`: 비교할 열, `numerator` 대 `denominator`(예: Treated 대 Control, 양수 log2FC = numerator에서 높음)
- `covariates`: 보정 변수 (선택)
- `paired_by`: 같은 환자의 전후 비교일 때 환자 ID 열 (선택)
- `filter`: 일부 샘플만 쓸 때 (예: `{"response": ["PRCR"]}`)
- 비교는 여러 개를 넣을 수 있고, 2개 이상이면 비교 간 heatmap이 추가됩니다.

## 기본 조건
- 사람(Homo sapiens)만 지원합니다.
- 그룹당 최소 2개, 권장 3개 이상의 샘플이 필요합니다.

## 결과물
- `report.html`: 요약 표, Figure, 방법, 한계가 들어간 1개 파일 보고서
- `validation.json`: 입력 검사 결과와 경고
- 비교별 TSV: DE 표, Reactome ORA와 GSEA, Hallmark GSEA, TF 활성(CollecTRI), 경로 활성(PROGENy)
- `cell_population_scores.tsv`: 샘플별 세포 구성 점수
- `figures/`: QC/PCA와 세포 구성, 비교별 4패널 Figure, 비교 간 heatmap

## 실행
```bash
python -B real_data/customer_run.py --counts counts.tsv --samples samples.tsv \
    --project project.json --refs <참조 DB 폴더> --output <새 폴더>
```
