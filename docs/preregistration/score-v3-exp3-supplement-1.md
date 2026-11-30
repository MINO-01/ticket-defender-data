# score-v3-exp3 보충 사전등록 1

상태: 사용자 승인(2026-11-30). 이 문서가 병합된 커밋을 태그 `exp3-prereg-supplement-1`로 고정한다. 기존 태그 `exp2-frozen`, `exp3-prereg`는 옮기지 않는다.

이 문서는 `score-v2-exp2.md`와 `score-v3-exp3.md`의 본문, 회귀 오라클 11개와 exp3 손계산 오라클, 가중치, k, H, 임계값, E1 Δ 90초와 r, E2 Q 0.95와 두 유형 조건, E2 사용 기간, E3 창, H1-H12 문장과 판정 규칙, 지표 정의를 바꾸지 않는다. 기존 문서로 유일하게 정해지지 않던 실행 규칙과 결과 계약, 기존 정의와 구현의 불일치 수정만 다룬다. 평가 자료를 보거나 쓰지 않고 작성했고, 개발 리허설 결과를 규칙 선택에 쓰지 않았다.

## 1. 다섯 모델과 기능 단계 (S2, S3, S4, S5, S6, S7, S8)

| 모델 슬롯 | featureStage | scoreVersion | projectionVersion | E1 | E2 | IP 창 | Q 규칙 | 등급 HIGH/MEDIUM |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| v2 | `V2` | `score-v2-exp1` | `projection-v2.1-account-relative-hub` | 없음 | 없음 | v2 | v2 | 0.6 / 0.3 |
| exp2 | `EXP2` | `score-v2-exp2-multi-performance-recurrence` | `projection-v2.2-exp2-ipwindow-softhub` | 없음 | 없음 | 600초, 오프셋 0초, `purchased_at` | exp2 | 0.40 / 0.20 |
| exp3_e1 | `E1` | `score-v3-exp3-continuity` | `projection-v3-exp3-e1-ipwindow-purchase-0offset` | 적용 | 없음(P2 공집합) | exp2와 같음 | exp3 검증 수량 Q | 0.40 / 0.20 |
| exp3_e1_e2 | `E1_E2` | `score-v3-exp3-continuity` | `projection-v3-exp3-e1-e2-ipwindow-purchase-0offset` | 적용 | 적용 | exp2와 같음 | exp3 검증 수량 Q | 0.40 / 0.20 |
| exp3 | `E1_E2_E3` | `score-v3-exp3-continuity` | `projection-v3-exp3-continuity-ipwindow-2offset`(기존) | 적용 | 적용 | E3(0/300초, `reserved_at`) | exp3 검증 수량 Q | 0.40 / 0.20 |

- S2: v2 등급은 자체 기준 0.6/0.3을 유지하고, 결과 계약은 위 표의 모델별 임계값으로 등급을 검증한다. v2 등급은 H9에 쓰이지 않는다.
- S3: exp3 계열 세 모델은 모두 `score-v3-exp3.md`의 검증 수량 Q 규칙을 쓴다. 근거가 불완전하면 Q=0.5와 사유를 표시한다.
- S4: 두 중간 모델의 IP 신호는 exp2와 같은 600초, 오프셋 0초, 구매 시각 창이다. E3(두 창, 예약 시각)는 exp3에만 적용한다.
- S5: E1을 적용하는 세 모델 모두 유효 E1 edge 하나로 단일 회차 후보를 허용한다(기존 E1 정의).
- S6: E2는 `score-v3-exp3.md` 규칙 그대로다. 동일한 `(tenant, sourceSystem)` 경계 안에서 서로 다른 event(공연)의 후보 사이에 실제 공유 자원이 확인될 때만 직접 관계를 만든다. 허브 제외, 사용 기간(기기는 사전등록의 관측 기준 최대 3개월이며 승인된 구현과 Data API 계약은 분석 기준 시각 이전 90일로 판정한다. 환불 계좌는 예매처가 확인한 허용 보유기간), endpoint별 자격, 직접 연결, 비전이, 후보 병합 금지를 유지한다. `E1` 단계에는 E2 링크와 `RESOURCE_CONTINUITY`가 있으면 안 된다.
- S7: 기능 단계는 슬롯 이름이 아니라 run, artifact manifest, 결과 파일의 `featureStage`와 위 표의 `projectionVersion`으로 증명한다. 세 값(슬롯, featureStage, projectionVersion)이 위 표와 다르면 export, freeze, score가 거절한다. 단계 실행은 같은 원장 범위에서 모델마다 독립 run으로 실제 GDS를 실행한 결과만 인정한다. 다른 모델 결과의 복사나 신호 사후 제거는 인정하지 않는다.
- S7 운영 경계: 제품 기본 단계는 `E1_E2_E3`다. `E1`, `E1_E2`는 격리 평가 환경 설정이 켜진 경우에만 요청할 수 있다.
- S8: HIGH_QUANTITY는 exp3 계열 표시 전용이며 점수와 지표에 쓰지 않는다.

