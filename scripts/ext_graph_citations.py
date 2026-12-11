"""[확장 WP4 보강] 청크 본문의 조문 인용으로 청크 사이 관계를 뽑고, 커버리지를 센다. 검색·임베딩은 하지 않는다.

- 인용 규칙은 scripts/ext_heldout_draw.py의 정규식과 대응 함수(_refs, _hits)를 **바꾸지 않고** 그대로 쓴다.
  v2를 보고 다듬지 않기 위해서다. 그래서 v2 참조·위임 문항(같은 정규식으로 추첨)에 대한 연결 수는
  구조적으로 높게 나온다(순환성). 이 수치는 커버리지로만 보고하고 검색 효과로 해석하지 않는다.
- 관계 종류: 시행령 → 법 ("법 제N조…") = DECREE_CITES_LAW, 법 → 법 ("제N조…") = LAW_CITES_LAW.
  항·호까지 적힌 인용은 그 항·호의 청크로, 조까지만 적힌 인용은 그 조의 모든 청크로 잇는다.

실행: python -m scripts.ext_graph_citations [--load]   (--load는 Neo4j에 MERGE로 넣는다. QDRANT_URL 불필요)
결과: docs/ext/wp4/citations_coverage.json
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

from scripts import ext_heldout_draw as draw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "ext" / "wp4" / "citations_coverage.json"
HELDOUT = ROOT / "data" / "eval" / "qa_heldout_v2.jsonl"
TEAM_RELS = ("IMPLEMENTS", "SANCTION", "REFERS", "PART_OF")


# 시행령 본문의 "같은 법 제N조"는 바로 앞에 나온 다른 법률을 가리키는데, 추첨용 정규식(draw.DECREE_TO_LAW)은
# 그 안의 "법 제N조"를 이 법의 조문으로 읽었다(2026-12-12 발견. 예: DECREE_2_3 → 법 제11조).
# 그래프용 규칙에서는 "같은 " 뒤의 "법 제N조"를 뺀다. 봉인한 v2 추첨 스크립트와 이미 실행한 v3 추첨은 그대로 두고,
# v3 추첨을 다시 돌릴 때 같은 결과가 나오도록 legacy=True로 옛 규칙을 고를 수 있게 한다.
DECREE_TO_LAW_FIXED = re.compile(r"(?<![」\w])(?<!같은 )법 제(\d+)조(?:의(\d+))?(?:제(\d+)항)?(?:제(\d+)호(?:의(\d+))?)?")


def citation_edges(chunks: list[dict], legacy: bool = False) -> list[tuple[str, str, str]]:
    """(인용하는 청크, 인용된 청크, 종류) 목록. 자기 자신과 같은 조 안의 인용은 뺀다.
    legacy=True면 추첨에 쓴 옛 규칙("같은 법 제N조" 오탐 포함)을 쓴다."""
    law = [c for c in chunks if c["doc"] == "AIACT"]
    law_articles = {(c["article"], c["article_sub"]) for c in law}
    out = set()
    for c in chunks:
        own = (c["article"], c["article_sub"])
        if c["doc"] == "AIACT":
            refs = [r for r in draw._refs(draw.INTERNAL_REF, c["text"]) if r[:2] in law_articles and r[:2] != own]
            kind = "LAW_CITES_LAW"
        else:
            refs = draw._refs(draw.DECREE_TO_LAW if legacy else DECREE_TO_LAW_FIXED, c["text"])
            kind = "DECREE_CITES_LAW"
        for ref in refs:
            for t in law:
                if t["id"] != c["id"] and draw._hits(ref, t):
                    out.add((c["id"], t["id"], kind))
    return sorted(out)


def team_pairs(chunk_ids: set[str]) -> set[frozenset]:
    from app.engine.graph import build_graph
    from app.rag.graph_store import chunk_map
    g = build_graph()
    prov = {n["id"] for n in g["nodes"] if n["kind"] == "provision"}
    pairs = set()
    for e in g["edges"]:
        if e["type"] in TEAM_RELS and e["source"] in prov and e["target"] in prov:
            for a in chunk_map(e["source"], chunk_ids, "ancestor"):
                for b in chunk_map(e["target"], chunk_ids, "ancestor"):
                    if a != b:
                        pairs.add(frozenset((a, b)))
    return pairs


def coverage(chunks: list[dict], edges: list[tuple[str, str, str]]) -> dict:
    ids = {c["id"] for c in chunks}
    cite = {frozenset((a, b)) for a, b, _ in edges}
    team = team_pairs(ids)
    union = cite | team
    touched = lambda pairs: {x for p in pairs for x in p}
    degree = Counter(x for p in cite for x in p)
    cases = [json.loads(l) for l in HELDOUT.read_text(encoding="utf-8").splitlines() if l.strip()]
    ref = [c for c in cases if c["type"] == "reference"]

    def linked(pairs):
        return sorted(c["id"] for c in ref if frozenset(c["gold_ids"]) in pairs)

    return {
        "chunks": len(ids),
        "pairs": {"team": len(team), "citations": len(cite), "overlap": len(team & cite), "union": len(union)},
        "edges_by_kind": dict(Counter(k for _, _, k in edges)),
        "chunks_with_any_relation": {"team": len(touched(team)), "citations": len(touched(cite)),
                                     "union": len(touched(union))},
        "citation_degree_max": max(degree.values()) if degree else 0,
        "citation_degree_top5": degree.most_common(5),
        "v2_reference_gold_pair_directly_linked": {
            "note": "v2 참조·위임 문항은 같은 정규식으로 추첨했으므로 citations 값은 구조적으로 높다(순환성). 검색 효과가 아니다",
            "team": linked(team), "citations": linked(cite), "union": linked(union)},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--load", action="store_true", help="Neo4j에 (:Chunk)-[:CITES {kind}]->(:Chunk)로 MERGE")
    args = parser.parse_args()
    chunks = draw.load()
    edges = citation_edges(chunks)
    result = coverage(chunks, edges)
    if args.load:
        from app.rag import graph_store
        drv = graph_store.driver()
        try:
            with drv.session() as session:  # 규칙이 바뀌면 사라진 관계가 남지 않도록 CITES만 지우고 다시 넣는다(다시 만들 수 있는 파생 데이터)
                result["cites_deleted"] = session.run("MATCH ()-[c:CITES]->() DELETE c RETURN count(c) AS n").single()["n"]
            result["neo4j_after_load"] = graph_store.load_citations(drv, edges)
        finally:
            drv.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "citation_degree_top5"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
