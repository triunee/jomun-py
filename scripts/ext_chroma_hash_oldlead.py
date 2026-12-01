"""[확장 WP0] docs/vectordb_compare.json의 chroma_hash 행이 재현되지 않는 원인 확인.

compare_vectordb의 chroma_hash는 Qdrant payload의 lead를 넣은 글(dense_text)을 해싱 임베딩한다.
35ba82a에서 목(目) 청크의 lead가 "항 문장"에서 "항 문장 + 호 문장"으로 바뀌었는데, 팀은 그 뒤
재적재하지 않고 IDF만 켰으므로 팀 payload에는 이전 lead가 남아 있었다. 여기서는 목 청크의 lead에서
상위 호 문장을 떼어 이전 형태로 되돌린 뒤 같은 조건(HNSW 설정, K=5)으로 chroma_hash를 다시 잰다.

실행: python -m scripts.ext_chroma_hash_oldlead   (먼저 python -m scripts.ext_ingest_qa_nolead)
결과: docs/ext/wp0/chroma_hash_oldlead.json
"""
import json
import os
import shutil

os.environ.setdefault("QDRANT_COLLECTION", "ai_basic_law_qa_nolead")

import chromadb  # noqa: E402

from app.config import BASE_DIR, QDRANT_COLLECTION  # noqa: E402
from app.rag import qdrant_store  # noqa: E402
from app.rag.embeddings import KoreanHashingEmbedding  # noqa: E402
from scripts.compare_vectordb import GOLD, HNSW, K, _metrics, _points, _qdrant_client, _rank  # noqa: E402

OUTPUT = BASE_DIR / "docs" / "ext" / "wp0" / "chroma_hash_oldlead.json"
TEAM = BASE_DIR / "docs" / "vectordb_compare.json"


def main() -> None:
    qclient, tmp = _qdrant_client()
    try:
        points = _points(qclient)
    finally:
        qclient.close()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    by_id = {p.payload["id"]: p.payload for p in points}
    adjusted = []

    def old_text(payload: dict) -> str:
        lead = payload.get("lead") or ""
        parent = by_id.get(payload["id"].rsplit("_", 1)[0])
        if parent and lead.endswith(" " + parent["text"]):     # 목 청크: 이전에는 항 문장만
            lead = lead[: -len(" " + parent["text"])]
            adjusted.append(payload["id"])
        return qdrant_store.dense_text({**payload, "lead": lead})

    embed = KoreanHashingEmbedding()
    ids = list(by_id)
    texts = [old_text(by_id[i]) for i in ids]
    col = chromadb.EphemeralClient().create_collection("hash_oldlead", configuration={"hnsw": HNSW})
    for start in range(0, len(ids), 128):
        col.add(ids=ids[start:start + 128], embeddings=embed(texts[start:start + 128]))

    cases = [json.loads(line) for line in GOLD.read_text(encoding="utf-8").splitlines() if line.strip()]
    team = {c["id"]: c["top5"]["chroma_hash"] for c in json.loads(TEAM.read_text(encoding="utf-8"))["cases"]}
    rows = []
    for case in cases:
        top = col.query(query_embeddings=embed([case["question"]]), n_results=K)["ids"][0]
        rows.append({"id": case["id"], "gold_ids": case["gold_ids"], "rank": _rank(top, case["gold_ids"]),
                     "top5": top, "same_as_team_top5": top == team.get(case["id"])})
    result = {"meta": {"collection": QDRANT_COLLECTION, "chunks": len(points), "adjusted_mok_chunks": len(adjusted)},
              "chroma_hash_oldlead": _metrics([r["rank"] for r in rows]),
              "same_top5_as_team": sum(r["same_as_team_top5"] for r in rows), "of": len(rows),
              "cases": rows}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(result["meta"], result["chroma_hash_oldlead"], f"team top5 일치 {result['same_top5_as_team']}/{result['of']}")


if __name__ == "__main__":
    main()
