"""[확장 WP1] Qdrant QA 컬렉션: 스키마 고정 · 멱등 적재 · payload 인덱스 · 필터 검색.

팀의 qdrant_store.index_chunks는 매번 컬렉션을 지우고 395개를 모두 다시 임베딩한다.
여기서는 같은 청크·같은 point ID(qdrant_store.point_id)·같은 벡터 구성을 쓰되,

- 컬렉션이 없을 때만 만들고, 있으면 스키마(차원·거리·sparse IDF)가 맞는지 확인한다
- payload의 embed_hash(임베딩 모델 + 임베딩한 글)가 바뀐 청크만 다시 임베딩한다
- 내용이 같은 point는 다시 쓰지 않고, 사라진 청크의 point는 지운다

그래서 같은 입력으로 몇 번을 돌려도 point 수와 벡터가 같다. 임베딩은 embed 인자 하나로만 부른다
(테스트는 호출 수를 세는 가짜 임베딩을 넣고, 나중에 다른 임베딩 모델로 바꿀 때도 여기만 바꾼다).

실행:
  python -m scripts.ext_qdrant_ingest [--collection ai_basic_law_qa] [--text-mode lead|nolead] [--dry-run]
QDRANT_URL이 있으면 서버, 없으면 data/qdrant 로컬 모드.
"""
import argparse
import hashlib
import json
import logging
import os
import warnings
from collections import Counter
from typing import Callable

from qdrant_client import QdrantClient, models

from app.config import QA_EMBEDDING_MODEL, QDRANT_COLLECTION, QDRANT_PATH, QDRANT_URL
from app.rag import qdrant_store

log = logging.getLogger(__name__)
DENSE, SPARSE = qdrant_store.DENSE, qdrant_store.SPARSE
PAYLOAD_KEYS = ("id", "doc", "doc_short", "kind", "ref_label", "text", "title", "article", "article_sub",
                "paragraph", "page", "source_file", "source_sha256", "chapter", "lead")
PAYLOAD_INDEXES = {"id": models.PayloadSchemaType.KEYWORD, "doc": models.PayloadSchemaType.KEYWORD,
                   "kind": models.PayloadSchemaType.KEYWORD, "article": models.PayloadSchemaType.INTEGER,
                   "article_sub": models.PayloadSchemaType.INTEGER}
Embed = Callable[[list[str]], list[list[float]]]


class SchemaMismatch(RuntimeError):
    """이미 있는 컬렉션의 벡터 구성이 기대와 다르다. 자동으로 지우지 않는다."""


def _nolead_text(chunk: dict) -> str:
    """35ba82a 이전 임베딩 글 (팀 2026-10-08 수치의 조건)"""
    return f"{chunk['doc_short']} {chunk['ref_label']} {chunk['title']} {chunk['text']}"


TEXT_MODES: dict[str, Callable[[dict], str]] = {"lead": qdrant_store.dense_text, "nolead": _nolead_text}


def embedding_name() -> str:
    from app.config import QA_EMBEDDING_PROVIDER
    if QA_EMBEDDING_PROVIDER == "local":
        return "local:korean-hashing-1024"
    # monorouter와 openai는 같은 text-embedding-3-small을 부른다 (WP0에서 정답 순위가 모두 같았다)
    return f"openai-compatible:{QA_EMBEDDING_MODEL}"


def _sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def plan_points(chunks: list[dict], text_mode: str, model: str) -> list[dict]:
    """청크 → 적재할 point의 설계도 (벡터는 아직 없음)"""
    selected = [c for c in chunks if c["doc"] in qdrant_store.QA_DOCS and c["text"].strip()]
    if not selected:
        raise ValueError("QA에 적재할 법률 청크가 없습니다.")
    dupes = [cid for cid, n in Counter(c["id"] for c in selected).items() if n > 1]
    if dupes:
        raise ValueError(f"청크 ID가 겹칩니다: {dupes[:5]}")
    to_text = TEXT_MODES[text_mode]
    planned = []
    for c in selected:
        dense_text = to_text(c)
        lexical_text = f"{c['doc_short']} {c['ref_label']} {c['title']} {c['text']}"   # 팀과 같은 sparse 글
        payload = {k: c.get(k) for k in PAYLOAD_KEYS}
        payload.update({"text_mode": text_mode, "embed_model": model, "embed_hash": _sha(model, dense_text)})
        payload["point_hash"] = _sha(json.dumps(payload, ensure_ascii=False, sort_keys=True), lexical_text)
        planned.append({"pid": qdrant_store.point_id(c["id"]), "dense_text": dense_text,
                        "lexical_text": lexical_text, "payload": payload})
    return planned


