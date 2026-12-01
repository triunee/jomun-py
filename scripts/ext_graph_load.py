"""[확장 WP4] 팀 조문 그래프와 Qdrant 청크 벡터를 Neo4j에 MERGE로 적재한다. 임베딩 API를 부르지 않는다.

실행: QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_graph_load [--twice]
- 청크: data/processed/chunks.json의 QA 청크 395개(AIACT, DECREE)
- 벡터: Qdrant 서버 컬렉션(QDRANT_COLLECTION, 기본 ai_basic_law_qa)의 dense 벡터를 그대로 쓴다
- --twice: 같은 입력으로 두 번 적재해 노드·관계 수가 같은지 확인한다
"""
import argparse
import json
import os

from qdrant_client import QdrantClient


def qdrant_vectors(url: str, collection: str) -> dict[str, list[float]]:
    db = QdrantClient(url=url, timeout=60)
    out, offset = {}, None
    while True:
        points, offset = db.scroll(collection, limit=256, offset=offset, with_vectors=["dense"], with_payload=["id"])
        out.update({p.payload["id"]: list(p.vector["dense"]) for p in points})
        if offset is None:
            return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collection", default=os.environ.get("QDRANT_COLLECTION", "ai_basic_law_qa"))
    parser.add_argument("--twice", action="store_true")
    args = parser.parse_args()
    url = os.environ.get("QDRANT_URL")
    if not url:
        raise SystemExit("QDRANT_URL을 주세요 (서버 컬렉션의 벡터를 쓴다)")

    from app.engine.graph import build_graph
    from app.rag import graph_store
    from scripts.ext_heldout_draw import load as load_chunks

    chunks = load_chunks()
    vectors = qdrant_vectors(url, args.collection)
    missing = [c["id"] for c in chunks if c["id"] not in vectors]
    if missing:
        raise SystemExit(f"Qdrant에 없는 청크 {len(missing)}개: {missing[:5]}")
    graph = build_graph()
    drv = graph_store.driver()
    try:
        first = graph_store.load(drv, chunks, graph, vectors)
        print(json.dumps({"load1": first}, ensure_ascii=False))
        if args.twice:
            second = graph_store.load(drv, chunks, graph, vectors)
            print(json.dumps({"load2": second, "same": first == second}, ensure_ascii=False))
    finally:
        drv.close()


if __name__ == "__main__":
    main()