## 2. R3 정의의 정확한 적용과 E2 판정 대상 (S11)

새 규칙이 아니라 `score-v3-exp3.md` 정의를 구현에 정확히 적용한다.

- `P0(C)`: 선택 범위 안에서 후보 구성원 중 한 명 이상이 분석 기간 안의 검증된 ACTIVE 티켓을 가진 고유 `PerformanceScope`. 모든 exp3 계열 후보에 적용한다. E2 링크가 없는 후보도 같다. 취소 전용 기록은 넣지 않는다.
- `P2(C)`: `C`의 endpoint가 자격을 통과한 직접 E2 이웃의 `P0` 합집합. `E1` 단계는 항상 공집합이다.
- `R3 = 0`(`P0` 공집합), 그 외 `min((|P0 union P2| - 1) / 3, 1)`.
- Data는 모든 exp3 계열 후보의 `P0`를 결과에 보내고, Spring은 고정 원장으로 `P0`와 `R3`를 재검증한다.
- E2 판정 대상은 사전등록대로 S6 조건을 만족하는 모든 후보쌍이다. 구현에 있던 사전등록 밖 제한(관계 행 2개 이상인 후보만 판정)은 제거한다.
- exp2의 R과 결과, exp2 회귀 오라클 11개, exp3 손계산 오라클은 바뀌지 않아야 하며 회귀 테스트로 확인한다.
- 이 수정으로 바뀌는 exp3 점수는 기존 정의와 구현의 불일치에서 온 것에 한한다. 변경 전후가 다른 후보를 개발 자료에서 원인과 함께 기록한다.

## 3. 분석 기준 시각 (analysisAsOf)

- `analysisAsOf`는 E2 근거 판정에 쓰인다. 기기 사용 기간(구현상 기준 시각 이전 90일), 환불 계좌 보유기간 정책의 효력과 보유일, 기준 시각 이후 관측의 입력 거절이 이 값에 따른다. Q(원장 기준 시각 사용), E1, E3, v2 점수에는 쓰이지 않는다.
- 평가 세트마다 공통 기준 시각 `T_asOf` 하나를 분석 전에 정해 기록한다. 기본값은 그 세트의 `analysisEndAt`이다.
- 다공연 모델의 run(exp2, exp3_e1, exp3_e1_e2, exp3, 5절의 공연별 exp2)은 모두 같은 `T_asOf`로 실행한다. 제품은 격리 평가 환경에서만 요청의 기준 시각을 받으며 `analysisEndAt <= T_asOf <= 요청 시각`을 검증한다. 그 밖의 환경은 기존처럼 요청 시각을 쓴다.
- run은 실제 사용한 `analysisAsOf`를 기록하고, export는 이 값이 세트의 `T_asOf`와 같은지 확인한다. 다르면 그 모델은 BLOCKED다.
- v2는 기준 시각을 쓰지 않는다. v2 결과의 실행 기록에는 `analysisAsOfUsage: NOT_USED`와 `analysisAsOf: null`을 남긴다. 이 기록은 4절 범위 해시에 들어가는 세트 공통 `T_asOf`와 별개다.

## 4. 해시와 동일 원본, 범위 계약 (S9, S10)

