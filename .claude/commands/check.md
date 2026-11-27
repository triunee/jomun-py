---
model: sonnet
description: pytest와 재현 스크립트를 돌려 통과 / 실패 / 미실행 표 하나로 보고한다
argument-hint: "[all | tests | reproduce] (기본 all)"
---

범위: `${ARGUMENTS:-all}`

저장소 루트에서 `.venv`를 써서 아래를 순서대로 실행한다. 범위가 `tests`면 1만, `reproduce`면 2만 한다.

1. **테스트**: `FEATURE_EXTRACTOR=heuristic .venv/bin/python -m pytest -q` — 통과·실패·건너뜀 개수와 실패한 테스트 이름
2. **재현**: `.venv/bin/python -m scripts.ext_reproduce` — 이 스크립트가 없거나 Qdrant 인덱스가 없으면 실행하지 않고 `미실행`으로 적는다. 결과는 스크립트가 `docs/ext/wp0/`에 저장한다

지킬 것:

- `.env`를 읽지 않는다. 임베딩 키가 없어 실패하면 그 사실만 적는다.
- `scripts.compare_bm25`를 직접 실행하지 않는다 (`docs/bm25_compare.json`을 덮어쓴다). `compare_vectordb`, `evaluate_qa`는 `--output docs/ext/...` 없이 실행하지 않는다.
- 파일을 고치지 않는다. 커밋하지 않는다.
- 로그 전체를 붙이지 않는다. 실패한 경우에만 원인이 보이는 몇 줄을 인용한다.

마지막에 표 하나로 보고한다.

| 항목 | 결과 (통과 / 실패 / 미실행) | 근거 (개수, 파일, 오류 한 줄) |

돌리지 않은 검사를 통과로 적지 않는다. 추정은 "추정"이라고 적는다.
