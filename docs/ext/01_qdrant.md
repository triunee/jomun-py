# WP1. Qdrant 서버 모드 · 컬렉션 스키마 · 멱등 적재

2026-11-27. **완료.** 서버 모드 hybrid의 동점 순서 문제는 `search_hybrid`의 재정렬로 고쳤습니다(아래 "해결"). `nolead` 스냅샷 복구만 하지 않았습니다.

## 구성

| 파일 | 내용 |
|---|---|
| `docker-compose.qdrant.yml` | Qdrant `v1.20.0` 서버(REST 6333, gRPC 6334, 127.0.0.1에서만 열림). 데이터는 이름 있는 볼륨에 둡니다. 복구 연습용 빈 서버는 `--profile restore`로 띄웁니다 |
| `scripts/ext_qdrant_ingest.py` | 스키마 확인, 멱등 적재, payload 인덱스, 필터 검색 |
| `scripts/ext_qdrant_snapshot.py` | 스냅샷을 만들고 빈 서버에 복구한 뒤 대조 |
| `tests/test_ext_qdrant_ingest.py` | 적재 테스트 10개. 임베딩 API를 부르지 않고, 호출 수를 세는 로컬 해싱을 씁니다 |

서버로 연결하려면 `QDRANT_URL=http://localhost:6333`을 줍니다. 팀 코드(`app/rag/qdrant_store.py`)가 이미 이 변수를 읽기 때문에 코드는 고치지 않았습니다.

## 컬렉션 스키마

| 항목 | 값 |
|---|---|
| 컬렉션 | `ai_basic_law_qa`: 현재 코드, `lead` 포함. 확장의 기준선입니다. `ai_basic_law_qa_nolead`: 팀 2026-10-08 수치의 조건 |
| point ID | `uuid5(NAMESPACE_URL, "jomun-py/qa/" + 청크 ID)`. 팀의 `qdrant_store.point_id`와 같아서 `get_chunks`가 그대로 동작합니다 |
| dense (named vector `dense`) | `text-embedding-3-small` 1536차원, COSINE |
| sparse (named vector `lexical`) | 어절 + 한글 음절 bigram, `1 + log(tf)`, L2 정규화, blake2b 32비트 해시 인덱스, **Qdrant `Modifier.IDF`** |
| payload | 팀 필드 15개(`id, doc, doc_short, kind, ref_label, text, title, article, article_sub, paragraph, page, source_file, source_sha256, chapter, lead`)에 확장 필드 4개를 더했습니다: `text_mode`, `embed_model`, `embed_hash`, `point_hash` |
| payload 인덱스 | `id`, `doc`, `kind` (keyword), `article`, `article_sub` (integer) |
| HNSW | 기본값입니다. 395개는 `full_scan_threshold`(10,000KB)보다 훨씬 작아서 사실상 전수 비교로 검색합니다 |

## 멱등 적재 설계

기획안에는 "청크 해시로 point ID를 만든다"고 적었습니다. 하지만 그렇게 하면 원문이 바뀔 때 새 ID가 생기고 옛 point가 남습니다. 그래서 다음처럼 바꿨습니다.

- **point ID는 청크 ID에서 만듭니다**(팀과 같음). 내용의 해시는 payload에 둡니다.
  - `embed_hash = sha256(임베딩 모델, 임베딩한 글)`: 이 값이 바뀐 청크만 다시 임베딩합니다.
  - `point_hash = sha256(payload 전체, sparse 글)`: 이 값이 같으면 다시 쓰지 않습니다.
- **컬렉션은 없을 때만 만듭니다.** 이미 있으면 dense 차원, 거리, sparse IDF 설정이 맞는지 확인하고, 다르면 `SchemaMismatch`로 멈춥니다. 자동으로 지우지 않습니다. 팀의 `index_chunks`는 매번 지우고 새로 만듭니다.
- **사라진 청크의 point는 지웁니다.** `--no-prune`을 주면 남겨 둡니다.
- **임베딩을 모두 만든 뒤에 씁니다.** 그래서 API가 실패해도 컬렉션이 반쯤 바뀐 상태로 남지 않습니다.
- **임베딩은 `embed` 인자 하나로만 부릅니다.** 테스트는 가짜 임베딩을 넣고, 다른 모델로 바꿀 때도 여기만 바꾸면 됩니다.
- `--dry-run`을 주면 무엇을 임베딩·갱신·삭제할지만 보여 줍니다.