### 4.1 공통 형식

- 해시: 소문자 SHA-256 16진수 64자.
- canonical JSON: UTF-8 바이트, 객체 키 오름차순, 구분자 `,`와 `:`만, 공백과 끝 줄바꿈 없음, 비ASCII 문자 그대로, 정수는 정수로 쓰고 실수는 해시 입력에 넣지 않는다. Python `json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`와 같다.
- 배열 정렬: 각 해시 정의가 정한 키 튜플을 문자열 유니코드 코드 포인트 오름차순으로 정렬한다.
- 시각: UTC, 마이크로초 6자리, `YYYY-MM-DDTHH:MM:SS.ffffffZ`. 반올림하거나 자르지 않는다.
- 파일 이름과 로컬 경로는 해시에 넣지 않는다.

### 4.2 다섯 해시

| 해시 | 정의 | 출처 검증 | 같아야 하는 범위 |
| --- | --- | --- | --- |
| `sourceInputSha256` | `{"schema":"td-eval-source-input-v1","files":[{"sha256","bytes","rows","supplierScopes":[[예매처 공연 코드, 회차 코드],...]}]}`. `files`는 `sha256`, `supplierScopes`는 코드 튜플 오름차순 | 각 파일 SHA-256, 바이트 수, 행 수, 회차 코드가 제품 가져오기 기록(선언 해시, 수락 행 수, 공급자 회차)과 같아야 한다. 같은 파일 해시가 두 번 나오거나 같은 회차 코드가 두 파일에 나오면 거절한다 | 한 평가 세트의 다섯 모델 |
| `scopeSha256` | `{"schema":"td-eval-scope-v2","supplierNamespace","analysisStartAt","analysisEndAt","analysisAsOf"(세트 공통 T_asOf),"ledgerScopes":[{"eventId","performanceId","ledgerVersionId","sourceBatchId","sourceFileSha256","sourceEventCode","sourcePerformanceCode"}]}`. `ledgerScopes`는 `(performanceId, ledgerVersionId)` 오름차순 | 각 원장 버전은 공개된 버전이어야 하고, `sourceInputSha256`의 파일 하나와 회차 코드 하나에 대응해야 한다. 다공연 run의 고정 범위, 기간, 기준 시각이 정의와 같아야 한다. v2는 회차마다 완료 bulk job 하나가 같은 원장 버전을 처리했고, 선택 원장 버전의 ACTIVE 구매가 모두 분석 기간 안이어야 한다 | 한 평가 세트의 다섯 모델 |
| `modelInputSha256` | 다공연 모델: `{"artifactSha256","quantitySidecarSha256"(없으면 null)}`. v2: `{"bulkJobArtifacts":[{"ledgerVersionId","artifactSha256"}]}`(ledgerVersionId 오름차순) | 제품 run, bulk job 기록에서 읽는다. 값이 없으면 만들지 않고 그 모델을 BLOCKED로 둔다 | 모델별 기록(모델 사이 비교 대상 아님) |
| `executionConfigSha256` | `{"model","featureStage","scoreVersion","projectionVersion","algorithmVersion","backendCommit","dataCommit","backendArtifactSha256","analysisAsOf"(v2는 null),"analysisAsOfUsage"("USED" 또는 "NOT_USED"),"jvmTimeZone":"UTC","bandThresholds":[HIGH, MEDIUM](문자열, 예 "0.40")}` | 제품 run과 실행 기록 | 모델별 기록. `backendCommit`, `dataCommit`, `algorithmVersion`은 한 평가 세트의 모든 결과가 같아야 한다 |
| `resultFileSha256` | export 결과 파일 바이트의 SHA-256 | 4.3 | freeze manifest |

### 4.3 결과 계약과 동결 기록