def _existing(db: QdrantClient, collection: str) -> dict[str, dict]:
    found, offset = {}, None
    while True:
        batch, offset = db.scroll(collection, limit=256, offset=offset, with_payload=True,
                                  with_vectors=[DENSE])
        for p in batch:
            found[str(p.id)] = {"payload": p.payload or {}, "dense": (p.vector or {}).get(DENSE)}
        if offset is None:
            return found


def check_schema(db: QdrantClient, collection: str, dim: int) -> None:
    params = db.get_collection(collection).config.params
    dense = (params.vectors or {}).get(DENSE) if isinstance(params.vectors, dict) else None
    sparse = (params.sparse_vectors or {}).get(SPARSE)
    problems = []
    if dense is None or dense.size != dim or dense.distance != models.Distance.COSINE:
        problems.append(f"dense: 기대 {dim}차원 COSINE, 실제 {dense}")
    if sparse is None or sparse.modifier != models.Modifier.IDF:
        problems.append(f"sparse: 기대 IDF modifier, 실제 {sparse}")
    if problems:
        raise SchemaMismatch(f"{collection} 스키마가 다릅니다 ({'; '.join(problems)}). "
                             "새 컬렉션 이름으로 적재하거나, 확인 후 직접 지우세요.")


def ensure_collection(db: QdrantClient, collection: str, dim: int) -> bool:
    """없으면 만들고 True. 있으면 스키마만 확인하고 False."""
    if db.collection_exists(collection):
        check_schema(db, collection, dim)
        return False
    db.create_collection(
        collection_name=collection,
        vectors_config={DENSE: models.VectorParams(size=dim, distance=models.Distance.COSINE)},
        sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
    )
    return True


def ensure_payload_indexes(db: QdrantClient, collection: str) -> list[str]:
    have = db.get_collection(collection).payload_schema or {}
    made = []
    for field, schema in PAYLOAD_INDEXES.items():
        if field not in have:
            with warnings.catch_warnings():       # 로컬 모드는 인덱스를 만들지 않고 경고만 낸다
                warnings.simplefilter("ignore")
                db.create_payload_index(collection, field_name=field, field_schema=schema, wait=True)
            made.append(field)
    return made


def ingest(chunks: list[dict], db: QdrantClient, collection: str, text_mode: str = "lead",
           embed: Embed | None = None, model: str | None = None, batch_size: int = 64,
           prune: bool = True, dry_run: bool = False) -> dict:
    """멱등 적재. 임베딩을 모두 만든 뒤에 쓰므로 임베딩 실패가 컬렉션을 망가뜨리지 않는다."""
    embed = embed or qdrant_store.dense_vectors
    model = model or embedding_name()
    planned = plan_points(chunks, text_mode, model)
    exists = db.collection_exists(collection)
    current = _existing(db, collection) if exists else {}

    reuse = {p["pid"]: current[p["pid"]]["dense"] for p in planned
             if p["pid"] in current and current[p["pid"]]["dense"] is not None
             and current[p["pid"]]["payload"].get("embed_hash") == p["payload"]["embed_hash"]}
    need = [p for p in planned if p["pid"] not in reuse]
    unchanged = [p for p in planned if p["pid"] in reuse
                 and current[p["pid"]]["payload"].get("point_hash") == p["payload"]["point_hash"]]
    stale = sorted(set(current) - {p["pid"] for p in planned}) if prune else []
    report = {"collection": collection, "text_mode": text_mode, "embed_model": model, "planned": len(planned),
              "embedded": len(need), "reused_vectors": len(reuse), "unchanged": len(unchanged),
              "upserted": len(planned) - len(unchanged), "deleted": len(stale), "created": False,
              "dry_run": dry_run}
    if dry_run:
        return report

    vectors = dict(reuse)
    for start in range(0, len(need), batch_size):
        part = need[start:start + batch_size]
        for p, vec in zip(part, embed([q["dense_text"] for q in part])):
            vectors[p["pid"]] = list(vec)
    dim = len(next(iter(vectors.values())))
    report["created"] = ensure_collection(db, collection, dim)

    skip = {p["pid"] for p in unchanged}
    points = [models.PointStruct(id=p["pid"], payload=p["payload"],
                                 vector={DENSE: vectors[p["pid"]],
                                         SPARSE: qdrant_store.lexical_vector(p["lexical_text"])})
              for p in planned if p["pid"] not in skip]
    for start in range(0, len(points), batch_size):
        db.upsert(collection_name=collection, points=points[start:start + batch_size], wait=True)
    if stale:
        db.delete(collection_name=collection, points_selector=models.PointIdsList(points=stale), wait=True)
    report["payload_indexes_created"] = ensure_payload_indexes(db, collection)
    report["count"] = db.count(collection, exact=True).count
    return report


