# Canonical persona store — OASIS ↔ 분석 상호 교환 계약

단일 정본: **`personas.canonical.jsonl`** (28줄). MiroFish/OASIS와 통계 분석은
이 파일의 *투영(projection)*이며, 결과는 같은 키로 *되돌려 병합(merge)*한다.
소비자는 정본을 직접 수정하지 않는다.

## 왜 이 구조인가

OASIS가 실제로 읽는 필드는 극히 적다. `oasis.social_agent.agents_generator` 소스에서 확인:

| 플랫폼 | 실제로 읽는 필드 | 방식 |
|---|---|---|
| Twitter | `username`, `description`, `user_char` | `pd.read_csv` 후 컬럼 인덱싱 |
| Reddit | `persona`, `mbti`, `gender`, `age`, `country`, `username`, `bio` | `json.load` 후 **하드 인덱싱** (키 없으면 KeyError) |

즉 Reddit은 키가 반드시 존재해야 하고, Twitter는 3개만 있으면 된다.
정본은 두 요구의 합집합을 만족하도록 잡았다.

## 정본 레코드

```jsonc
{
  "schema_version": "1.0",
  "persona_id": "A01",
  "display_number": "No.0001",
  "oasis": {
    "user_id": 0,                       // OASIS agent_id와 동일, 0..27 순차
    "username": "A01_walkerhill",       // twitter: name= 으로도 쓰임
    "name": "A01",
    "user_char": "소비 성향: …\n근거 원문: …\n방문 요약: …",  // twitter user_profile
    "description": "가족 행사 뒤 비스타에서 1박하며 …",        // twitter description
    "bio": "…",                         // reddit bio (== description)
    "persona": "…",                     // reddit persona (== user_char)
    "age": null, "gender": null, "mbti": null,   // 의도적 미기입
    "country": "KR", "profession": null,
    "interested_topics": [],
    "karma": 3141, "created_at": "2026-11-28"
  },
  "provenance": {
    "tier": "B_원문대조", "team_status": "수정필요",
    "list_line": "…", "signature": "…", "reason": "…",
    "fact_ids": ["A02-F07"], "evidence_file": "profile-review-sources/A01-display-evidence.json",
    "source_post_ids": ["A01-02", "A01-03"],
    "runnable": true, "human_semantic_approval": false
  },
  "stimulus": {
    "scenario_id": "S01_adult_special_tier",
    "product": "휘바 욜루아 + 30분 연장 + 스파클링 1병 (성인 2인, 1박)",
    "base_price_krw": 549000,
    "price_points": [599000, 649000, 699000],
    "question": "…"
  },
  "human": { "raters": {"이글조": {"599000": 4, …}}, "mean": {"599000": 4.33}, "icc": null },
  "llm":   { "run_id": "sim_x", "source": "llm.json",
             "intention": {"599000": 4}, "pmf": {"599000": [0.05,0.1,0.35,0.35,0.15]},
             "raw_response": {"599000": "…"} }
}
```

**상호 교환의 핵심**: `human`과 `llm`은 **동일한 가격 키**(`"599000"` 등 문자열)를 쓴다.
그래서 두 long CSV는 `(persona_id, price_krw)`로 그대로 조인된다.

## 불변식 (project.py check가 검증)

1. `oasis.user_char == oasis.persona`
2. `oasis.description == oasis.bio`
3. `oasis.user_id == 파일 내 순번` (OASIS `agent_id`가 인덱스 기반이므로)
4. 모든 `human.raters[*]` / `llm.intention` / `llm.pmf` 키 ⊆ `stimulus.price_points`
5. `persona_id` 유일
6. Reddit 필수 키 13개 전부 존재

## CLI

```bash
python3 build_canonical.py                 # 28명 → 정본 생성 (human/llm 초기화)
python3 project.py emit                    # 정본 → OASIS 2종 + long CSV 2종
python3 project.py merge-human "rating_*.csv"          # 평가 시트 결과 흡수
python3 project.py merge-llm llm.json --run-id sim_x   # LLM 결과 흡수
python3 project.py check                   # 불변식 + 왕복 검증
python3 analyze.py [--json]                # ICC / MAE / SD비 / kink
```

## 산출물

| 파일 | 소비자 |
|---|---|
| `personas.canonical.jsonl` | 정본 (유일한 편집 대상) |
| `twitter_profiles.csv` | MiroFish twitter 런 |
| `reddit_profiles.json` | MiroFish reddit 런 |
| `rating-sheet.html` | 평가자 3인 (이글조·희지박·로봇장) |
| `long_human.csv`, `long_llm.csv` | 분석 |
| `cohort_28.json` | 원본 코호트 스냅샷 (읽기 전용) |

## 알려진 제약

- **인구통계 없음**: 검수 아티팩트에 age/gender/mbti 필드가 없다. 창작하지 않고
  `null`로 둔다. 결과적으로 이 파일로 만든 OASIS 런은 **논문 A의 "demographics-off"
  조건**과 같다. 이건 결함이 아니라 명시해야 할 조건이다.
- **코호트 비동질**: `tier`가 `A_적합 3 / B_원문대조 10 / C_미착수 3 / D_HOLD 6 /
  E_원문부족 3 / F_예비검수 3`. `human_semantic_approval`은 28명 전원 `false`.
  분석 시 `tier` 층화를 반드시 함께 보고한다.
- **28명 ≠ 시뮬레이션 에이전트**: 기존 `sim_8926281288e7`은 P01~P32 아키타입이며
  이 28명과 교집합이 0이다. 짝지으려면 이 정본으로 별도 1라운드 elicitation 런을
  돌려야 한다.
- **가격 기준가 미확정**: 시뮬레이션 게시글은 549,000원, 브리프의
  `WH-S01-LUX_BAR-001`은 507,000원. 정본은 시뮬레이션이 실제로 쓴 549,000을 따른다.
  확정 전에는 양쪽 런을 섞지 말 것.