- 결과 계약은 `td-exp3-evaluation-result-v2`다. 4.2의 앞 네 해시, `featureStage`, `sourceIds`, `bandThresholds`, `analysisAsOf`, `analysisAsOfUsage`를 필수로 한다. v1 파일은 개발 기록으로만 읽고 공식 freeze에는 쓰지 않는다.
- freeze는 세트의 모든 결과 파일(다섯 모델과 5절의 공연별 H2 exp2 결과)이 같은 `sourceInputSha256`(공연별 결과는 4.4의 부분 원본 규칙), 같은 공통 커밋과 GDS 버전을 갖고, 슬롯, featureStage, projectionVersion이 1절 표와 같을 때만 실행한다. 필요한 결과가 하나라도 없거나 BLOCKED거나 해시가 맞지 않으면 그 세트는 동결하지 않는다.
- freeze manifest 안에는 각 결과 파일의 `resultFileSha256`과 바이트 수를 기록한다. manifest 자기 자신의 해시는 manifest 안에 넣지 않는다.
- manifest 파일 바이트의 SHA-256은 정답 개봉 전에 분석 담당자가 저장소와 결과 폴더 밖의 실험 기록(진행자 보관)에 적는다.
- score는 진행자가 따로 전달한 두 세트의 manifest SHA-256을 입력으로 받아, 결과 폴더의 manifest 파일 해시와 그 안의 모든 결과 파일 해시가 일치할 때만 정답과 대응표를 연다. 일치하지 않으면 정답을 열지 않고 멈춘다.

### 4.4 공연별 H2 exp2 결과의 검증

- 공연별 exp2 결과는 그 공연의 선택 회차만 범위로 한 독립 exp2 run이다. 결과 파일에는 대상 공연(예매처 공연 코드)을 기록한다.
- 원본: 그 공연 회차를 담은 원본 파일만으로 계산한 `sourceInputSha256`을 쓰며, 이 파일들은 세트 전체 원본의 부분집합이어야 한다.
- 범위: `ledgerScopes`는 세트 범위 중 그 공연 회차와 정확히 같아야 하고, 분석 기간과 `T_asOf`는 세트와 같아야 한다.
- 실행 버전과 GDS 버전은 세트의 다른 결과와 같아야 한다. 결과 파일 해시는 같은 freeze manifest에 기록한다.

## 5. H2 계산 범위 (S13, 기존 정의의 적용 범위 명확화)

- H2 정의(같은 공연 데이터에서 exp2의 기존 후보 단위 `precision@5`가 v2보다 높다)와 지표는 바꾸지 않는다. `groupPrecision@5`로 대체하지 않는다.
- 같은 공연 데이터는 한 공연(예매처 공연 코드 하나)에 속한 선택 회차 전체다. v2는 그 회차들의 v2 후보를 S1 규칙으로 통합한 목록, exp2는 같은 회차 범위만으로 실행한 exp2 결과다.
- 평가 세트의 분석 범위가 공연 하나면 다섯 모델 동결 결과로 바로 계산한다.
- 평가 세트가 여러 공연을 포함하면 공연마다 4.4의 공연별 exp2 결과를 동결해 H2 입력으로 쓴다. 다공연 exp2 결과를 사후에 공연별로 잘라 쓰지 않는다. v2는 회차 단위 결과이므로 해당 공연 회차의 후보만 고른다. 공연별 H2를 각각 보고하고 하나로 합치지 않는다.
- 다공연 전체 통합 목록의 precision@5는 보조 지표로 따로 보고하며 H2 판정에 쓰지 않는다.

## 6. H8 평가 조건 (S14, 기존 정의의 적용 조건 명확화)

- H8 정의는 `score-v3-exp3.md` 그대로다. 개발 전에 고정한 합성 계정 교체 사례 중 서로 다른 공연(event)에 걸친 정답 계정 쌍을 분모로 둔다. exp2와 exp3에서 각 쌍이 하나의 후보에 함께 포함되거나 직접 E2 관계(`candidateLinks`)로 연결된 비율을 계산한다. exp3 비율이 높으면 지지, 같거나 낮으면 미지지, 분모가 0이면 판정 불가다.
- 같은 공연의 서로 다른 회차에 걸친 쌍은 분모에 넣지 않는다. 정답 변환 단계에서 쌍의 두 회차가 서로 다른 공연에 속하는지 검증한다.
- 본 평가 세트의 분석 범위는 계정 교체 쌍의 두 공연 회차를 모두 포함해야 한다.
- 정답의 회차 식별자는 정답 변환 단계에서 제품 회차 UUID로 바꾼다. 대응은 제품 가져오기 기록의 예매처 공연 코드와 회차 코드에서만 만든다.
- 등록된 계정 교체 시나리오가 없거나 완료되지 않았거나 대응표가 없으면 H8은 판정 불가다. 개발 리허설 D1, D2는 각각 공연 하나만 포함하고 계정 교체 시나리오가 없어 H8 판정 불가가 정상이다. H8 평가 경로는 기존 E2 합성 자료(공연 A와 B의 교차 연결)로 만든 별도 개발 세트로 검증한다.

