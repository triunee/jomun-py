"""[확장 WP4] 조건 G / G'를 한 번씩 실행한다 (docs/ext/02_prereg.md 3절, docs/ext/04_wp4_addendum.md).

실행: QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_wp4_run --rule literal  --out docs/ext/wp4/graph_literal.json
      QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_wp4_run --rule ancestor --out docs/ext/wp4/graph_ancestor.json

질문마다 기록하는 것
- B    : retrieve(질문, limit=5)  (현재 /ask 검색, WP3 조건 M의 hybrid_rerank와 같은 함수·설정)
- 이웃 : Neo4j에서 B의 청크로부터 IMPLEMENTS·SANCTION·REFERS·PART_OF를 방향 없이 한 단계
- E    : B + 이웃 (집합)
- B@k  : retrieve(질문, limit=k), k = min(|E|, 50)

실행 전에 Qdrant 컬렉션 지문을 확인하고, 출력 파일이 이미 있으면 멈춘다.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELDOUT = ROOT / "data" / "eval" / "qa_heldout_v2.jsonl"
WP3_M = ROOT / "docs" / "ext" / "wp3" / "heldout_v2__ai_basic_law_qa.json"
COLLECTION = "ai_basic_law_qa"
K_MAX = 50


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rule", choices=["literal", "ancestor"], required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--gold", type=Path, default=HELDOUT)
    parser.add_argument("--allow-existing", action="store_true", help="개발 문항 확인용. held-out에는 쓰지 않는다")
    args = parser.parse_args()
    out = args.out if args.out.is_absolute() else ROOT / args.out
    if out.exists() and not args.allow_existing:
        sys.exit(f"{out}가 이미 있다. 등록 조건은 한 번만 실행한다")
    if args.allow_existing and args.gold.resolve() == HELDOUT.resolve():
        sys.exit("--allow-existing은 held-out에 쓰지 않는다")
    os.environ["QDRANT_COLLECTION"] = COLLECTION  # app.config를 import하기 전에 정한다

    from scripts.ext_wp3_run import check_fingerprint
    fp = check_fingerprint(COLLECTION)
    print("지문 일치", fp, flush=True)

    from app.rag import graph_store
    from app.rag.qa_retriever import retrieve

    cases = [json.loads(l) for l in args.gold.read_text(encoding="utf-8").splitlines() if l.strip()]
    wp3 = {}
    if args.gold.resolve() == HELDOUT.resolve():
        wp3 = {c["id"]: c["hybrid_rerank_ids"] for c in json.loads(WP3_M.read_text(encoding="utf-8"))["cases"]}
    drv = graph_store.driver()
    try:
        graph_counts = graph_store.counts(drv)
        rows = []
        for i, case in enumerate(cases, 1):
            q = case["question"]
            base = [h["id"] for h in retrieve(q, limit=5)]
            neighbors = graph_store.expand(drv, base, args.rule)
            expanded = base + neighbors
            k = min(len(expanded), K_MAX)
            base_k = base if k == 5 else [h["id"] for h in retrieve(q, limit=k)]
            rows.append({"id": case["id"], "type": case.get("type"), "question": q, "gold_ids": case["gold_ids"],
                         "B": base, "neighbors": neighbors, "E": expanded, "k": k, "B_at_k": base_k,
                         "B_matches_wp3": (base == wp3[case["id"]]) if wp3 else None})
            print(f"{i}/{len(cases)} {case['id']} |B|=5 +{len(neighbors)} k={k}", flush=True)
    finally:
        drv.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    result = {"rule": args.rule, "collection": COLLECTION, "fingerprint": fp, "graph_counts": graph_counts,
              "relations": list(graph_store.EXPAND_RELS), "k_max": K_MAX, "cases": rows}
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("B가 WP3 hybrid_rerank와 같은 문항:", sum(bool(r["B_matches_wp3"]) for r in rows), "/", len(rows))


if __name__ == "__main__":
    main()
