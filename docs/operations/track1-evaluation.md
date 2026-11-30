# Track 1 S1~S8 및 IEEE-CIS 실효성 평가

이 평가는 기존 FastAPI API와 운영 Neo4j 데이터를 수정하지 않는 오프라인 평가 환경이다. 결과는 조사 우선순위의 비교용이며, 실제 암표 적발 정확도·불법성·사기 확률을 주장하지 않는다.

## 입력과 보안 경계

- S1~S8은 고정 seed(`20261108`), `acct-s1-*` 같은 명백한 합성 식별자, 비운영 HMAC 토큰만 사용한다. `scripts/mock_generator.py`와 `data_hasher.py`는 호출하지 않는다.
- 정답(`investigation_labels`, 실제 관계 그룹)은 `EvaluationRecord`와 분리되어 기준선 입력에 들어가지 않는다.
- S8은 tenant 범위 HMAC 토큰으로 교차 tenant 연결이 생기지 않는지 확인하는 합성 검사다. Data API 전체의 tenant 인증/인가를 증명하지 않는다.
- IEEE-CIS 원본과 `isFraud` 정답은 저장소 밖의 비공개 폴더에만 둔다. CLI는 원본을 읽기 전용으로 처리하고 원본 행·대리 속성·정답을 결과에 기록하지 않는다.
- Kaggle 다운로드, 로그인, 외부 모델 API, 유료 클라우드 리소스 생성은 이 코드에 없다.

## 기준선과 고정 정책

| 이름 | 정의 |
|---|---|
| B0 | 세 번의 고정 seed 무작위 거래 순위 (`seed`, `seed+1`, `seed+2`) |
| B1 | tenant/event 범위에서 결제·주소·기기·IP의 공유 여부를 고정 가중치로 합산 |
| B2 | 동일한 네 신호를 잇는 로컬 WCC. Louvain으로 표기하지 않음 |
| B3 | 기존 `GraphService.analyze_louvain`을 호출하는 GDS Louvain |

각 기준선은 같은 레코드·같은 순위 예산을 사용한다. 군집 점수는 구성 거래에 같은 점수를 부여하고, 여러 군집이면 최대값을 쓴다. 순위 동점은 `score DESC, ticket_id ASC`로 고정한다. 후보는 점수가 0보다 큰 거래이며, 후보 커버리지는 전체 거래 중 후보 비율이다. 미선정 거래를 정상으로 재분류하지 않는다.

`Precision@1%`과 `Recall@5%`의 K는 `floor(N * 비율)`이다. 작은 표본에서 K=0이거나 양성 레이블이 없으면 해당 지표는 `N/A`이며 0으로 바꾸지 않는다. IEEE에는 관계 군집 정답이 없으므로 ARI/NMI와 정상 공유 오탐은 `N/A`다.

## 합성 실행

기본 출력은 저장소 밖 `%USERPROFILE%\.ticket-defender\evaluation-results`이다. 다른 위치는 저장소 밖의 폴더만 지정할 수 있다.

```powershell
python -m evaluation.track1 synthetic
python -m evaluation.track1 synthetic --output-dir D:\ticket-defender-private-results
```

GDS B3는 기존 운영 Neo4j가 아니라 `tests/run_gds_integration.ps1` 방식의 격리 GDS만 명시 연결한다. URI와 비밀번호가 있어도, `tdissue19gds` 프로젝트 라벨, `neo4j` 서비스 라벨, 동적으로 매핑된 127.0.0.1 Bolt 포트, `neo4j:5.20.0` 이미지, 읽기 전용 `neo4j-graph-data-science-2.6.6.jar` 마운트가 Docker inspect에서 모두 일치해야 한다. 기본 7687 포트, 원격/서비스명 URI, 검증 실패는 접속 전에 `SKIPPED_GDS_ISOLATION`으로 끝나며 대체 구현을 Louvain이라고 부르지 않는다.

```powershell
$env:TD_GDS_TEST_PASSWORD = "<isolated-test-password>"
python -m evaluation.track1 synthetic --gds-uri bolt://127.0.0.1:<isolated-port>
```

## IEEE-CIS 실행 준비

사용자가 공식 원본을 직접 내려받고 대회 규칙에 동의한 후, Git 저장소 밖에 다음처럼 둔다.

```text
D:\ticket-defender-private-data\ieee-cis\train_transaction.csv
D:\ticket-defender-private-data\ieee-cis\train_identity.csv
```

