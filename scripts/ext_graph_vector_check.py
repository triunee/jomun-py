"""[확장 WP4] Neo4j 벡터 인덱스와 Qdrant dense의 상위 5를 개발 12문항으로 비교한다 (held-out 아님).

같은 청크 벡터(Qdrant 서버 컬렉션에서 옮긴 것)와 같은 질문 벡터를 쓰므로, 거리 함수·정규화가 같다면 상위 5가 같아야 한다.
질문 임베딩은 문항당 한 번(OpenAI)이다.
실행: QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_graph_vector_check --out docs/ext/wp4/vector_check.json
"""
import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / "data" / "eval" / "qa_golden.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "ext" / "wp4" / "vector_check.json")
    args = parser.parse_args()
    os.environ.setdefault("QDRANT_COLLECTION", "ai_basic_law_qa")
    from app.rag import graph_store, qdrant_store

    cases = [json.loads(l) for l in DEV.read_text(encoding="utf-8").splitlines() if l.strip()]
    drv = graph_store.driver()
    rows = []
    try:
        for c in cases:
            vec = qdrant_store.dense_query(c["question"])
            q = qdrant_store.client().query_points(qdrant_store.QDRANT_COLLECTION, query=vec, using=qdrant_store.DENSE,
                                                   limit=5, with_payload=["id"]).points
            raw = graph_store.vector_search(drv, vec, k=5, candidates=5)      # k만 요청 (처음 확인한 방식)
            n = graph_store.vector_search(drv, vec, k=5, candidates=100)      # 넉넉히 받아 상위 5
            ex = graph_store.vector_search_exact(drv, vec, k=5)               # 인덱스 없이 전수 계산
            rows.append({"id": c["id"], "qdrant": [p.payload["id"] for p in q], "neo4j_k5": [h["id"] for h in raw],
                         "neo4j": [h["id"] for h in n], "neo4j_exact": [h["id"] for h in ex],
                         "qdrant_scores": [round(p.score, 6) for p in q], "neo4j_scores": [round(h["score"], 6) for h in n]})
    finally:
        drv.close()
    same = sum(r["qdrant"] == r["neo4j"] for r in rows)
    same_set = sum(set(r["qdrant"]) == set(r["neo4j"]) for r in rows)
    out = {"questions": len(rows), "same_top5_order": same, "same_top5_set": same_set,
           "same_top5_order_k5_only": sum(r["qdrant"] == r["neo4j_k5"] for r in rows),
           "same_top5_order_exact": sum(r["qdrant"] == r["neo4j_exact"] for r in rows),
           "candidates": 100,
           "note": "Neo4j 코사인 점수는 (1 + cos) / 2로 0~1에 맞춘 값이다", "cases": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({k: v for k, v in out.items() if k != "cases"})


if __name__ == "__main__":
    main()
