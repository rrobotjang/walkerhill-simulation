# 워커힐 SC-01~03 vs 그랜드 하얏트 RevPAR 리포트

> generated: 2026-12-15 14:07:50
> status: PROCEED_TO_HILLINK | drift: 2.24% | personas: 10

## 1. Executive Summary

검증된 10명 중 9명이 워커힐 예약을 선택해 최종 전환율은 90.0%입니다.
총 예상 지출은 6,690,000원이며, 최종 액션 분포는 워커힐 예약 9명, 하얏트 예약 1명입니다.

## 2. 클러스터 핵심지표

| Cluster | Weight | Conv. | ADR (KRW) | RevPAR (KRW) | F&B |
|---|---:|---:|---:|---:|---|
| CLUSTER_1_FAMILY | 0.42 | 1.00 | 620,000 | 620,000 | THE_BUFFET |
| CLUSTER_2_COUPLE_TREND | 0.29 | 0.67 | 640,000 | 426,667 | LE_PASSAGE_TOGO |
| CLUSTER_3_VIP_PRIVATE | 0.29 | 1.00 | 706,000 | 706,000 | REBAR_LOUNGE |

## 3. 페르소나 최종 판정

| Persona | Cluster | Final action | Spend (KRW) | WTP (KRW) | Confidence | Reflection |
|---|---|---|---:|---:|---:|---|
| P-01 | CLUSTER_1_FAMILY | 워커힐 예약 | 620,000 | Unlimited | 0.85 | 3A selected Walkerhill due to crowding penalty (-1.1). 3B switched to Hyatt based on 'Winter on Ice' |
| P-02 | CLUSTER_2_COUPLE_TREND | 워커힐 예약 | 620,000 | Unlimited | 0.85 | Both 3A and 3B consistently select Walkerhill due to strong venue affinity (Pizza Hill) and crowding |
| P-03 | CLUSTER_1_FAMILY | 워커힐 예약 | 620,000 | Unlimited | 0.90 | Both 3A and 3B consistently select Walkerhill based on 'THE_BUFFET' affinity. Action is validated. |
| P-04 | CLUSTER_2_COUPLE_TREND | 하얏트 예약 | 650,000 | Unlimited | 0.85 | Both 3A and 3B consistently select Hyatt due to the symbolic value of 'Winter on Ice' for the Couple |
| P-05 | CLUSTER_3_VIP_PRIVATE | 워커힐 예약 | 650,000 | Unlimited | 0.95 | Both 3A and 3B consistently select Walkerhill due to high crowding penalty (-1.6) and nature prefere |
| P-06 | CLUSTER_3_VIP_PRIVATE | 워커힐 예약 | 720,000 | Unlimited | 0.85 | Both 3A and 3B consistently select Walkerhill to avoid Hyatt's congestion and prioritize private lux |
| P-07 | CLUSTER_2_COUPLE_TREND | 워커힐 예약 | 650,000 | Unlimited | 0.85 | Both 3A and 3B consistently select Walkerhill due to SKYARD preference and severe crowding penalty ( |
| P-08 | CLUSTER_3_VIP_PRIVATE | 워커힐 예약 | 720,000 | Unlimited | 0.85 | 3A selected Hyatt based on brand reliability. 3B switched to Walkerhill citing privacy and crowding  |
| P-09 | CLUSTER_3_VIP_PRIVATE | 워커힐 예약 | 720,000 | Unlimited | 0.85 | Both 3A and 3B consistently select Walkerhill due to extreme crowding penalty (-2.5). Action is vali |
| P-10 | CLUSTER_3_VIP_PRIVATE | 워커힐 예약 | 720,000 | Unlimited | 0.85 | Both 3A and 3B consistently select Walkerhill due to extreme crowding penalty (-2.5). Action is vali |

## 4. 대조군/실험군 원천 로그

| Arm | Personas | Walkerhill | Hyatt | F&B | Churn | Spend (KRW) |
|---|---:|---:|---:|---:|---:|---:|
| Control (GHS) | 10 | 8 | 2 | 0 | 0 | 6,800,000 |
| Treatment (WH) | 10 | 8 | 2 | 0 | 0 | 6,720,000 |

## 5. 핵심 인사이트

- 전환율이 가장 높은 클러스터는 CLUSTER_1_FAMILY (1.00)입니다.
- RevPAR 기여가 가장 큰 클러스터는 CLUSTER_3_VIP_PRIVATE (706,000원)입니다.
- 모든 페르소나의 WTP가 Unlimited sentinel로 설정되어 상한 기반 가격 제약은 적용되지 않았습니다.

## 6. 데이터 주의사항

- 최종 판정은 대조군/실험군 로그를 Auditor가 1:1로 비교한 결과입니다.
- WTP는 페르소나 마스터의 `financials.max_wtp_krw`로 고정되며, `999999999`는 Unlimited sentinel입니다.
- 시뮬레이터 실행 실패 문자열이 입력에 포함된 경우 Auditor 판정은 신뢰할 수 없습니다.

## 7. 결론

가격 상한과 클러스터별 전환율을 함께 관리하고, F&B 투고 수요와 VIP 프라이빗 라운지 수요를 분리해 운영하는 것이 핵심입니다.

