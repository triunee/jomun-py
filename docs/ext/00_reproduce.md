# WP0. 팀 수치 재현

2026-11-27. 개인 확장(`ext/retrieval-heldout`)의 기준선을 정하려고, 팀이 2026-10-08에 저장한 검색 수치를 내 환경에서 다시 쟀습니다. 질문은 기존 개발 질문 `data/eval/qa_golden.jsonl` 12문항만 썼습니다. 팀 결과 파일은 덮어쓰지 않았고, 내 결과는 `docs/ext/wp0/`에 있습니다.

## 결론

- **dense, sparse, hybrid, 다중 질의, 재정렬, BM25 비교의 모든 지표가 팀 값과 소수 셋째 자리까지 같습니다.** 단, 팀과 같은 조건, 곧 dense 임베딩 글에 `lead`를 넣지 않은 컬렉션에서 잰 값입니다.
- 다른 값은 `chroma_hash` 한 행입니다. 원인을 확인했습니다. 팀 payload에 남아 있던 이전 형태의 `lead`로 되돌리면 지표와 질문별 상위 5개가 12문항 모두 같아집니다.
- 지연 시간은 기기가 달라 비교하지 않습니다.
- 앞으로의 기준선은 **현재 코드 그대로 적재한 컬렉션(`ai_basic_law_qa`, lead 포함)** 입니다. 이 컬렉션의 개발 12문항 값도 아래에 함께 적습니다.

## 환경

| | 팀 (2026-10-08) | 나 (2026-11-27) |
|---|---|---|
| OS | WSL (README 기준) | macOS, arm64 |
| Python | 미확인 | 3.12.7, venv |
| 임베딩 | MonoRouter 경유 `text-embedding-3-small` | OpenAI 직접 `text-embedding-3-small` (1536차원) |
| Qdrant | 로컬 모드 | 로컬 모드, qdrant-client 1.20.0 |
| chromadb | 1.5.9 | 1.5.9 |
| Docling | 2.135.0 (requirements 고정) | 2.135.0 |
| Kiwi | 설치됨 (`kiwi: true`) | kiwipiepy 0.25.1 (requirements에 없어 따로 설치) |

## 적재와 테스트

| 항목 | 팀 기록 | 내 값 | 같음 |
|---|---:|---:|:---:|
| `pytest` | 261 통과 | 261 통과 | O |
| Chroma 청크 (`scripts.ingest`, 로컬 해싱) | 1,769 | 1,769 | O |
| Qdrant QA 청크 (`scripts.ingest_qa`) | 395 (기본법 243 + 시행령 152) | 395 (243 + 152) | O |

pytest는 `scripts.ingest`를 돌리기 전에는 256 통과, 5 실패였습니다. 실패한 5개는 `/api/build` 경로의 BM25 테스트였고, `data/processed/chunks.json`이 없어 검색 모드가 `off`로 떨어진 것이 원인이었습니다. 이 파일은 git에 올라가지 않고 `scripts.ingest`를 돌리면 생깁니다. 적재한 뒤에는 261개가 모두 통과했습니다.

## 재현용 컬렉션을 따로 만든 이유

팀 수치는 dense 임베딩 글에 상위 호 문장(`lead`)을 넣기 전의 벡터로 쟀습니다.

- 커밋 `35ba82a`(2026-10-08 14:15)에서 `qdrant_store.dense_text`가 `lead`를 넣도록 바뀌었습니다. 같은 커밋에서 목(目) 청크의 `lead`도 "항 문장"에서 "항 문장 + 호 문장"으로 바뀌었습니다.
- 팀은 그 뒤 다시 적재하지 않았습니다. 임베딩 API 429 때문이었고, 기존 컬렉션에 `scripts.enable_qa_idf`로 IDF만 켰습니다. README에도 "맥락을 붙인 새 dense 임베딩과 전체 단계별 점수는 재적재 후 다시 측정해야 합니다"라고 적혀 있습니다.
- 지금 코드로 `scripts.ingest_qa`를 돌리면 `lead`를 넣고 임베딩하므로 팀 조건과 다릅니다.

