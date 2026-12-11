"""[확장 WP4] Neo4j 그래프 저장소: 조문 관계, 청크 벡터, 관계 1단계 확장 검색.

- (:Provision) 노드와 관계는 팀 그래프(app.engine.graph.build_graph)의 조문↔조문 관계를 그대로 넣는다.
- (:Chunk) 노드는 Qdrant QA 컬렉션의 청크다. id는 Qdrant payload의 청크 ID와 같고, dense 벡터를 속성으로 둔다.
- 조문 노드와 청크는 두 가지 규칙으로 잇는다 (docs/ext/04_wp4_addendum.md).
    MAPS_LITERAL : 02_prereg 규칙 (같은 ID → 하위 청크)
    MAPS_ANCESTOR: 위 규칙 + 상위 청크로 올라가기
- 적재는 MERGE라 같은 입력으로 다시 적재해도 노드·관계 수가 같다.

접속 정보는 환경변수로 받는다. 비밀번호(NEO4J_PASSWORD)는 .env에 사용자가 넣고, 이 모듈은 출력하지 않는다.
"""
import os

from neo4j import Driver, GraphDatabase

import app.config  # noqa: F401  .env를 먼저 읽는다 (load_dotenv). 값은 출력하지 않는다

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://127.0.0.1:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
EXPAND_RELS = ("IMPLEMENTS", "SANCTION", "REFERS", "PART_OF")
MAP_RELS = {"literal": "MAPS_LITERAL", "ancestor": "MAPS_ANCESTOR"}
VECTOR_INDEX = "chunk_dense"
_REL_NAME_OK = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ_")


def driver() -> Driver:
    password = os.getenv("NEO4J_PASSWORD")
    if not password:
        raise RuntimeError("NEO4J_PASSWORD가 없다. .env에 직접 넣어 주세요 (docker-compose.neo4j.yml 참고)")
    return GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, password))


def chunk_map(node_id: str, chunk_ids: set[str], rule: str) -> list[str]:
    """조문 노드 ID → 청크 ID 목록. rule은 literal(02_prereg) 또는 ancestor(04 보충)."""
    if node_id in chunk_ids:
        return [node_id]
    children = sorted(c for c in chunk_ids if c.startswith(node_id + "_"))
    if children or rule == "literal":
        return children
    parts = node_id.split("_")
    while len(parts) > 1:
        parts = parts[:-1]
        parent = "_".join(parts)
        if parent in chunk_ids:
            return [parent]
    return []


def _rel(name: str) -> str:
    if not name or set(name) - _REL_NAME_OK:
        raise ValueError(f"관계 이름으로 쓸 수 없다: {name!r}")
    return name


def load(drv: Driver, chunks: list[dict], graph: dict, vectors: dict[str, list[float]]) -> dict:
    """청크·조문·관계·대응을 MERGE로 넣고 벡터 인덱스를 만든다. 반환값은 적재 뒤의 개수."""
    chunk_ids = {c["id"] for c in chunks}
    provisions = [n for n in graph["nodes"] if n["kind"] == "provision"]
    prov_ids = {n["id"] for n in provisions}
    edges = [e for e in graph["edges"] if e["source"] in prov_ids and e["target"] in prov_ids]
    dim = len(next(iter(vectors.values())))
    with drv.session() as s:
        s.run("CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE")
        s.run("CREATE CONSTRAINT provision_id IF NOT EXISTS FOR (p:Provision) REQUIRE p.id IS UNIQUE")
        s.run("UNWIND $rows AS r MERGE (c:Chunk {id: r.id}) "
              "SET c.doc = r.doc, c.ref_label = r.ref_label, c.embedding = r.embedding",
              rows=[{"id": c["id"], "doc": c["doc"], "ref_label": c["ref_label"], "embedding": vectors[c["id"]]}
                    for c in chunks])
        s.run("UNWIND $rows AS r MERGE (p:Provision {id: r.id}) SET p.doc = r.doc, p.label = r.label",
              rows=[{"id": n["id"], "doc": n["doc"], "label": n.get("label")} for n in provisions])
        for rel in sorted({e["type"] for e in edges}):
            s.run(f"UNWIND $rows AS r MATCH (a:Provision {{id: r.s}}), (b:Provision {{id: r.t}}) "
                  f"MERGE (a)-[:{_rel(rel)}]->(b)",
                  rows=[{"s": e["source"], "t": e["target"]} for e in edges if e["type"] == rel])
        for rule, rel in MAP_RELS.items():
            pairs = [{"p": n["id"], "c": c} for n in provisions for c in chunk_map(n["id"], chunk_ids, rule)]
            s.run(f"UNWIND $rows AS r MATCH (p:Provision {{id: r.p}}), (c:Chunk {{id: r.c}}) "
                  f"MERGE (p)-[:{_rel(rel)}]->(c)", rows=pairs)
        existing = s.run("SHOW INDEXES YIELD name, options WHERE name = $n RETURN options", n=VECTOR_INDEX).single()
        if existing is not None:
            have = existing["options"]["indexConfig"].get("vector.dimensions")
            if have != dim:  # 자동으로 지우지 않는다 (WP1의 SchemaMismatch와 같은 원칙)
                raise RuntimeError(f"벡터 인덱스 {VECTOR_INDEX}의 차원이 {have}인데 넣을 벡터는 {dim}차원이다")
        # 양자화를 끈다: Qdrant(원본 float 벡터)와 같은 순위를 내야 비교가 공정하다
        s.run(f"CREATE VECTOR INDEX {VECTOR_INDEX} IF NOT EXISTS FOR (c:Chunk) ON (c.embedding) "
              "OPTIONS {indexConfig: {`vector.dimensions`: $dim, `vector.similarity_function`: 'cosine', "
              "`vector.quantization.enabled`: false}}", dim=dim)
        s.run("CALL db.awaitIndexes(300)")
    return counts(drv)


