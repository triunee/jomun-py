"""[확장 WP1] 멱등 적재·스키마 확인·필터 검색 테스트. 임베딩 API를 부르지 않는다 (호출 수를 세는 로컬 해싱)."""
import copy

import pytest
from qdrant_client import QdrantClient

from app.rag import qdrant_store
from app.rag.embeddings import KoreanHashingEmbedding
from scripts import ext_qdrant_ingest as ext

COLLECTION = "test_ext_qa"


class CountingEmbed:
    def __init__(self, dim: int = 1024):
        self.inner, self.texts = KoreanHashingEmbedding(dim=dim), []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.texts += texts
        return self.inner(texts)


@pytest.fixture()
def db(tmp_path):
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    yield client
    client.close()


def _ids(db, query, embed, **filters):
    return [h["id"] for h in ext.search_hybrid_filtered(db, COLLECTION, query, embed.inner([query])[0],
                                                       limit=10, **filters)]


def test_second_ingest_embeds_and_writes_nothing(db, chunks):
    first = CountingEmbed()
    r1 = ext.ingest(chunks["chunks"], db, COLLECTION, embed=first, model="fake")
    assert (r1["created"], r1["count"], r1["embedded"], len(first.texts)) == (True, 395, 395, 395)
    before = _ids(db, "고영향 인공지능 정의", first)

    second = CountingEmbed()
    r2 = ext.ingest(chunks["chunks"], db, COLLECTION, embed=second, model="fake")
    assert (r2["created"], r2["count"], r2["embedded"], r2["upserted"], r2["deleted"]) == (False, 395, 0, 0, 0)
    assert second.texts == []
    assert _ids(db, "고영향 인공지능 정의", first) == before


def test_point_ids_match_team_store(db, chunks):
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(), model="fake")
    point = db.retrieve(COLLECTION, ids=[qdrant_store.point_id("ARTICLE_2_4")], with_payload=True)[0]
    assert point.payload["id"] == "ARTICLE_2_4"
    assert point.payload["text_mode"] == "lead" and point.payload["embed_model"] == "fake"


def test_only_changed_chunk_is_reembedded(db, chunks):
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(), model="fake")
    changed = copy.deepcopy(chunks["chunks"])
    target = next(c for c in changed if c["id"] == "ARTICLE_34_1")
    target["text"] += " (개정)"
    embed = CountingEmbed()
    report = ext.ingest(changed, db, COLLECTION, embed=embed, model="fake")
    assert (report["embedded"], report["upserted"], report["count"]) == (1, 1, 395)
    assert len(embed.texts) == 1 and "(개정)" in embed.texts[0]


def test_payload_only_change_reuses_vector(db, chunks):
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(), model="fake")
    changed = copy.deepcopy(chunks["chunks"])
    next(c for c in changed if c["id"] == "ARTICLE_34_1")["page"] = 999
    report = ext.ingest(changed, db, COLLECTION, embed=CountingEmbed(), model="fake")
    assert (report["embedded"], report["upserted"]) == (0, 1)


def test_removed_chunk_is_pruned(db, chunks):
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(), model="fake")
    fewer = [c for c in chunks["chunks"] if c["id"] != "ARTICLE_34_1"]
    report = ext.ingest(fewer, db, COLLECTION, embed=CountingEmbed(), model="fake")
    assert (report["deleted"], report["count"], report["embedded"]) == (1, 394, 0)


def test_model_change_reembeds_everything(db, chunks):
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(), model="fake")
    report = ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(), model="fake-v2")
    assert (report["embedded"], report["count"]) == (395, 395)


def test_dry_run_writes_nothing(db, chunks):
    report = ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(), model="fake", dry_run=True)
    assert report["embedded"] == 395 and not db.collection_exists(COLLECTION)


def test_schema_mismatch_is_not_overwritten(db, chunks):
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(dim=1024), model="fake")
    with pytest.raises(ext.SchemaMismatch):
        ext.ingest(chunks["chunks"], db, COLLECTION, embed=CountingEmbed(dim=512), model="fake-512")
    assert db.count(COLLECTION, exact=True).count == 395


def test_nolead_mode_differs_only_for_chunks_with_lead(chunks):
    lead = {p["pid"]: p for p in ext.plan_points(chunks["chunks"], "lead", "m")}
    nolead = {p["pid"]: p for p in ext.plan_points(chunks["chunks"], "nolead", "m")}
    differs = [pid for pid in lead if lead[pid]["dense_text"] != nolead[pid]["dense_text"]]
    with_lead = [c for c in chunks["chunks"] if c["doc"] in qdrant_store.QA_DOCS and c.get("lead")]
    assert len(differs) == len(with_lead) > 0
    assert all(lead[p]["lexical_text"] == nolead[p]["lexical_text"] for p in lead)


def test_filters_restrict_results(db, chunks):
    embed = CountingEmbed()
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=embed, model="fake")
    hits = ext.search_hybrid_filtered(db, COLLECTION, "안전성 확보 조치", embed.inner(["안전성 확보 조치"])[0],
                                      limit=10, article=34)
    assert hits and all(h["article"] == 34 for h in hits)
    decree = _ids(db, "국내대리인 지정 기준", embed, doc="DECREE")
    assert decree and all(i.startswith("DECREE_") for i in decree)
    assert ext.make_filter() is None


def test_article_filter_excludes_branch_articles(db, chunks):
    """'제22조'는 제22조의2·제22조의3을 포함하지 않는다 (가지조문은 다른 조문이다)."""
    embed = CountingEmbed()
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=embed, model="fake")
    plain = _ids(db, "인공지능연구소 설립", embed, doc="AIACT", article=22)
    assert plain and all(i.startswith("ARTICLE_22_") for i in plain)
    branch = _ids(db, "인공지능연구소 설립", embed, doc="AIACT", article=22, article_sub=2)
    assert branch and all(i.startswith("ARTICLE_22-2_") for i in branch)


def test_paragraph_filter(db, chunks):
    embed = CountingEmbed()
    ext.ingest(chunks["chunks"], db, COLLECTION, embed=embed, model="fake")
    hits = ext.search_hybrid_filtered(db, COLLECTION, "투자", embed.inner(["투자"])[0], limit=10,
                                      doc="AIACT", article=37, paragraph=3)
    assert [h["id"] for h in hits] == ["ARTICLE_37_3"]