기본 작은 실행은 최대 5,000개의 거래 행만 읽고 `TransactionID`로 identity를 LEFT JOIN한다. `TransactionDT` 순으로 70/15/15를 나누며 마지막 15% test에서만 최종 기준선을 측정한다. `card*`, `addr*`, `DeviceType`/`DeviceInfo`는 대리 연결 속성이고, 실제 IP가 없으므로 IP는 null이다. `isFraud`는 지표 계산에만 쓰며 토큰이나 그래프 입력에 포함하지 않는다.

```powershell
python -m evaluation.track1 ieee --data-dir D:\ticket-defender-private-data\ieee-cis --max-rows 5000
```

전체 실행은 자동으로 하지 않으며, 다음처럼 명시적으로만 허용한다.

```powershell
python -m evaluation.track1 ieee --data-dir D:\ticket-defender-private-data\ieee-cis --full
```

두 CSV가 없으면 실행은 성공 수치를 만들지 않고 `PENDING_DATASET` JSON/CSV/Markdown 집계 결과만 남긴다.

## 결과물과 논문 표

각 실행은 코드 SHA, Python/플랫폼, 실행 시각, 상태를 포함하는 집계 JSON 및 CSV와 논문 4·5장에 붙일 수 있는 Markdown 비교표를 남긴다. 열은 데이터셋·기준선·상태·Precision@1%·Recall@5%·Lift@1%·Average Precision·후보 커버리지·ARI·NMI다. 원본 행, 대리 속성, HMAC 키, 원본 정답은 결과물에 포함하지 않는다.

## exp2 및 exp3 동결과 채점

평가 결과 입력은 저장소 밖의 `td-exp3-evaluation-result-v2` JSON이며 규칙은 `docs/preregistration/score-v3-exp3-supplement-1.md`(태그 `exp3-prereg-supplement-1`)를 따른다. 한 평가 세트의 다섯 파일은 `evaluationId`, `sourceInputSha256`, `scopeSha256`, `analysisAsOf`(세트 공통 `T_asOf`), Backend와 Data 커밋, GDS 버전이 같아야 한다. 모델 슬롯마다 `featureStage`(`V2`, `EXP2`, `E1`, `E1_E2`, `E1_E2_E3`), scoreVersion, projectionVersion, 등급 임계값(v2 0.6/0.3, 나머지 0.40/0.20)이 보충 사전등록 1절 표와 같아야 한다. 각 파일은 공통 원본(`sourceInput`), 분석 범위(`scope`), 모델별 변환 입력(`modelInput`), 실행 설정(`executionConfig`) 문서와 그 canonical SHA-256을 함께 담는다. `algorithmStatus`는 실제 GDS 실행(`EXECUTED:gds-*`)만 허용하며 proxy 결과는 거부한다. v1 파일은 개발 기록으로만 남고 동결할 수 없다.

결과 파일은 `evaluation.track1.result_export`로 만든다. 이 계층은 DB에 접속하지 않고, 운영자가 격리 검증 DB를 읽기 전용으로 조회한 run 값과 원본 파일 정보만 받는다. 원본 파일은 제품 가져오기 기록(선언 해시, 바이트 수, 수락 행 수, 회차 코드)과 하나씩 일치해야 하고, 다공연 run의 원장 범위, 분석 기간, 실제 사용한 `analysisAsOf`는 세트 범위와 같아야 한다. v2는 선택 원장 버전마다 완료 bulk job 하나와 그 artifact SHA-256이 필요하며, 분석 기간 밖 ACTIVE 구매가 있으면 거부한다. 파일은 저장소 밖 새 경로에만 쓰고(덮어쓰기 거절) 쓴 뒤 `_read_result`로 다시 검증한다. `verify_result_matches_source`는 같은 source를 다시 읽어 만든 결과와 파일 내용을 비교해 바꿔치기한 파일을 거절한다. exp3 E2 단계의 `candidateLinks`는 Spring이 재검증해 저장한 링크만 쓰며, E2가 없는 단계는 링크를 가질 수 없다.

```powershell
python -m evaluation.track1 compare-exp3 freeze `
  --evaluation-id 11111111-1111-4111-8111-111111111111 `
  --round 1 `
  --v2 D:\ticket-defender-private-results\v2.json `
  --exp2 D:\ticket-defender-private-results\exp2.json `
  --exp3-e1 D:\ticket-defender-private-results\exp3-e1.json `
  --exp3-e1-e2 D:\ticket-defender-private-results\exp3-e1-e2.json `
  --exp3 D:\ticket-defender-private-results\exp3.json `
  --h2-exp2 SBX-EVT-A=D:\ticket-defender-private-results\h2-exp2-A.json `
  --h2-exp2 SBX-EVT-B=D:\ticket-defender-private-results\h2-exp2-B.json `
  --output-dir D:\ticket-defender-private-results\frozen
```

