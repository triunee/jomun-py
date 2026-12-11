"""[확장] held-out v3로 사전 등록(docs/ext/06_prereg_v3.md 3절)의 조건 C0~C3를 한 번 실행한다.

C0 rerank   : qa_retriever.retrieve(질문, limit=5)  (현재 /ask 기본 경로)
C1 hybrid   : qa_search.ranking(질문, use_numbers=False) 상위 5
C2 improved : qa_search.ranking(질문, use_numbers=True) 상위 5
C3 graph    : C2 상위 5 + qa_search.graph_extra_ids(질문, C2 상위 5) (이웃 최대 3)
비교용 C2@k : C2 순위표의 상위 k, k = 5 + |이웃| (같은 순위표를 자르므로 단조)

실행 전에 Qdrant 컬렉션 지문을 확인하고, 결과 파일이 있으면 실행하지 않는다.
실행: QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_v3_run --out docs/ext/v3/run_v3.json
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELDOUT = ROOT / "data" / "eval" / "qa_heldout_v3.jsonl"
COLLECTION = "ai_basic_law_qa"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--gold", type=Path, default=HELDOUT)
    parser.add_argument("--allow-existing", action="store_true", help="개발 문항 확인용. held-out에는 쓰지 않는다")
    args = parser.parse_args()
    out = args.out if args.out.is_absolute() else ROOT / args.out
    if out.exists() and not args.allow_existing:
        sys.exit(f"{out}가 이미 있다. 등록 조건은 한 번만 실행한다")
    if args.allow_existing and args.gold.resolve() == HELDOUT.resolve():
        sys.exit("--allow-existing은 held-out에 쓰지 않는다")
    os.environ["QDRANT_COLLECTION"] = COLLECTION
    os.environ.pop("QA_RETRIEVAL_MODE", None)
    from scripts.ext_wp3_run import check_fingerprint
    fp = check_fingerprint(COLLECTION)
    print("지문 일치", fp, flush=True)

    from app.rag import graph_store, qa_search, qdrant_store
    from app.rag.qa_retriever import retrieve
    cases = [json.loads(l) for l in args.gold.read_text(encoding="utf-8").splitlines() if l.strip()]
    rows = []
    for i, c in enumerate(cases, 1):
        q = c["question"]
        c0 = [h["id"] for h in retrieve(q, limit=5)]
        r1 = qa_search.ranking(q, use_numbers=False)
        r2 = qa_search.ranking(q, use_numbers=True)
        c2 = [h["id"] for h in r2]
        extra = qa_search.graph_extra_ids(q, c2[:5])
        rows.append({"id": c["id"], "type": c.get("type"), "question": q, "gold_ids": c["gold_ids"],
                     "C0": c0, "C1": [h["id"] for h in r1][:10], "C2": c2[:10], "C3_extra": extra,
                     "k": 5 + len(extra), "C2_at_k": c2[:5 + len(extra)],
                     "numbers_parsed": qa_search.parse_refs(q),
                     "top1_score_C1": r1[0]["score"] if r1 else None})
        print(f"{i}/{len(cases)} {c['id']} +{len(extra)}", flush=True)
    drv = qa_search._graph_driver()
    result = {"collection": COLLECTION, "fingerprint": fp, "graph_counts": graph_store.counts(drv),
              "graph": {"seeds": qa_search.GRAPH_SEEDS, "cap": qa_search.GRAPH_CAP},
              "hybrid_depth": qa_search.HYBRID_DEPTH, "cases": rows}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("저장", out)


if __name__ == "__main__":
    main()