그래서 컬렉션 두 개를 만들었습니다.

| 컬렉션 | 만든 방법 | dense 임베딩 글 | 용도 |
|---|---|---|---|
| `ai_basic_law_qa_nolead` | `python -m scripts.ext_ingest_qa_nolead` | `doc_short ref_label title text` (`35ba82a` 이전 형태) | 팀 수치 재현 |
| `ai_basic_law_qa` | `python -m scripts.ingest_qa` (팀 코드 그대로) | `dense_text` (`lead` 포함, `lead`가 있는 청크 100개) | 확장의 기준선 |

sparse 벡터는 두 컬렉션 모두 `lead` 없이 만들어지므로 같습니다.

## 재현 표: 팀 값 / 내 값 (`ai_basic_law_qa_nolead`) / 차이

모든 값은 개발 12문항, K=5 기준입니다. 차이 칸의 `0`은 소수 셋째 자리까지 같다는 뜻입니다.

### `docs/vectordb_compare.json` ↔ `docs/ext/wp0/vectordb_compare__ai_basic_law_qa_nolead.json`

| 행 | 팀 Hit@1 / @3 / @5 / MRR | 내 값 | 차이 |
|---|---|---|---|
| chroma_hash (Chroma, 로컬 해싱) | 0.250 / 0.667 / 0.750 / 0.424 | 0.333 / 0.750 / 0.833 / 0.507 | **+0.083 / +0.083 / +0.083 / +0.083** (아래 원인) |
| chroma_dense | 0.500 / 0.833 / 0.833 / 0.653 | 0.500 / 0.833 / 0.833 / 0.653 | 0 |
| qdrant_dense | 0.500 / 0.833 / 0.833 / 0.653 | 0.500 / 0.833 / 0.833 / 0.653 | 0 |
| qdrant_sparse | 0.417 / 1.000 / 1.000 / 0.667 | 0.417 / 1.000 / 1.000 / 0.667 | 0 |
| qdrant_hybrid | 0.583 / 1.000 / 1.000 / 0.764 | 0.583 / 1.000 / 1.000 / 0.764 | 0 |
| qdrant_multi | 0.667 / 1.000 / 1.000 / 0.806 | 0.667 / 1.000 / 1.000 / 0.806 | 0 |
| qdrant_rerank | 0.833 / 1.000 / 1.000 / 0.917 | 0.833 / 1.000 / 1.000 / 0.917 | 0 |
| Chroma·Qdrant dense 상위 5개가 같은 질문 | 12 / 12 | 12 / 12 | 0 |
| 지연 시간 ms (chroma_dense / qdrant_dense / chroma_hash) | 1.63 / 4.81 / 0.92 | 0.89 / 0.82 / 0.66 | 비교하지 않음 (기기 다름) |

상위 5개의 순서는 정답보다 아래쪽에서 몇 곳이 바뀌었습니다(질문 `generative_label`의 dense, `definition_generative`·`safety_measures`의 hybrid 등). 정답의 순위는 질문마다 모두 같습니다. 임베딩 경로(MonoRouter와 OpenAI 직접)가 다른 데서 오는 부동소수 차이로 추정합니다. 확인하지는 않았습니다.

### `docs/bm25_compare.json` ↔ `docs/ext/wp0/bm25_compare__ai_basic_law_qa_nolead.json`