`freeze`는 다섯 모델 결과를 모두 받아야 실행된다. 평가 세트가 공연 둘 이상을 포함하면 공연마다 그 공연 회차만 범위로 한 독립 exp2 결과(`--h2-exp2 공연코드=경로`)가 모두 있어야 하며, 원본 부분집합, 부분 범위, 분석 기간, `T_asOf`, 실행 버전을 검증한다. 공연이 하나면 H2 추가 입력을 받지 않는다. manifest에는 각 결과 파일의 SHA-256과 바이트 수를 기록하고 자기 해시는 넣지 않는다. 명령이 출력하는 `freeze manifest sha256`은 정답 개봉 전에 저장소와 결과 폴더 밖의 실험 기록(진행자 보관)에 적는다. 두 평가 회차에 각각 다른 UUID로 `--round 1`, `--round 2`를 한 번씩 실행한다. 이 명령은 정답이나 대응표 경로를 받지 않으며, 같은 동결 디렉터리는 덮어쓰지 않는다.

채점 전용 정답 파일은 `{"accountRoles":{"평가계정":"SCALPER_G1 또는 NORMAL_F1 또는 미확정 역할"}}` 형식이다. `NORMAL_*` 값은 정상 집단 ID를 겸한다. 대응표는 `{"candidateToTruthAccount":{"후보의 가명 참조":"평가계정"}}` 형식이며, 두 파일 모두 저장소 밖에 보관한다.

```powershell
python -m evaluation.track1 compare-exp3 score `
  --freeze-dir D:\ticket-defender-private-results\frozen `
  --expected-freeze-sha256 <회차1 manifest SHA-256> <회차2 manifest SHA-256> `
  --truth D:\ticket-defender-private-results\sealed-truth.json `
  --account-map D:\ticket-defender-private-results\sealed-account-map.json `
  --output-dir D:\ticket-defender-private-results\scored