## 7. 기능 단계 비교의 해석 한계 (S12 포함)

- exp2 -> exp3_e1: Q 규칙(exp2 경로 -> 검증 수량)과 E1이 함께 바뀐다. 이 차이를 E1만의 효과로 해석하지 않는다.
- exp3_e1_e2 -> exp3: E3는 시간창 수(1 -> 2, 오프셋 0/300초)와 시각 출처(`purchased_at` -> `reserved_at`)를 함께 바꾼다. 둘을 분리해 해석하지 않는다.
- S12: Q만 바꾼 여섯 번째 모델은 만들지 않는다. 계정 집합이 같은 후보에 한해 `S = L x G x (0.5Q + 0.5R)` 산술 분해를 보조 설명으로만 보고하며 가설 판정에 쓰지 않는다.
- 개발 리허설 지표는 본 평가 성능이나 가설 판정으로 쓰지 않는다. 결과가 기대와 달라도 가중치와 임계값을 바꾸지 않는다.

## 8. 정답과 대응표 검증

- 정답 변환은 두 평가 세트의 동결과 manifest 해시의 외부 기록 확인 뒤에만 실행한다.
- 변환기는 모의 예매처 봉인 정답을 compare-exp3 형식(`accountRoles`, 시나리오 입력)으로 바꾼다. 누락, 중복, 충돌하는 역할, 정답에 없는 계정을 가리키는 대응, 하나의 가명이 둘 이상의 계정에 대응하는 경우를 거절한다. 미확정 계정은 기존 사전등록 규칙대로 미확정으로 남긴다.
- 대응표는 Spring 비웹 실행기가 만든 가명 대응만 쓰며 저장소 밖에 둔다.

## 9. 기준선과 v2 후보 목록 (S1)

- 원본 `exp2-frozen` 태그는 그대로 둔다. 실행 차단 결함만 이식한 `exp2-frozen-compat`(점수 파일 변경 0줄)과 최신 제품 exp2가 합성 입력 7종, 후보 12개에서 계정 집합, S(허용 0.001), 등급, 정규화 결과 해시, 범위, 버전, GDS 버전이 모두 같았다.
- 본 평가 exp2 실행 경로는 최신 제품 exp2로 한다. compat 브랜치, 이식 diff와 해시, 동등성 결과 파일을 재현성 증거로 보존하며 main에 병합하지 않는다.
- S1: 선택 회차마다 완료된 v2 bulk job 하나를 쓰고, 2계정 이상 군집을 모두 모아 부록 A.2 순위(S 내림차순, 계정 튜플 오름차순)의 단일 목록으로 만든다.

## 10. 고정과 평가용 코드 버전 순서

1. 이 문서의 병합 커밋을 태그 `exp3-prereg-supplement-1`로 고정한다(기존 태그 이동 금지).
2. 이 문서에 맞춘 구현과 테스트.
3. 구현 PR 병합과 CI 성공.
4. 개발용 합성 세트(D1, D2)와 H8 경로 세트의 최종 합성 리허설. 동결과 manifest 해시의 외부 기록 뒤 합성 정답을 열어 채점한다.
5. 리허설에 실제로 쓴 정확한 커밋에 태그 `eval-final-v1`을 고정한다. 리허설 실행 버전과 고정 버전이 다르면 태그를 만들지 않고 리허설을 다시 한다.
6. 개발 종료. 이후 본 평가는 `eval-final-v1` 버전으로만 실행한다.
