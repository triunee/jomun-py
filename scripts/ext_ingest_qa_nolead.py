"""[확장 WP0] 팀이 2026-10-08에 잰 벡터와 같은 조건의 재현용 QA 컬렉션을 적재한다.

팀 결과(docs/vectordb_compare.json 등)는 dense 임베딩 글에 상위 호 문장(lead)을 넣기 전의
벡터로 쟀다 (35ba82a에서 dense_text에 lead가 추가됐고, 기존 컬렉션은 IDF만 켜고 재적재하지 않음 —
README "맥락을 붙인 새 dense 임베딩 … 재적재 후 다시 측정해야 합니다").
이 스크립트는 팀 코드를 고치지 않고 dense_text만 lead 없는 이전 형태로 바꿔 별도 컬렉션에 넣는다.

실행: python -m scripts.ext_ingest_qa_nolead
결과: Qdrant 컬렉션 ai_basic_law_qa_nolead (기본 컬렉션 ai_basic_law_qa는 건드리지 않음)
"""
import os

COLLECTION = "ai_basic_law_qa_nolead"
os.environ["QDRANT_COLLECTION"] = COLLECTION   # app.config를 import하기 전에 정한다

from collections import Counter  # noqa: E402

from app.config import QDRANT_COLLECTION  # noqa: E402
from app.rag import qdrant_store  # noqa: E402
from app.rag.preprocess import build_all, load_sources  # noqa: E402


def dense_text_without_lead(chunk: dict) -> str:
    """35ba82a 이전 index_chunks의 임베딩 글: doc_short ref_label title text"""
    return f"{chunk['doc_short']} {chunk['ref_label']} {chunk['title']} {chunk['text']}"


def main() -> None:
    assert QDRANT_COLLECTION == COLLECTION, QDRANT_COLLECTION
    qdrant_store.dense_text = dense_text_without_lead
    sources = [src for src in load_sources() if src["id"] in qdrant_store.QA_DOCS]
    chunks, _ = build_all(sources)
    count = qdrant_store.index_chunks(chunks)
    with_lead = sum(1 for c in chunks if c["doc"] in qdrant_store.QA_DOCS and c.get("lead"))
    print(f"Docling 청크: {dict(Counter(c['doc_short'] for c in chunks))}")
    print(f"Qdrant {COLLECTION} 적재 완료: {count}개 (lead가 있는 청크 {with_lead}개는 lead 없이 임베딩)")


if __name__ == "__main__":
    main()
