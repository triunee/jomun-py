"""search_hybrid의 RRF 동점 순서가 호출마다 같은지 검증한다 (로컬 모드, 외부 호출 없음)."""
import random
from types import SimpleNamespace

from qdrant_client import QdrantClient, models

from app.rag import qdrant_store


class _ShufflingClient:
    """동점을 매번 다른 순서로 돌려주던 Qdrant 서버 RRF를 흉내 낸다."""

    def __init__(self, points, seed):
        self.points, self.rng = points, random.Random(seed)
        self.limits = []

    def query_points(self, **kwargs):
        self.limits.append(kwargs["limit"])
        shuffled = list(self.points)
        self.rng.shuffle(shuffled)
        shuffled.sort(key=lambda p: -p.score)  # 안정 정렬이라 동점끼리는 섞인 순서가 남는다
        return SimpleNamespace(points=shuffled[:kwargs["limit"]])


def _points():
    # 0.21428573/0.21428572: 서버가 float32로 돌려준 같은 동점(1/7 + 1/14)
    scores = [0.5, 0.5, 0.5, 0.21428573, 0.21428572, 0.2, 0.2, 0.1]
    ids = ["C", "A", "B", "E", "D", "G", "F", "H"]
    return [SimpleNamespace(score=s, payload={"id": i}) for s, i in zip(scores, ids)]


def test_hybrid_tie_order_is_fixed_whatever_the_server_returns(monkeypatch):
    monkeypatch.setattr(qdrant_store, "ready", lambda: True)
    monkeypatch.setattr(qdrant_store, "dense_query", lambda q: [0.0])
    orders = set()
    for seed in range(20):
        fake = _ShufflingClient(_points(), seed)
        monkeypatch.setattr(qdrant_store, "client", lambda fake=fake: fake)
        orders.add(tuple(h["id"] for h in qdrant_store.search_hybrid("q", limit=5)))
        assert fake.limits == [max(5 * 2, 20) * 2]  # 합집합 전체를 받아 정렬한 뒤 자른다
    # float32 오차로 갈린 두 점수는 반올림으로 동점이 되어 id 순(D, E)으로 선다.
    assert orders == {("A", "B", "C", "D", "E")}


def test_hybrid_is_repeatable_on_local_qdrant(monkeypatch, tmp_path):
    db = QdrantClient(path=str(tmp_path / "q"))
    try:
        db.create_collection(
            "ties",
            vectors_config={qdrant_store.DENSE: models.VectorParams(size=2, distance=models.Distance.COSINE)},
            sparse_vectors_config={qdrant_store.SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        # 같은 벡터를 가진 점 6개: dense·sparse 순위가 모두 동점이라 RRF 점수도 같다.
        db.upsert("ties", points=[
            models.PointStruct(id=n, vector={qdrant_store.DENSE: [1.0, 0.0],
                                             qdrant_store.SPARSE: qdrant_store.lexical_vector("고영향 인공지능")},
                               payload={"id": f"ARTICLE_{9 - n}"}) for n in range(6)], wait=True)
        monkeypatch.setattr(qdrant_store, "QDRANT_COLLECTION", "ties")
        monkeypatch.setattr(qdrant_store, "client", lambda: db)
        monkeypatch.setattr(qdrant_store, "ready", lambda: True)
        monkeypatch.setattr(qdrant_store, "dense_query", lambda q: [1.0, 0.0])
        runs = [[h["id"] for h in qdrant_store.search_hybrid("고영향 인공지능", limit=4)] for _ in range(5)]
        assert all(run == runs[0] for run in runs)
        scores = [h["score"] for h in qdrant_store.search_hybrid("고영향 인공지능", limit=4)]
        assert scores == sorted(scores, reverse=True)
        # 점수가 같은 구간 안에서는 청크 id 오름차순이다.
        hits = qdrant_store.search_hybrid("고영향 인공지능", limit=6)
        for a, b in zip(hits, hits[1:]):
            if round(a["score"], 6) == round(b["score"], 6):
                assert a["id"] < b["id"]
    finally:
        db.close()
