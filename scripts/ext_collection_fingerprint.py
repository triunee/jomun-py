"""[확장 WP2] Qdrant 컬렉션의 지문을 만든다: point 수와 (청크 ID, embed_hash, 벡터 해시) 목록의 SHA-256.

held-out 평가 전에 사전 등록에 적은 지문과 같은지 확인하는 데 쓴다. 임베딩 API를 부르지 않는다.
실행: QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_collection_fingerprint ai_basic_law_qa [다른 컬렉션 ...]
"""
import hashlib
import json
import os
import struct
import sys

from qdrant_client import QdrantClient


def fingerprint(db: QdrantClient, collection: str) -> dict:
    rows, offset = [], None
    while True:
        points, offset = db.scroll(collection, limit=256, offset=offset, with_vectors=["dense"],
                                   with_payload=["id", "embed_hash"])
        for p in points:
            vec = struct.pack(f"<{len(p.vector['dense'])}f", *p.vector["dense"])
            rows.append((p.payload["id"], p.payload.get("embed_hash") or "", hashlib.sha256(vec).hexdigest()))
        if offset is None:
            break
    rows.sort()
    blob = "\n".join("\t".join(r) for r in rows).encode()
    return {"collection": collection, "points": len(rows), "sha256": hashlib.sha256(blob).hexdigest()}


def main() -> None:
    url = os.environ.get("QDRANT_URL")
    if not url:
        sys.exit("QDRANT_URL을 주세요 (서버 컬렉션의 지문만 만든다)")
    db = QdrantClient(url=url, timeout=60)
    print(json.dumps([fingerprint(db, c) for c in sys.argv[1:]], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