## 측정·확인한 것

| 항목 | 결과 | 근거 |
|---|---|---|
| 적재 테스트 10개 | 통과 | `pytest tests/test_ext_qdrant_ingest.py` |
| 전체 테스트 | 273 통과 (동점 테스트 2개 추가). 처음에는 271 통과 (`FEATURE_EXTRACTOR=heuristic`). 키가 있는 기본 설정에서는 270 통과, 1 건너뜀 | 건너뛴 1개는 `/api/build` 스냅샷 테스트입니다. 이 테스트는 heuristic 추출기 기준이라 `.env`에 OpenAI 키가 있으면 스스로 건너뜁니다 |
| 서버 적재 1회차 | 컬렉션 2개 각각 생성, 임베딩 395, 쓰기 395, point 395 | 적재 보고 JSON (실행 출력) |
| 서버 적재 2회차 (같은 입력) | 임베딩 **0**, 쓰기 **0**, 삭제 0, point 395 | 같음 |
| 바뀐 청크 1개 / payload만 바뀜 / 청크 1개 삭제 / 모델 바뀜 / 차원 다름 | 임베딩 1 / 임베딩 0·쓰기 1 / 삭제 1 / 임베딩 395 / `SchemaMismatch`로 멈추고 데이터는 유지 | 테스트 |
| 필터 검색 | `article=34`이면 결과가 모두 제34조, `doc=DECREE`이면 모두 시행령. 2026-12-01 수정: 예전에는 `article`만 주면 가지조문(제N조의M)까지 함께 돌려줬습니다. 이제는 본조만 고르고, `paragraph`(항) 조건도 받습니다 | 테스트(`test_article_filter_excludes_branch_articles`, `test_paragraph_filter`). 서버 모드 확인은 미실행(서버가 멈춰 있었음). `/ask` 기본 경로에는 아직 연결하지 않았습니다. `paragraph`에는 payload 인덱스가 없습니다 |
| HNSW와 전수 비교 | 두 컬렉션 모두 dense 상위 10개가 12/12 같음 | 직접 실행. 결과 파일 없음 |
| 스냅샷 → 빈 서버 복구 (`ai_basic_law_qa`) | point 395/395, payload·스키마·payload 인덱스 같음, dense·sparse 상위 10개 12/12 같음. 6.4MB, 생성과 복구에 0.31초 | `docs/ext/wp1/snapshot_ai_basic_law_qa.json` |
| 서버 모드 재현: dense, sparse, 앱에서 합치는 RRF(`bm25_compare`) | 지표가 로컬 모드와 같음 | `docs/ext/wp1/server/` |
| 서버 모드 재현: Qdrant `FusionQuery` RRF를 쓰는 단계 | 수정 전에는 달랐음. 동점 고정 뒤에는 지표가 로컬과 같고, 서버 2회 실행의 순위 목록도 같음. 같은 벡터면 순위 목록까지 로컬과 같음 | `docs/ext/wp1/{server_tiefix,server_tiefix_run2,server_localvec}/` |

## 기획안 WP1 항목 대조