| 행 | 팀 Hit@1 / @3 / @5 / MRR | 내 값 | 차이 |
|---|---|---|---|
| current_sparse (자체 Sparse + IDF) | 0.417 / 1.000 / 1.000 / 0.667 | 같음 | 0 |
| bm25_word_sparse | 0.417 / 0.583 / 0.667 / 0.493 | 같음 | 0 |
| bm25_bigram_sparse | 0.333 / 0.917 / 1.000 / 0.614 | 같음 | 0 |
| bm25_kiwi_sparse | 0.833 / 0.917 / 0.917 / 0.861 | 같음 | 0 |
| current_hybrid | 0.667 / 0.917 / 0.917 / 0.778 | 같음 | 0 |
| bm25_word_hybrid | 0.250 / 0.750 / 0.833 / 0.493 | 같음 | 0 |
| bm25_bigram_hybrid | 0.667 / 0.917 / 0.917 / 0.778 | 같음 | 0 |
| bm25_kiwi_hybrid | 0.583 / 0.917 / 0.917 / 0.750 | 같음 | 0 |
| dense | 0.500 / 0.833 / 0.833 / 0.653 | 같음 | 0 |

`current_hybrid`(MRR 0.778)와 위 표의 `qdrant_hybrid`(0.764)는 결합 방식이 다릅니다. 앞의 것은 dense 상위 50과 sparse 상위 50을 앱에서 RRF(k=60)로 합칩니다. 뒤의 것은 Qdrant `FusionQuery`(prefetch는 각 100)로 합칩니다. 팀 파일에서도 두 값이 다르며, 재현 문제가 아닙니다.

### `docs/qa_sparse_after_idf_20261008.json` ↔ `docs/ext/wp0/evaluate_qa__ai_basic_law_qa_nolead.json`의 sparse

| 지표 | 팀 | 내 값 | 차이 |
|---|---:|---:|---:|
| Hit@3 | 1.000 | 1.000 | 0 |
| Hit@5 | 1.000 | 1.000 | 0 |
| MRR | 0.667 | 0.667 | 0 |
| 질문별 sparse 상위 5개 | | 12문항 모두 같음 | 0 |

### `scripts.evaluate_qa` 단계별 (README 수치)

| 단계 | README Hit@3 / MRR | 내 값 Hit@3 / Hit@5 / MRR |
|---|---|---|
| dense | 0.833 / 0.653 | 0.833 / 0.833 / 0.653 |
| sparse | 1.000 / 0.667 | 1.000 / 1.000 / 0.667 |
| hybrid | 1.000 / 미기재 | 1.000 / 1.000 / 0.764 |
| hybrid_multi | 1.000 / 미기재 | 1.000 / 1.000 / 0.806 |
| hybrid_rerank | 1.000 / 0.917 | 1.000 / 1.000 / 0.917 |

## `chroma_hash`가 다른 원인

`compare_vectordb`의 `chroma_hash` 행은 Qdrant payload의 `lead`를 넣은 글(`dense_text`)을 로컬 해싱으로 임베딩해 Chroma에 넣습니다. 팀이 이 비교를 돌린 시점에는 컬렉션을 다시 적재하기 전이었습니다. 그래서 payload에는 `35ba82a` 이전의 목 청크 `lead`, 곧 항 문장만 있었습니다. 지금 다시 적재하면 목 청크의 `lead`는 항 문장과 호 문장을 합친 것입니다.

- 상위 5개가 바뀐 질문은 둘입니다. `definition_system`은 목록은 달라졌지만 정답 순위가 3위로 같습니다. 지표가 달라진 질문은 `recruitment_domain` 하나입니다. 정답 `ARTICLE_2_4_SA`가 목 청크인데, 호 문장이 붙으면서 팀에서는 상위 5개 밖이던 것이 1위로 올라왔습니다.
- `python -m scripts.ext_chroma_hash_oldlead`로 확인했습니다. 목 청크 22개의 `lead`에서 상위 호 문장을 떼어 이전 형태로 되돌리고 같은 조건으로 다시 쟀습니다. 결과는 Hit@1 0.250, Hit@3 0.667, Hit@5 0.750, MRR 0.424로 팀 값과 같았고, 질문별 상위 5개도 12문항 모두 팀과 같았습니다(`docs/ext/wp0/chroma_hash_oldlead.json`).

## 확장의 기준선: 현재 코드로 적재한 컬렉션 (`ai_basic_law_qa`, lead 포함)

