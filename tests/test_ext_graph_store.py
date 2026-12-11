"""[확장 WP4] 그래프 저장소 테스트. 대응 규칙은 Neo4j 없이, 적재·확장은 Neo4j가 있을 때만 확인한다."""
import os

import pytest

from app.rag import graph_store as gs

CHUNKS = {"ARTICLE_34_1", "ARTICLE_43_1", "ARTICLE_2_4_GA", "ARTICLE_2_4_NA", "ARTICLE_2_4", "DECREE_27_3"}


def test_literal_rule_matches_prereg():
    assert gs.chunk_map("ARTICLE_34_1", CHUNKS, "literal") == ["ARTICLE_34_1"]
    assert gs.chunk_map("ARTICLE_2", CHUNKS, "literal") == ["ARTICLE_2_4", "ARTICLE_2_4_GA", "ARTICLE_2_4_NA"]
    assert gs.chunk_map("ARTICLE_34_1_1", CHUNKS, "literal") == []  # 02_prereg의 빈틈


def test_ancestor_rule_climbs_to_parent_chunk():
    assert gs.chunk_map("ARTICLE_34_1_1", CHUNKS, "ancestor") == ["ARTICLE_34_1"]
    assert gs.chunk_map("ARTICLE_34_1", CHUNKS, "ancestor") == ["ARTICLE_34_1"]
    assert gs.chunk_map("PIPA_23_1", CHUNKS, "ancestor") == []  # 다른 법률 노드는 무시
    # 하위 청크가 있으면 올라가지 않는다
    assert gs.chunk_map("ARTICLE_2", CHUNKS, "ancestor") == ["ARTICLE_2_4", "ARTICLE_2_4_GA", "ARTICLE_2_4_NA"]


def test_relation_names_are_whitelisted():
    with pytest.raises(ValueError):
        gs._rel("REFERS]->(x) DETACH DELETE x //")
    assert gs._rel("SANCTION") == "SANCTION"


def test_citation_edges_follow_text_references():
    from scripts.ext_graph_citations import citation_edges
    base = {"article_sub": None, "paragraph": None, "ref_label": ""}
    chunks = [
        {**base, "id": "ARTICLE_34_1", "doc": "AIACT", "article": 34, "paragraph": 1, "text": "다음 각 호의 조치를 이행하여야 한다."},
        {**base, "id": "ARTICLE_34_3", "doc": "AIACT", "article": 34, "paragraph": 3, "text": "제34조제1항에 따른 조치를 이행한 것으로 본다."},
        {**base, "id": "ARTICLE_43_1", "doc": "AIACT", "article": 43, "paragraph": 1, "text": "제34조제1항을 위반한 자"},
        {**base, "id": "ARTICLE_41_1", "doc": "AIACT", "article": 41, "paragraph": 1, "text": "「형법」 제34조에 따른 벌칙"},
        {**base, "id": "DECREE_27_2", "doc": "DECREE", "article": 27, "paragraph": 2, "text": "법 제34조제1항 각 호의 조치"},
    ]
    edges = citation_edges(chunks)
    assert ("ARTICLE_43_1", "ARTICLE_34_1", "LAW_CITES_LAW") in edges
    assert ("DECREE_27_2", "ARTICLE_34_1", "DECREE_CITES_LAW") in edges
    assert not any(a == "ARTICLE_41_1" for a, _, _ in edges)   # 다른 법률(「형법」) 인용은 세지 않는다
    assert not any(a == "ARTICLE_34_3" for a, _, _ in edges)   # 같은 조 안의 인용은 뺀다


def test_citation_edges_skip_same_law_of_other_statute():
    """시행령의 "「다른 법」 … 같은 법 제N조"는 이 법의 제N조가 아니다 (2026-12-12 수정)."""
    from scripts.ext_graph_citations import citation_edges
    base = {"article_sub": None, "paragraph": None, "ref_label": "", "doc": "AIACT"}
    chunks = [
        {**base, "id": "ARTICLE_11_1", "article": 11, "paragraph": 1, "text": "센터를 지정할 수 있다."},
        {**base, "id": "DECREE_2_3", "doc": "DECREE", "article": 2,
         "text": "「방위산업기술 보호법」 제2조제1호에 따른 방위산업기술의 보호와 같은 법 제11조에 따른 조사"},
    ]
    assert citation_edges(chunks) == []
    assert citation_edges(chunks, legacy=True) == [("DECREE_2_3", "ARTICLE_11_1", "DECREE_CITES_LAW")]


def _neo4j():
    if not os.getenv("NEO4J_PASSWORD"):
        pytest.skip("NEO4J_PASSWORD 없음")
    try:
        drv = gs.driver()
        drv.verify_connectivity()
        return drv
    except Exception as exc:  # 서버가 없으면 건너뛴다 (CI)
        pytest.skip(f"Neo4j 접속 불가: {exc}")


def test_load_is_idempotent_and_expands(monkeypatch):
    monkeypatch.setenv("NEO4J_URI", os.getenv("NEO4J_URI", gs.NEO4J_URI))
    drv = _neo4j()
    with drv.session() as s:
        has_data = s.run("MATCH (n) RETURN count(n) AS n").single()["n"] > 0
    if has_data:  # 실제 적재본을 지우지 않도록 try/finally에 들어가기 전에 멈춘다
        drv.close()
        pytest.skip("Neo4j에 이미 데이터가 있다 (이 테스트는 빈 DB에서만 돌고, 끝나면 DB를 비운다)")
    try:
        chunks = [{"id": c, "doc": "AIACT", "ref_label": c} for c in sorted(CHUNKS)]
        vectors = {c: [1.0, float(i), 0.0] for i, c in enumerate(sorted(CHUNKS))}
        graph = {"nodes": [{"id": "ARTICLE_34_1_1", "kind": "provision", "doc": "AIACT"},
                           {"id": "ARTICLE_43_1", "kind": "provision", "doc": "AIACT"}],
                 "edges": [{"source": "ARTICLE_34_1_1", "target": "ARTICLE_43_1", "type": "SANCTION"}]}
        first = gs.load(drv, chunks, graph, vectors)
        assert gs.load(drv, chunks, graph, vectors) == first
        assert gs.expand(drv, ["ARTICLE_34_1"], "literal") == []
        assert gs.expand(drv, ["ARTICLE_34_1"], "ancestor") == ["ARTICLE_43_1"]
        assert gs.expand(drv, ["ARTICLE_43_1"], "ancestor") == ["ARTICLE_34_1"]  # 방향 없이
        before = gs.load_citations(drv, [("ARTICLE_43_1", "ARTICLE_34_1", "LAW_CITES_LAW")])
        assert gs.load_citations(drv, [("ARTICLE_43_1", "ARTICLE_34_1", "LAW_CITES_LAW")]) == before
        assert gs.expand_citations(drv, ["ARTICLE_34_1"]) == ["ARTICLE_43_1"]
    finally:  # 이 테스트가 만든 것만 지운다 (빈 DB에서 시작했음을 위에서 확인함)
        with drv.session() as s:
            s.run("MATCH (n) DETACH DELETE n")
            s.run(f"DROP INDEX {gs.VECTOR_INDEX} IF EXISTS")
            s.run("DROP CONSTRAINT chunk_id IF EXISTS")
            s.run("DROP CONSTRAINT provision_id IF EXISTS")
        drv.close()