| 기획안 항목 | 상태 | 비고 |
|---|---|---|
| 서버 모드 (Docker Compose, `QDRANT_URL`) | 함 | `docker-compose.qdrant.yml`, Qdrant v1.20.0 |
| 컬렉션 스키마 문서화 | 함 | 위 "컬렉션 스키마" 절 |
| 적재의 멱등성과 테스트 | 함 (설계 변경) | point ID는 청크 해시가 아니라 청크 ID에서 만들고, 해시는 payload에 둡니다. 위 "멱등 적재 설계" 절 |
| payload 인덱스 (`doc`, 조문 번호) | 함 | `id`, `doc`, `kind`, `article`, `article_sub` |
| 번호를 묻는 질문에 필터를 쓰는 경로 | **일부만 함** | 필터 검색 함수 `search_hybrid_filtered`와 테스트까지 했습니다. 질문에서 조문 번호를 뽑아 필터를 거는 라우팅과 `/ask` 연결은 하지 않았습니다. `/ask`에 붙이려면 팀 코드(`app/rag/qa_retriever.py`)를 고쳐야 하고, 효과를 재려면 번호를 묻는 질문이 필요합니다. 개발 12문항에는 이런 질문이 없고, 새 질문은 봉인 전에 검색하지 않으므로 WP2·WP3 이후로 미룹니다 |
| `lead` 적재 옵션 (기존 컬렉션은 덮어쓰지 않음) | 함 | `--text-mode lead`/`nolead`. 서버에 두 컬렉션이 따로 있습니다 |
| 스냅샷과 복구 | 함 (`lead`만) | `nolead`는 하지 않았습니다 |
| HNSW와 전수 비교가 같은지 | 함 | 12/12 |
| 끝 기준: 서버 모드에서 WP0 수치 그대로, 재적재 두 번에 point 수·검색 결과 같음 | 충족 | 아래 "해결" 절. 재적재 2회차는 임베딩 0, 쓰기 0 |

## 해결: 서버 모드 hybrid의 동점 순서

### 원인

서버 모드에서 `qdrant_store.search_hybrid`(Qdrant `FusionQuery` RRF)를 쓰는 단계의 값이 로컬 모드와 달랐고, 서버 안에서도 실행할 때마다 달랐습니다. 원인은 두 가지였습니다.

1. **RRF 점수의 동점.** dense와 sparse에서 순위가 서로 엇갈린 두 청크는 RRF 점수가 같습니다. 서버는 이런 동점을 호출마다 다른 순서로 돌려줍니다. 예를 들어 `definition_generative`는 같은 질의를 5번 보냈을 때 상위 5개 순서가 4가지였습니다.
2. **서버 RRF 점수는 float32입니다.** 같은 동점(1/7 + 1/14)이 로컬에서는 0.21428571428571427 둘로 나오고, 서버에서는 0.21428573과 0.21428572로 갈립니다. 그래서 소수 9자리로 반올림하면 동점이 합쳐지지 않았습니다(`biometric_domain` 7위에서 확인).

### 고친 것 (팀 코드, 별도 커밋)

`search_hybrid`는 prefetch 깊이 `depth = max(limit*2, 20)`를 그대로 둡니다. 그 위에서 다음처럼 바꿨습니다.

- `FusionQuery`의 `limit`을 `depth*2`로 올려 두 prefetch의 합집합을 모두 받습니다.
- 받은 결과를 `(-round(점수, 6), 청크 ID)`로 정렬한 뒤 `[:limit]`로 자릅니다.

동점의 순서와 잘리는 경계가 로컬과 서버 모두에서 같아집니다. 확장의 `search_hybrid_filtered`에도 같은 정렬을 넣었습니다. 테스트는 `tests/test_qdrant_hybrid_ties.py` 2개입니다.

- 서버처럼 동점을 섞어 돌려주는 가짜 클라이언트로 20번 불러도 순서가 하나입니다. float32로 갈린 점수도 합쳐집니다.
- 로컬 Qdrant에서 동점 6개를 만들면 순서가 반복해서 같고, 동점끼리는 청크 ID 순입니다.

### 다시 잰 값 (개발 12문항, MRR)

