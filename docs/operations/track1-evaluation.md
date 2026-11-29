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

평가 결과 입력은 저장소 밖의 `td-exp3-evaluation-result-v1` JSON이다. 한 회차의 다섯 파일은 `evaluationId`, `inputSha256`, `scopeSha256`가 같아야 하며 모델은 `v2`, `exp2`, `exp3_e1`, `exp3_e1_e2`, `exp3`다. 각 모델 결과는 `analysisStatus=COMPLETED`, score/projection version, 제품 커밋, `algorithmStatus`, 점수, 등급 및 가명 계정 목록을 포함한다. 계정 참조는 원래 ID나 티켓 참조번호가 아닌 평가용 가명 식별자여야 한다. 중복 후보 ID, 후보 내 중복 계정, 잘못된 등급과 실행 버전은 거부한다.

```powershell
python -m evaluation.track1 compare-exp3 freeze `
  --evaluation-id 11111111-1111-4111-8111-111111111111 `
  --round 1 `
  --v2 D:\ticket-defender-private-results\v2.json `
  --exp2 D:\ticket-defender-private-results\exp2.json `
  --exp3-e1 D:\ticket-defender-private-results\exp3-e1.json `
  --exp3-e1-e2 D:\ticket-defender-private-results\exp3-e1-e2.json `
  --exp3 D:\ticket-defender-private-results\exp3.json `
  --output-dir D:\ticket-defender-private-results\frozen
```

`freeze`는 다섯 모델(`v2`, `exp2`, `exp3_e1`, `exp3_e1_e2`, `exp3`) 결과 파일을 모두 받아야 실행되며, 다섯 파일을 복사하고 파일 및 manifest SHA-256을 기록한다. 한 모델이라도 없으면 동결하지 않는다. 두 평가 회차에 각각 다른 UUID를 사용해 `--round 1`과 `--round 2`를 한 번씩 실행하고 같은 출력 루트에 보관한다. 이 명령은 정답이나 PR 7 대응표 경로를 받지 않으며 두 파일을 열 수 없다. 같은 동결 디렉터리는 덮어쓰지 않는다.

채점 전용 정답 파일은 `{"accountRoles":{"평가계정":"SCALPER_G1 또는 NORMAL_F1 또는 미확정 역할"}}` 형식이다. `NORMAL_*` 값은 정상 집단 ID를 겸한다. 대응표는 `{"candidateToTruthAccount":{"후보의 가명 참조":"평가계정"}}` 형식이며, 두 파일 모두 저장소 밖에 보관한다.

```powershell
python -m evaluation.track1 compare-exp3 score `
  --freeze-dir D:\ticket-defender-private-results\frozen `
  --truth D:\ticket-defender-private-results\sealed-truth.json `
  --account-map D:\ticket-defender-private-results\sealed-account-map.json `
  --output-dir D:\ticket-defender-private-results\scored
```

`score`는 저장소 밖 동결 루트에서 회차 1과 2의 서로 다른 manifest 및 열 결과 파일 해시를 먼저 모두 확인한다. 둘 중 하나라도 없거나 검증에 실패하면 정답과 대응표를 열기 전에 종료한다. 검증이 끝난 뒤에만 정답과 대응표를 열고 회차별 JSON 및 Markdown 결과를 출력한다. 집단 매칭은 IoU 0.5 이상, 정답 집단 재현율 0.8 이상, 최대 cardinality 1대1 규칙을 사용한다. `groupPrecision@3/5/10`, 집단 재현율, 전체 HIGH 후보의 정상 집단 노출과 정상 계정 수, 고유 검토 계정 수, 매칭 집단당 조사 비용, 매칭된 집단별 최초 발견 순위와 누적 검토 계정 수를 출력한다. `exp2`, `+E1`, `+E1+E2`, `+E1+E2+E3` 비교를 같은 지표로 보고한다. 기존 후보 단위 precision@5는 H2 판정에 별도로 사용하고, precision@20도 집단 지표와 분리해 보존한다. H1은 필요한 역할 집단이 정답에 있을 때만 계산한다. H9는 두 모델의 정상 집단 HIGH 노출 차이로 판정하며, 두 모델의 집단 검출 차이는 정확 McNemar 대응표와 양측 p값을 함께 기록한다. 등록된 시나리오 입력이 없는 가설은 거짓 판정 대신 `NOT_ASSESSABLE`과 누락 조건을 보고한다. 미제공 대응은 무시하지 않고 가명 해시를 내부 미확정 계정으로 계산에 포함하며, 출력에는 계정 식별자를 내보내지 않는다.

동결 및 채점 기능의 개발 검사는 저장소 밖 임시 폴더와 합성 계정만 사용한다. 평가용 파일을 개발 검사나 설계 조정에 쓰지 않는다.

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

결과 파일은 `completedScenarioIds` 배열에 실제 실행을 완료한 시나리오 ID를 기록할 수 있다. 후보가 0개여도 완료된 빈 결과와 입력/실행 누락을 구분하는 데 사용한다. 시나리오별 후보에는 `scenarioId`를, 교차 공연 후보에는 `performanceIds`를 기록한다. H8의 직접 연결에는 후보 ID 쌍과 `signalType=RESOURCE_CONTINUITY`를 포함한 `candidateLinks`를 사용한다. H12에는 모든 원본 후보 ID를 정확히 한 번씩 포함하는 `candidateFamilies`를 내보낸다. 가족 점수는 구성 후보 점수의 최댓값이며 가족의 순위는 점수 내림차순, 가명 계정 집합 오름차순이다.

각 회차의 `v2`, `exp2`, `exp3_e1`, `exp3_e1_e2`, `exp3` 결과는 같은 합성 입력과 범위에서 해당 기능 단계를 실제 실행해 개별 파일로 내보낸 뒤 `freeze`에 전달한다. 현재 `compare-exp3` CLI는 제품 분석을 실행하지 않고 제공된 결과 파일을 검증, 동결 및 채점한다. 평가용 자료를 합성 리허설 입력으로 바꾸거나 리허설 지표를 사전등록 판정으로 사용하지 않는다.