> 2026-11-27 갱신: WP1에서 `search_hybrid`의 RRF 동점 순서를 고정한 뒤 이 컬렉션의 `hybrid_multi` MRR은 0.806에서 **0.861**로 바뀌었습니다. 나머지 단계는 같습니다. 근거와 원인은 `01_qdrant.md`의 "해결" 절에 있습니다.

개발 12문항 값입니다. 재정렬 규칙을 이 12문항을 보며 만들었으므로 독립 성능이 아닙니다. 새 질문에서의 값은 WP2에서 held-out을 봉인한 뒤 WP3에서 잽니다.

| 단계 | Hit@1 | Hit@3 | Hit@5 | MRR | nolead MRR 대비 |
|---|---:|---:|---:|---:|---:|
| dense | 0.417 | 0.833 | 0.833 | 0.597 | −0.056 |
| sparse | 0.417 | 1.000 | 1.000 | 0.667 | 0 |
| hybrid (Qdrant RRF) | 0.667 | 1.000 | 1.000 | 0.819 | +0.055 |
| hybrid_multi | 0.667 | 1.000 | 1.000 | 0.806 | 0 |
| hybrid_rerank | 0.833 | 1.000 | 1.000 | 0.917 | 0 |
| chroma_hash | 0.333 | 0.750 | 0.833 | 0.507 | (원인은 위 절) |

출처: `docs/ext/wp0/vectordb_compare__ai_basic_law_qa.json`, `evaluate_qa__ai_basic_law_qa.json`, `bm25_compare__ai_basic_law_qa.json`.

`lead`를 넣으면 dense MRR은 내려가고 hybrid MRR은 올라갔습니다. 하지만 12문항에서 질문 하나는 0.083이고, 이 차이는 그보다 작습니다. 그래서 "lead가 도움이 된다/안 된다"는 결론을 내리지 않습니다. 기획안 WP3 보조 표에서 held-out으로 다시 봅니다.

## 다시 돌리는 법

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt kiwipiepy
# .env: OPENAI_API_KEY, QA_EMBEDDING_PROVIDER=openai (사용자가 직접 넣음)
python -m scripts.ingest                      # Chroma 1,769
python -m pytest -q                           # 261 통과
python -m scripts.ingest_qa                   # ai_basic_law_qa (lead 포함)
python -m scripts.ext_ingest_qa_nolead        # ai_basic_law_qa_nolead (재현용)
python -m scripts.ext_reproduce --collection ai_basic_law_qa_nolead
python -m scripts.ext_reproduce --collection ai_basic_law_qa
python -m scripts.ext_chroma_hash_oldlead
```

## 수치 검증

`metric-verifier` 방식으로 대조했습니다. 저장소 코드를 import하지 않고, 결과 JSON의 질문별 순위 목록과 `gold_ids`만으로 지표를 다시 계산해 저장값과 비교했습니다(2026-11-27).

| 파일 | 대조한 지표 | 결과 |
|---|---:|---|
| `docs/ext/wp0/evaluate_qa__*` 2개 | 각 30 | 일치 |
| `docs/ext/wp0/vectordb_compare__*` 2개 | 각 30 (dense_agreement 포함) | 일치 |
| `docs/ext/wp0/bm25_compare__*` 2개 | 각 36 | 일치 |
| `docs/ext/wp0/chroma_hash_oldlead.json` | 5 | 일치 |
| 팀 `docs/vectordb_compare.json` | 30 | 일치 |
| 팀 `docs/bm25_compare.json` | 36 | 일치 |
| 팀 `docs/qa_sparse_after_idf_20261008.json` | 3 | 일치 |

불일치 0건, 미확인 0건입니다. 질문 id와 `gold_ids`는 모든 파일에서 `qa_golden.jsonl`과 같고, `gold_ids`가 빈 질문은 없습니다. 팀 값과 nolead 값이 다른 행은 `chroma_hash` 하나뿐입니다. 그 팀 값은 `chroma_hash_oldlead.json`과 정확히 같습니다.