| 단계 | lead: WP0 로컬 | lead: 수정 후 (로컬 = 서버 = 서버 2회차) | nolead: WP0 로컬 = 팀 | nolead: 수정 후 (로컬 = 서버 = 서버 2회차) | 수정 전 서버 nolead |
|---|---:|---:|---:|---:|---:|
| dense | 0.597 | 0.597 | 0.653 | 0.653 | 0.653 |
| sparse | 0.667 | 0.667 | 0.667 | 0.667 | 0.667 |
| hybrid | 0.819 | 0.819 | 0.764 | 0.764 | 0.722 |
| hybrid_multi | 0.806 | **0.861** | 0.806 | 0.806 | 0.764 |
| hybrid_rerank | 0.917 | 0.917 | 0.917 | 0.917 | 0.875 |

근거는 `docs/ext/wp1/{local_tiefix,server_tiefix,server_tiefix_run2,server_localvec}/`입니다. 수정 전 서버 값은 `docs/ext/wp1/server/`에 있습니다. Hit@3은 모든 열에서 수정 전과 같습니다. `compare_vectordb`(qdrant_hybrid, qdrant_multi, qdrant_rerank)와 `bm25_compare` 18행도 위와 같은 결론입니다. 새 수치는 metric-verifier로 다시 계산해 대조했습니다. 결과 파일 18개의 지표 564개가 모두 일치했습니다. 결과 파일에는 상위 5개만 저장되므로 MRR은 상위 5개 기준(MRR@5)입니다.

- **nolead는 팀 값과 그대로 같습니다.** `chroma_hash` 한 행만 다른데, WP0에서 원인을 확인한 차이입니다.
- **lead의 `hybrid_multi`는 0.806에서 0.861로 바뀌었습니다.** WP0 값은 동점 순서에 기대던 값입니다. `recruitment_domain`의 다중 질의 1위가 `ARTICLE_35_1`에서 `ARTICLE_2_4_SA`로 바뀌었습니다. 확장의 기준선은 이제 **dense 0.597, hybrid 0.819, 다중 질의 0.861, 재정렬 0.917**입니다.
- **서버 2회 실행은 같았습니다.** 질문별 순위 목록까지 두 컬렉션, 세 스크립트에서 차이가 0입니다.

### 남은 차이: 서버 컬렉션은 벡터가 조금 다릅니다

수정 뒤에도 로컬과 서버의 순위 목록이 4~5위에서 몇 군데 달랐습니다. 지표는 같았습니다. 원인은 Qdrant가 아니라 **저장된 벡터**였습니다.

- 서버 컬렉션은 `ext_qdrant_ingest.py`로 다시 적재하면서 OpenAI API로 다시 임베딩했습니다. 같은 글을 다시 임베딩하면 벡터가 조금 달라집니다. 정규화 벡터 기준으로 정확히 같은 point는 lead 231/395, nolead 157/395입니다. 코사인은 최소 0.993입니다. dense 점수는 최대 5e-3 차이가 났고, sparse는 1e-7 이하로 같았습니다.
- 로컬 컬렉션의 벡터와 payload를 그대로 서버의 새 컬렉션 `<컬렉션>__localvec`에 복사했습니다(임베딩 호출 없음). 그러자 로컬과 서버의 질문별 순위 목록이 세 스크립트 전체에서 같았습니다. `search_*`를 limit 50으로 직접 비교해도 12문항 모두 같았습니다.

결론적으로 Qdrant 로컬 모드와 서버 모드의 검색 결과는 같습니다. 다만 다시 임베딩한 컬렉션은 다른 컬렉션입니다. held-out 평가(WP3)는 한 컬렉션을 정해 그것만 씁니다.

### 판정

WP1 완료 기준인 "서버 모드에서 WP0 수치가 그대로"를 채웠습니다. 기준 조건은 동점 고정 뒤의 값이고, 같은 벡터를 쓰는 조건입니다. 다만 lead 다중 질의 값은 위처럼 기준선을 바꿨습니다.

미실행:
- `nolead` 컬렉션의 스냅샷 복구는 하지 않았습니다. 같은 절차는 `lead` 컬렉션으로 확인했습니다.
- 서버의 `__localvec` 컬렉션 2개는 진단용으로 남겨 두었습니다. 지우지 않았습니다.
