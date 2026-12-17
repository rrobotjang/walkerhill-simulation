# 워커힐 SC-01~03 vs 그랜드 하얏트 RevPAR 리포트

> generated: 2026-12-16 12:52:55
> status: PROCEED_TO_HILLINK | drift: 3.47% | personas: 10

## 1. Executive Summary

검증된 10명 중 5명이 워커힐 예약을 선택해 최종 전환율은 50.0%입니다.
총 예상 지출은 7,100,000원이며, 최종 액션 분포는 워커힐 예약 5명, 하얏트 예약 5명입니다.

## 2. 클러스터 핵심지표

| Cluster | Weight | Conv. | ADR (KRW) | RevPAR (KRW) | F&B |
|---|---:|---:|---:|---:|---|
| CLUSTER_1_FAMILY | 0.42 | 0.50 | 707,500 | 353,750 | THE_BUFFET |
| CLUSTER_2_COUPLE_TREND | 0.37 | 0.25 | 707,500 | 176,875 | LE_PASSAGE_TOGO |
| CLUSTER_3_VIP_PRIVATE | 0.22 | 1.00 | 720,000 | 720,000 | REBAR_LOUNGE |

## 3. 페르소나 최종 판정

| Persona | Cluster | Final action | Spend (KRW) | WTP (KRW) | Confidence | Reflection |
|---|---|---|---:|---:|---:|---|
| P-01 | CLUSTER_3_VIP_PRIVATE | 워커힐 예약 | 720,000 | Unlimited | 0.68 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_WALKERHILL |
| P-02 | CLUSTER_2_COUPLE_TREND | 하얏트 예약 | 780,000 | Unlimited | 0.58 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_HYATT |
| P-03 | CLUSTER_1_FAMILY | 워커힐 예약 | 620,000 | Unlimited | 0.71 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_WALKERHILL |
| P-04 | CLUSTER_1_FAMILY | 워커힐 예약 | 650,000 | Unlimited | 0.66 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_WALKERHILL |
| P-05 | CLUSTER_1_FAMILY | 하얏트 예약 | 780,000 | Unlimited | 0.63 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_HYATT |
| P-06 | CLUSTER_2_COUPLE_TREND | 워커힐 예약 | 620,000 | Unlimited | 0.54 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_WALKERHILL |
| P-07 | CLUSTER_1_FAMILY | 하얏트 예약 | 780,000 | Unlimited | 0.72 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_HYATT |
| P-08 | CLUSTER_2_COUPLE_TREND | 하얏트 예약 | 650,000 | Unlimited | 0.58 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_HYATT |
| P-09 | CLUSTER_2_COUPLE_TREND | 하얏트 예약 | 780,000 | Unlimited | 0.63 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_HYATT |
| P-10 | CLUSTER_3_VIP_PRIVATE | 워커힐 예약 | 720,000 | Unlimited | 0.71 | deterministic treatment merge; control=ACTION_BOOK_HYATT; treatment=ACTION_BOOK_WALKERHILL |

## 4. 대조군/실험군 원천 로그

| Arm | Personas | Walkerhill | Hyatt | F&B | Churn | Spend (KRW) |
|---|---:|---:|---:|---:|---:|---:|
| Control (GHS) | 10 | 0 | 10 | 0 | 0 | 7,800,000 |
| Treatment (WH) | 10 | 5 | 5 | 0 | 0 | 7,100,000 |

## 5. 핵심 인사이트

- 전환율이 가장 높은 클러스터는 CLUSTER_3_VIP_PRIVATE (1.00)입니다.
- RevPAR 기여가 가장 큰 클러스터는 CLUSTER_3_VIP_PRIVATE (720,000원)입니다.
- 모든 페르소나의 WTP가 Unlimited sentinel로 설정되어 상한 기반 가격 제약은 적용되지 않았습니다.

## 6. 데이터 주의사항

- 최종 판정은 대조군/실험군 로그를 Auditor가 1:1로 비교한 결과입니다.
- WTP는 페르소나 마스터의 `financials.max_wtp_krw`로 고정되며, `999999999`는 Unlimited sentinel입니다.
- 시뮬레이터 실행 실패 문자열이 입력에 포함된 경우 Auditor 판정은 신뢰할 수 없습니다.

## 7. 결론

가격 상한과 클러스터별 전환율을 함께 관리하고, F&B 투고 수요와 VIP 프라이빗 라운지 수요를 분리해 운영하는 것이 핵심입니다.
