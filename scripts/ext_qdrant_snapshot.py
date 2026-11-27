"""[확장 WP1] 스냅샷을 만들고 빈 Qdrant 서버에서 복구한 뒤 원본과 같은지 확인한다.

준비:
  docker compose -f docker-compose.qdrant.yml up -d qdrant
  docker compose -f docker-compose.qdrant.yml --profile restore up -d qdrant-restore
실행:
  python -m scripts.ext_qdrant_snapshot --collection ai_basic_law_qa
복구 서버는 원본 컨테이너의 스냅샷 URL(compose 내부망의 http://qdrant:6333)에서 직접 받아 온다.
확인: point 수, 모든 point의 payload, 개발 질문 12개의 dense·sparse 상위 10개.
결과: docs/ext/wp1/snapshot_<컬렉션>.json
"""
import argparse
import json
import time

from qdrant_client import QdrantClient

from app.config import BASE_DIR, DATA_DIR
from app.rag import qdrant_store

GOLD = DATA_DIR / "eval" / "qa_golden.jsonl"


def _all_payloads(db: QdrantClient, collection: str) -> dict:
    found, offset = {}, None
    while True:
        batch, offset = db.scroll(collection, limit=256, offset=offset, with_payload=True)
        found.update({str(p.id): p.payload for p in batch})
        if offset is None:
            return found


def _top(db: QdrantClient, collection: str, question: str) -> dict:
    dense = [str(p.id) for p in db.query_points(collection, query=qdrant_store.dense_query(question),
                                                using=qdrant_store.DENSE, limit=10).points]
    sparse = [str(p.id) for p in db.query_points(collection, query=qdrant_store.lexical_vector(question),
                                                 using=qdrant_store.SPARSE, limit=10).points]
    return {"dense": dense, "sparse": sparse}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collection", default="ai_basic_law_qa")
    parser.add_argument("--source", default="http://127.0.0.1:6333")
    parser.add_argument("--source-internal", default="http://qdrant:6333", help="복구 서버에서 본 원본 주소")
    parser.add_argument("--target", default="http://127.0.0.1:6343")
    args = parser.parse_args()
    src, dst = QdrantClient(url=args.source, timeout=120), QdrantClient(url=args.target, timeout=120)

    started = time.perf_counter()
    snap = src.create_snapshot(args.collection, wait=True)
    if dst.collection_exists(args.collection):
        raise SystemExit(f"복구 서버에 {args.collection}이 이미 있다. 빈 서버에서 돌린다.")
    location = f"{args.source_internal}/collections/{args.collection}/snapshots/{snap.name}"
    dst.recover_snapshot(args.collection, location=location, wait=True)
    elapsed = round(time.perf_counter() - started, 2)

    cases = [json.loads(line) for line in GOLD.read_text(encoding="utf-8").splitlines() if line.strip()]
    same_top = sum(_top(src, args.collection, c["question"]) == _top(dst, args.collection, c["question"])
                   for c in cases)
    result = {
        "collection": args.collection, "snapshot": snap.name, "snapshot_bytes": snap.size,
        "seconds_create_and_recover": elapsed,
        "count": {"source": src.count(args.collection, exact=True).count,
                  "restored": dst.count(args.collection, exact=True).count},
        "payloads_identical": _all_payloads(src, args.collection) == _all_payloads(dst, args.collection),
        "schema_identical": (src.get_collection(args.collection).config.params
                             == dst.get_collection(args.collection).config.params),
        "payload_indexes": {"source": sorted(src.get_collection(args.collection).payload_schema),
                            "restored": sorted(dst.get_collection(args.collection).payload_schema)},
        "top10_identical_dense_and_sparse": {"same": same_top, "of": len(cases)},
    }
    out = BASE_DIR / "docs" / "ext" / "wp1" / f"snapshot_{args.collection}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