def load_citations(drv: Driver, edges: list[tuple[str, str, str]]) -> dict:
    """청크 본문의 조문 인용을 (:Chunk)-[:CITES {kind}]->(:Chunk)로 MERGE한다 (scripts/ext_graph_citations.py)."""
    with drv.session() as s:
        s.run("UNWIND $rows AS r MATCH (a:Chunk {id: r.s}), (b:Chunk {id: r.t}) "
              "MERGE (a)-[c:CITES {kind: r.k}]->(b)",
              rows=[{"s": a, "t": b, "k": k} for a, b, k in edges])
    return counts(drv)


def expand_citations(drv: Driver, base_ids: list[str]) -> list[str]:
    """base 청크에서 CITES를 방향 없이 한 단계 따라간 이웃 청크 (base 제외, ID순)."""
    with drv.session() as s:
        return [r["id"] for r in s.run(
            "MATCH (c:Chunk)-[:CITES]-(n:Chunk) WHERE c.id IN $base AND NOT n.id IN $base "
            "RETURN DISTINCT n.id AS id ORDER BY id", base=list(base_ids))]


def expand_ranked(drv: Driver, seeds: list[str], exclude: list[str], query_vector: list[float],
                  cap: int = 3) -> list[str]:
    """seeds에서 한 단계 이웃(팀 관계는 상위 조각 대응, 원문 인용 CITES)을 질문 벡터와의 코사인으로 정렬해 cap개.

    질문과 무관한 허브 조각(예: 업무 위탁 목록처럼 이웃이 많은 조각)이 근거를 채우지 않도록 상한과 정렬을 둔다.
    """
    rels = "|".join(_rel(r) for r in EXPAND_RELS)
    query = (
        "MATCH (c:Chunk) WHERE c.id IN $seeds "
        "CALL (c) { "
        f"  MATCH (c)<-[:MAPS_ANCESTOR]-(:Provision)-[:{rels}]-(:Provision)-[:MAPS_ANCESTOR]->(n:Chunk) RETURN n "
        "  UNION "
        "  MATCH (c)-[:CITES]-(n:Chunk) RETURN n "
        "} "
        "WITH DISTINCT n WHERE NOT n.id IN $exclude "
        "RETURN n.id AS id, vector.similarity.cosine(n.embedding, $q) AS s ORDER BY s DESC, id LIMIT $cap")
    with drv.session() as s:
        return [r["id"] for r in s.run(query, seeds=list(seeds), exclude=list(exclude), q=query_vector, cap=cap)]


def counts(drv: Driver) -> dict:
    with drv.session() as s:
        labels = {r["label"]: r["n"] for r in s.run(
            "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n")}
        rels = {r["type"]: r["n"] for r in s.run(
            "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n")}
    return {"nodes": dict(sorted(labels.items())), "rels": dict(sorted(rels.items()))}


def expand(drv: Driver, base_ids: list[str], rule: str) -> list[str]:
    """base 청크에서 조문 관계(EXPAND_RELS)를 방향 없이 한 단계 따라간 이웃 청크 (base 제외, ID순)."""
    mapping = _rel(MAP_RELS[rule])
    rels = "|".join(_rel(r) for r in EXPAND_RELS)
    query = (f"MATCH (c:Chunk) WHERE c.id IN $base "
             f"MATCH (c)<-[:{mapping}]-(:Provision)-[:{rels}]-(:Provision)-[:{mapping}]->(n:Chunk) "
             f"WHERE NOT n.id IN $base RETURN DISTINCT n.id AS id ORDER BY id")
    with drv.session() as s:
        return [r["id"] for r in s.run(query, base=list(base_ids))]


def vector_search(drv: Driver, vector: list[float], k: int = 5, candidates: int = 100) -> list[dict]:
    """HNSW 근사 검색. k만 요청하면 탐색 범위가 좁아 진짜 최근접을 놓친다(WP4에서 확인).
    그래서 candidates개를 받아 점수순 상위 k를 돌려준다. 점수는 Neo4j 규약 (1 + cos) / 2."""
    with drv.session() as s:
        rows = [{"id": r["id"], "score": r["score"]} for r in s.run(
            f"CALL db.index.vector.queryNodes('{VECTOR_INDEX}', $n, $v) YIELD node, score "
            "RETURN node.id AS id, score", n=max(k, candidates), v=vector)]
    return sorted(rows, key=lambda h: (-h["score"], h["id"]))[:k]


def vector_search_exact(drv: Driver, vector: list[float], k: int = 5) -> list[dict]:
    """인덱스 없이 모든 청크와 코사인을 계산한다(395개라 가능). 점수는 (1 + cos) / 2로 맞춘다."""
    with drv.session() as s:
        return [{"id": r["id"], "score": r["score"]} for r in s.run(
            "MATCH (c:Chunk) WITH c, vector.similarity.cosine(c.embedding, $v) AS score "
            "RETURN c.id AS id, score ORDER BY score DESC, id LIMIT $k", v=vector, k=k)]
