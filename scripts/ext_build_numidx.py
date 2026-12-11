"""[확장] sparse 색인에 조문 번호를 질문 꼴로 넣은 컬렉션을 만든다. 임베딩 API를 부르지 않는다.

원래 컬렉션(기본 ai_basic_law_qa)의 dense 벡터와 payload를 그대로 복사하고, sparse만 다시 만든다.
sparse 글 = 팀의 lexical 글("doc_short ref_label title text") + 정규화한 번호(예: "제37조③" → "제37조제3항").
팀 토큰화가 원문자(①②③)를 버려서 "제37조제3항"으로 물으면 항이 맞지 않던 문제를 메운다(docs/ext/03_stages.md 추가 진단).

실행: QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_build_numidx [--source ai_basic_law_qa] [--target ai_basic_law_qa_numidx]
대상 컬렉션이 이미 있으면 멈춘다(지우지 않는다).
"""
import argparse
import json
import os
import sys

from qdrant_client import QdrantClient, models

from app.rag import qdrant_store
from app.rag.qa_search import normalize_label


def sparse_text(payload: dict) -> str:
    base = f"{payload['doc_short']} {payload['ref_label']} {payload['title']} {payload['text']}"
    return f"{base} {normalize_label(payload['ref_label'])}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="ai_basic_law_qa")
    parser.add_argument("--target", default="ai_basic_law_qa_numidx")
    args = parser.parse_args()
    url = os.environ.get("QDRANT_URL")
    if not url:
        sys.exit("QDRANT_URL을 주세요")
    db = QdrantClient(url=url, timeout=60)
    if db.collection_exists(args.target):
        sys.exit(f"{args.target}가 이미 있다. 지우지 않고 멈춘다")
    params = db.get_collection(args.source).config.params
    db.create_collection(args.target, vectors_config=params.vectors, sparse_vectors_config=params.sparse_vectors)
    for field, schema in (("id", models.PayloadSchemaType.KEYWORD), ("doc", models.PayloadSchemaType.KEYWORD),
                          ("kind", models.PayloadSchemaType.KEYWORD), ("article", models.PayloadSchemaType.INTEGER),
                          ("article_sub", models.PayloadSchemaType.INTEGER), ("paragraph", models.PayloadSchemaType.INTEGER)):
        db.create_payload_index(args.target, field, schema)
    offset, n = None, 0
    while True:
        points, offset = db.scroll(args.source, limit=128, offset=offset, with_vectors=True, with_payload=True)
        db.upsert(args.target, wait=True, points=[
            models.PointStruct(id=p.id, payload={**p.payload, "sparse_text_version": "numidx-1"},
                               vector={qdrant_store.DENSE: p.vector[qdrant_store.DENSE],
                                       qdrant_store.SPARSE: qdrant_store.lexical_vector(sparse_text(p.payload))})
            for p in points])
        n += len(points)
        if offset is None:
            break
    print(json.dumps({"source": args.source, "target": args.target, "points": n,
                      "count": db.count(args.target, exact=True).count}, ensure_ascii=False))


if __name__ == "__main__":
    main()