# ── 필터 검색 (WP1: 경로만 만든다. /ask 기본 경로에는 연결하지 않음) ─────────────────

def make_filter(doc: str | None = None, article: int | None = None,
                article_sub: int | None = None, paragraph: int | None = None) -> models.Filter | None:
    """payload 필터. article만 주면 가지조문(제N조의M)은 빼고 본조(제N조)만 고른다.

    가지조문은 별개의 조문이다. 예전에는 article_sub가 없으면 조건을 아예 빼서 제22조 필터가
    제22조의2·의3까지 돌려줬다(2026-12-01 수정).
    """
    must = []
    if doc:
        must.append(models.FieldCondition(key="doc", match=models.MatchValue(value=doc)))
    if article is not None:
        must.append(models.FieldCondition(key="article", match=models.MatchValue(value=article)))
        if article_sub is None:
            must.append(models.IsNullCondition(is_null=models.PayloadField(key="article_sub")))
    if article_sub is not None:
        must.append(models.FieldCondition(key="article_sub", match=models.MatchValue(value=article_sub)))
    if paragraph is not None:
        must.append(models.FieldCondition(key="paragraph", match=models.MatchValue(value=paragraph)))
    return models.Filter(must=must) if must else None


def search_hybrid_filtered(db: QdrantClient, collection: str, query: str, dense: list[float],
                           limit: int = 16, **filters) -> list[dict]:
    """qdrant_store.search_hybrid와 같은 RRF에 payload 필터를 건다. dense는 질문 임베딩."""
    flt = make_filter(**filters)
    depth = max(limit * 2, 20)
    result = db.query_points(
        collection_name=collection,
        prefetch=[models.Prefetch(query=dense, using=DENSE, limit=depth, filter=flt),
                  models.Prefetch(query=qdrant_store.lexical_vector(query), using=SPARSE,
                                  limit=depth, filter=flt)],
        query=models.FusionQuery(fusion=models.Fusion.RRF), limit=depth * 2, with_payload=True,
    )
    # search_hybrid와 같은 동점 고정: (점수 내림차순, 청크 id) 정렬 뒤 자른다.
    hits = [{**(p.payload or {}), "score": float(p.score)} for p in result.points]
    hits.sort(key=lambda h: (-round(h["score"], 6), str(h.get("id") or "")))
    return hits[:limit]


def client() -> QdrantClient:
    if QDRANT_URL:
        return QdrantClient(url=QDRANT_URL, timeout=60)
    QDRANT_PATH.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(QDRANT_PATH))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collection", default=os.environ.get("QDRANT_COLLECTION", QDRANT_COLLECTION))
    parser.add_argument("--text-mode", choices=sorted(TEXT_MODES), default="lead")
    parser.add_argument("--dry-run", action="store_true", help="무엇을 임베딩·갱신·삭제할지만 보여 준다")
    parser.add_argument("--no-prune", action="store_true", help="사라진 청크의 point를 지우지 않는다")
    args = parser.parse_args()

    from app.rag.preprocess import build_all, load_sources
    sources = [s for s in load_sources() if s["id"] in qdrant_store.QA_DOCS]
    chunks, _ = build_all(sources)
    db = client()
    try:
        report = ingest(chunks, db, args.collection, args.text_mode, prune=not args.no_prune,
                        dry_run=args.dry_run)
    finally:
        db.close()
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
