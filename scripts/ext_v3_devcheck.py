"""[확장] 검색 개선판을 개발 데이터(개발 12문항 + held-out v2)로 확인한다. 탐색용이며 확인용 결과가 아니다.

v2는 WP3·WP4에서 등록 조건을 모두 썼으므로 이제 개발 데이터다. 여기서 본 결과로 코드를 다듬고,
코드를 고정한 뒤 새 held-out v3로 한 번 측정한다.

실행: QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_v3_devcheck --out docs/ext/v3dev/dev_check.json
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETS = {"dev12": ROOT / "data" / "eval" / "qa_golden.jsonl", "v2": ROOT / "data" / "eval" / "qa_heldout_v2.jsonl"}


def rr(ids, gold):
    r = next((i for i, c in enumerate(ids[:5], 1) if c in gold), None)
    return 1 / r if r else 0.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "ext" / "v3dev" / "dev_check.json")
    args = parser.parse_args()
    from app.rag import qa_search, qdrant_store
    from app.rag.qa_retriever import retrieve

    conds = [("rerank", "ai_basic_law_qa"), ("hybrid", "ai_basic_law_qa"), ("improved", "ai_basic_law_qa"),
             ("hybrid", "ai_basic_law_qa_numidx"), ("improved", "ai_basic_law_qa_numidx")]
    out = {"note": "탐색용(개발 데이터). 확인용 결과가 아니다", "sets": {}}
    for name, path in SETS.items():
        cases = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        cases = [c for c in cases if c["gold_ids"]]
        rows = {}
        for m, coll in conds:
            qdrant_store.QDRANT_COLLECTION = coll
            key = f"{m}@{coll}"
            per = []
            for c in cases:
                q = c["question"]
                if m == "rerank":
                    ids = [h["id"] for h in retrieve(q, limit=5)]
                else:
                    ids = [h["id"] for h in qa_search.ranking(q, use_numbers=(m == "improved"))][:8]
                per.append({"id": c["id"], "type": c.get("type"), "top": ids[:5], "top8": ids[:8],
                            "rr": rr(ids, c["gold_ids"]), "all5": set(c["gold_ids"]) <= set(ids[:5])})
            rows[key] = per
        # 그래프: improved@numidx 상위 5 + 그래프 이웃(최대 3) 대 같은 순위표의 상위 8
        qdrant_store.QDRANT_COLLECTION = "ai_basic_law_qa_numidx"
        graph = []
        for c, base in zip(cases, rows["improved@ai_basic_law_qa_numidx"]):
            extra = qa_search.graph_extra_ids(c["question"], base["top"])
            graph.append({"id": c["id"], "type": c.get("type"), "extra": extra,
                          "all_E": set(c["gold_ids"]) <= set(base["top"] + extra),
                          "all_B8": set(c["gold_ids"]) <= set(base["top8"][:5 + len(extra)])})
        summary = {}
        for key, per in rows.items():
            summary[key] = {"mrr": round(sum(p["rr"] for p in per) / len(per), 3),
                            "all_gold@5": round(sum(p["all5"] for p in per) / len(per), 3)}
            for t in sorted({p["type"] for p in per if p["type"]}):
                sub = [p for p in per if p["type"] == t]
                summary[key][f"mrr_{t}"] = round(sum(p["rr"] for p in sub) / len(sub), 3)
        ref = [g for g in graph if g["type"] == "reference"] or graph
        summary["graph(improved@numidx)"] = {
            "reference_all_E": round(sum(g["all_E"] for g in ref) / len(ref), 3),
            "reference_all_B_same_size": round(sum(g["all_B8"] for g in ref) / len(ref), 3),
            "mean_extra": round(sum(len(g["extra"]) for g in graph) / len(graph), 2)}
        out["sets"][name] = {"summary": summary, "rows": rows, "graph": graph}
        print(name, json.dumps(summary, ensure_ascii=False))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=list) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