```

`score`는 외부 실험 기록에서 가져온 두 manifest SHA-256과 실제 manifest 파일 해시, 그 안의 모든 결과 파일 해시를 먼저 확인한다. 하나라도 다르거나 없으면 정답과 대응표를 열기 전에 종료한다. 검증이 끝난 뒤에만 정답과 대응표를 열고 회차별 JSON 및 Markdown 결과를 출력한다. 집단 매칭은 IoU 0.5 이상, 정답 집단 재현율 0.8 이상, 최대 cardinality 1대1 규칙을 사용한다. `groupPrecision@3/5/10`, 집단 재현율, 전체 HIGH 후보의 정상 집단 노출과 정상 계정 수, 고유 검토 계정 수, 매칭 집단당 조사 비용, 매칭된 집단별 최초 발견 순위와 누적 검토 계정 수를 출력한다. `exp2`, `+E1`, `+E1+E2`, `+E1+E2+E3` 비교를 같은 지표로 보고한다. H2는 기존 후보 단위 precision@5로 공연마다 판정하며(공연이 둘 이상이면 공연별 결과를 각각 보고), 다공연 통합 목록의 precision@5는 `h2CombinedPrecisionAt5Auxiliary` 보조 값으로만 보고한다. H8은 서로 다른 공연에 걸친 정답 계정 쌍만 받으며 같은 공연의 다른 회차 쌍이 있으면 정답 입력 오류로 멈춘다. H1은 필요한 역할 집단이 정답에 있을 때만 계산한다. H9는 두 모델의 정상 집단 HIGH 노출 차이로 판정하며, 두 모델의 집단 검출 차이는 정확 McNemar 대응표와 양측 p값을 함께 기록한다. 등록된 시나리오 입력이 없는 가설은 거짓 판정 대신 `NOT_ASSESSABLE`과 누락 조건을 보고한다. 미제공 대응은 무시하지 않고 가명 해시를 내부 미확정 계정으로 계산에 포함하며, 출력에는 계정 식별자를 내보내지 않는다.

### 등록 시나리오 입력 계약

채점 전용 정답 JSON은 기존 `accountRoles` 외에 선택적 `scenarioInputs` 객체를 둘 수 있다. `scenarioInputs`는 양쪽 회차의 다섯 모델 결과가 모두 동결되고 manifest와 결과 파일 해시가 확인된 뒤에만 읽는다. 가설 입력을 만들지 않았거나 필요한 역할, 가명 대응, 시나리오 결과가 실제로 없으면 해당 가설은 `NOT_ASSESSABLE`로 남긴다. 제공된 입력이 사전등록 조건과 다르면 조건을 바꾸거나 유사 시나리오로 대체하지 않고 입력 오류로 종료한다.

```json
{
  "accountRoles": {
    "eval-account-a": "SCALPER_G1",
    "eval-account-b": "NORMAL_F1"
  },
  "scenarioInputs": {
    "H3": {
      "scenarioId": "day3-performance-b",
      "performanceId": "performance-b",
      "day": 3,
      "performanceName": "B",
      "roleSwap": ["P1", "P3"],
      "newBrowserProfile": true
    },
    "H4": {
      "scenarioId": "home-one-hour",
      "accountIds": ["eval-account-b"],
      "sameHomeIp": true,
      "minutesAfterSaleOpen": 60,
      "separateBookings": true
    },
    "H5": {
      "network": "LTE",
      "participants": [
        {"participantId": "participant-a", "accountId": "eval-account-a", "ipTokenHash": "synthetic-token-hash-a"}
      ]
    },
    "H6": {
      "scenarioId": "shared-wifi",
      "normalAccountIds": ["eval-account-b"],
      "sharedWifi": true
    },
    "H7": {
      "groups": [
        {"accountIds": ["eval-account-a", "eval-account-b"], "concentratedScenarioId": "concentrated", "dispersedScenarioId": "dispersed"}
      ]
    },
    "H8": {
      "accountPairs": [
        {"leftAccountId": "eval-account-a", "rightAccountId": "eval-account-b", "leftPerformanceId": "performance-a", "rightPerformanceId": "performance-b"}
      ]
    },
    "H10": {
      "scenarioId": "cancel-rebook",
      "accountPairs": [{"cancelAccountId": "eval-account-a", "rebookAccountId": "eval-account-b"}]
    },
    "H11": {
      "scenarioId": "ip-boundary",
      "groups": [["eval-account-a", "eval-account-b"]]
    }
  }
}
```

시나리오 태그(`scenarioId`, `completedScenarioIds`)가 전혀 없는 결과는 평가 세트 전체를 분석한 동결 run 하나로 보며, 세트 분석의 후보를 대상으로 정의된 H3(등록 공연 회차로 다시 거름), H4, H6, H10, H11은 그 run의 전체 후보로 판정한다. 집중과 분산 두 조건의 서로 다른 결과를 비교하는 H7은 세트 run 하나로 대체하지 않으며, 조건별 태그 결과가 없으면 `NOT_ASSESSABLE`이다. H5는 후보가 아니라 등록된 참가자별 IP 시간창 토큰 배정을 입력으로 쓴다. 정답 하나로 두 세트를 채점하므로 시나리오 입력에 선택값 `eventCode`(사전 계획에서 그 시나리오가 일어나는 예매처 공연 코드)를 적으면, 그 공연이 범위에 없는 세트에서는 `NOT_ASSESSABLE`(시나리오 공연이 세트 밖)로 남긴다. 결과 파일은 `completedScenarioIds` 배열에 실제 실행을 완료한 시나리오 ID를 기록할 수 있다. 후보가 0개여도 완료된 빈 결과와 입력/실행 누락을 구분하는 데 사용한다. 시나리오별 후보에는 `scenarioId`를, 교차 공연 후보에는 `performanceIds`를 기록한다. H8의 직접 연결에는 후보 ID 쌍과 `signalType=RESOURCE_CONTINUITY`를 포함한 `candidateLinks`를 사용한다. H12에는 모든 원본 후보 ID를 정확히 한 번씩 포함하는 `candidateFamilies`를 내보낸다. 가족 점수는 구성 후보 점수의 최댓값이며 가족의 순위는 점수 내림차순, 가명 계정 집합 오름차순이다.

각 회차의 `v2`, `exp2`, `exp3_e1`, `exp3_e1_e2`, `exp3` 결과는 같은 합성 입력과 범위에서 해당 기능 단계를 실제 실행해 개별 파일로 내보낸 뒤 `freeze`에 전달한다. 현재 `compare-exp3` CLI는 제품 분석을 실행하지 않고 제공된 결과 파일을 검증, 동결 및 채점한다. 평가용 자료를 합성 리허설 입력으로 바꾸거나 리허설 지표를 사전등록 판정으로 사용하지 않는다.
