# 조문.py 검색 단계 개인 확장 (`ext/retrieval-heldout`)

팀 프로젝트 조문.py(2026-10-07 ~ 10-08)의 법률 QA `/ask`에서 **저장소(Qdrant, Neo4j)와 검색 단계**만 개인적으로 확장한 기록입니다. LLM 답변, 프롬프트, `/api/build`, 화면은 고치지 않았습니다. 팀 코드는 `(team)` 커밋으로 따로 고쳤습니다. `search_hybrid`의 동점 순서 고정(`e65a035`), CI가 테스트 전에 청크를 만들게 한 것(`9aed0f7`), `/ask` 검색 경로 선택(`c2f862b`), 기본 검색을 improved로 바꾼 것(`19481dc`)입니다. 그 밖에 `requirements.txt`에 확장용 의존성 두 개(`kiwipiepy`, `neo4j`)를 더했습니다.

모든 수치는 각 문서가 가리키는 결과 JSON에서 옮겼습니다. 문서에 옮기기 전에는 평가 코드를 쓰지 않는 독립 재계산(metric-verifier)으로 대조했습니다.

## 한눈에

| 묶음 | 한 일 | 핵심 결과 | 문서 |
|---|---|---|---|
| WP0 | 팀 검색 수치 재현 | 팀 수치가 소수 셋째 자리까지 재현됨. 팀 수치는 `lead`를 넣기 전의 벡터로 잰 것이었음 | `00_reproduce.md` |
| WP1 | Qdrant 서버 모드, 멱등 적재, 스냅샷 복구 | 다시 적재해도 임베딩 0, 쓰기 0. 서버 RRF의 동점 순서가 호출마다 달라 `search_hybrid`에서 고정함 | `01_qdrant.md` |
| WP2 | 검색용 held-out v2 40문항과 사전 등록 봉인 | 고정 seed로 조문을 추첨. 봉인 전 독립 검수 두 번(Claude Opus, Gemini 4 Neon) | `02_prereg.md` |
| WP3 | held-out으로 5단계 재측정 | 규칙 재정렬 MRR이 개발 12문항 0.917에서 held-out 0.522로 떨어짐. hybrid(0.682)보다 나쁨(구간이 0 아래) | `03_stages.md` |
| WP4 | Neo4j에 조문 관계와 벡터를 넣고 관계 1단계 확장 검색 | 그래프 확장은 같은 수의 추가 검색과 차이를 확인하지 못함(0.750 대 0.750). 원인은 팀 태깅 커버리지(관련 청크 59/395). 원문 인용 관계로 196/395까지 보강(구조만 측정) | `04_wp4_addendum.md`, `05_graph.md` |
| v3 | 재정렬을 뺀 검색 개선판(hybrid + 조문 번호 필터)을 고정한 뒤 새 held-out 42문항과 판정 규칙을 봉인하고 한 번 측정 | 38문항 MRR 팀 경로 0.577 → hybrid 0.720 → improved 0.768(+0.191 [0.093, 0.299], 개선 확인). 규칙대로 `/ask` 기본 검색을 improved로 바꿈. 그래프 확장은 다시 차이를 확인하지 못해 끔. 번호 간접 질문은 MRR이 내려가는 한계가 있음 | `06_prereg_v3.md`, `07_v3_results.md` |

## held-out v2 결과 (정답이 있는 36문항, MRR, 서버 컬렉션 `ai_basic_law_qa`)

| 단계 | 개발 12문항 | held-out |
|---|---:|---:|
| dense | 0.597 | 0.590 |
| sparse | 0.667 | 0.645 |
| hybrid | 0.819 | 0.682 |
| hybrid + 다중 질의 | 0.861 | 0.682 |
| hybrid + 다중 질의 + 규칙 재정렬 (팀 경로, 2026-12-12 전까지 `/ask` 기본값) | 0.917 | 0.522 |

- **과적합**: 손으로 만든 단계일수록 많이 내려갔습니다. 재정렬은 RRF 점수(약 0.02)보다 핵심어 가중치(0.14)가 훨씬 커서, 순서가 "질문 단어가 몇 개 들어 있나"로 정해집니다.
- **번호로 묻는 질문**("제37조제3항은?")은 재정렬 전 단계에서 MRR 0~0.033입니다. sparse 토큰화가 원문자(①②③)를 버리고, 재정렬은 항과 가지조문을 구분하지 않습니다.
- **lead**(짧은 호 청크에 상위 문장을 붙여 임베딩)는 hybrid에서 +0.028로 근소하게 도움이 됩니다(구간 [0.001, 0.064]).
- **Kiwi 형태소 BM25**와 자체 Sparse(IDF)는 차이를 확인하지 못했습니다.

## 지킨 방법

- **사전 등록과 봉인**: 질문, 정답, 평가 조건을 결과를 보기 전에 커밋했습니다(`a4fc282`). 조건마다 한 번만 실행했습니다. 봉인 뒤에 찾은 빈틈은 실행 전에 보충 등록으로 메우고 먼저 push했습니다(`021ca20`).
- **안전장치**: 평가 래퍼는 실행 전에 Qdrant 컬렉션 지문(point 수와 벡터 해시)을 확인하고, 결과 파일이 이미 있으면 실행하지 않습니다.
- **하네스**: `CLAUDE.md`(불변 규칙), `.claude/hooks/guard_files.py`(봉인 파일, 팀 결과, `.env` 보호), `metric-verifier`(독립 재계산 에이전트).
- **외부 리뷰**: Gemini 4 Neon이 저장소를 직접 읽고 리뷰했고, 지적은 코드와 결과 파일로 확인한 뒤 반영했습니다. 확장 필터의 가지조문 버그, WP4 해석 오류 세 곳 등입니다.

## 한계

- 질문을 쓴 쪽(Claude)이 검색 방식을 알고 있었고, 사람의 정답 검수는 없었습니다(모델 두 개로 검수).
- v2는 36문항, v3는 38문항이고 유형별 6~12문항이라 작은 차이는 가를 수 없습니다. 이 코퍼스의 고유 조문은 85개뿐이라 문항을 크게 늘리기 어렵습니다.
- 그래프 관계는 팀 태깅과 원문 인용에서 옵니다. 원문 인용 관계는 v2 문항 추첨과 같은 정규식이라 v2로는 검색 효과를 재지 않았고(순환성), v3에서 재서 차이를 확인하지 못했습니다.
- `/ask`에는 번호 필터를 기본으로 연결했습니다. 그래프 확장은 `QA_GRAPH_EXPAND=1`일 때만 켜집니다.
- 두 held-out 모두 등록한 조건을 다 써서 이제 개발 데이터입니다. 다음 개선을 확인하려면 새 held-out이 필요합니다.

## 다시 돌리기

```bash
source .venv/bin/activate
FEATURE_EXTRACTOR=heuristic python -m pytest -q
docker compose -f docker-compose.qdrant.yml up -d qdrant
docker compose -f docker-compose.neo4j.yml up -d neo4j      # .env에 NEO4J_PASSWORD 필요
QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_qdrant_ingest --collection ai_basic_law_qa --text-mode lead
QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_graph_load --twice
python -m scripts.ext_graph_citations --load
```

held-out 평가 스크립트(`ext_wp3_run`, `ext_wp4_run`, `ext_v3_run`)는 결과 파일이 이미 있으면 실행되지 않습니다. 봉인한 조건은 한 번만 실행합니다.
