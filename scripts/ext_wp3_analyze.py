"""[확장 WP3] held-out v2 결과를 사전 등록(docs/ext/02_prereg.md 4절)대로 집계한다. 검색은 다시 돌리지 않는다.

입력: docs/ext/wp3/의 결과 JSON 세 개와 개발 12문항 값(docs/ext/wp1/server_tiefix/)
출력: docs/ext/wp3/analysis.json, 표 출력

- 지표: Hit@1/3/5, MRR(상위 5 기준), all_gold@5, gold_coverage@5. 정답 없음(no_answer)은 분모에서 뺀다.
- 짝 부트스트랩: 같은 질문끼리 짝지어 10,000번 다시 뽑아 차이의 95% 구간을 낸다(seed 20261128).
"""
import json
import random
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
W = ROOT / "docs" / "ext" / "wp3"
HELDOUT = ROOT / "data" / "eval" / "qa_heldout_v2.jsonl"
DEV = ROOT / "docs" / "ext" / "wp1" / "server_tiefix" / "evaluate_qa__ai_basic_law_qa.json"
STAGES = ("dense", "sparse", "hybrid", "hybrid_multi", "hybrid_rerank")
TYPES = ("reference", "term", "paraphrase", "number")
SEED, N_BOOT = 20261128, 10_000


def per_question(top5: list[str], gold: list[str]) -> dict:
    rank = next((i for i, c in enumerate(top5[:5], 1) if c in gold), None)
    return {"rr": 1 / rank if rank else 0.0, "h1": float(rank == 1), "h3": float(bool(rank) and rank <= 3),
            "h5": float(bool(rank)), "all5": float(set(gold) <= set(top5[:5])),
            "cov5": len(set(gold) & set(top5[:5])), "n_gold": len(set(gold))}


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    return {"n": n, "hit@1": round(sum(r["h1"] for r in rows) / n, 3), "hit@3": round(sum(r["h3"] for r in rows) / n, 3),
            "hit@5": round(sum(r["h5"] for r in rows) / n, 3), "mrr": round(sum(r["rr"] for r in rows) / n, 3),
            "all_gold@5": round(sum(r["all5"] for r in rows) / n, 3),
            "gold_coverage@5": round(sum(r["cov5"] for r in rows) / sum(r["n_gold"] for r in rows), 3)}


def bootstrap(a: list[float], b: list[float]) -> dict:
    """b - a 의 평균 차이와 95% 구간 (같은 질문끼리 짝)."""
    rng = random.Random(SEED)
    n = len(a)
    diffs = [y - x for x, y in zip(a, b)]
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(N_BOOT))
    lo, hi = means[int(0.025 * N_BOOT)], means[int(0.975 * N_BOOT) - 1]
    verdict = "바꿀 근거 있음" if lo > 0 else ("더 나쁨을 확인" if hi < 0 else "차이를 확인하지 못함")
    return {"n": n, "diff": round(sum(diffs) / n, 3), "ci95": [round(lo, 3), round(hi, 3)], "판정": verdict}


def main() -> None:
    cases = {c["id"]: c for c in map(json.loads, HELDOUT.read_text(encoding="utf-8").splitlines()) if c}
    eligible = [i for i, c in cases.items() if c["gold_ids"]]
    lists: dict[str, dict[str, list[str]]] = {}   # 조건 -> 질문 id -> 상위 5

    m = json.loads((W / "heldout_v2__ai_basic_law_qa.json").read_text(encoding="utf-8"))
    for s in STAGES:
        lists[f"M.{s}"] = {c["id"]: c[f"{s}_ids"] for c in m["cases"]}
    a1 = json.loads((W / "heldout_v2__ai_basic_law_qa_nolead.json").read_text(encoding="utf-8"))
    for s in ("dense", "hybrid"):
        lists[f"A1.{s}"] = {c["id"]: c[f"{s}_ids"] for c in a1["cases"]}
    a2 = json.loads((W / "bm25_heldout_v2__ai_basic_law_qa.json").read_text(encoding="utf-8"))
    for name in a2["cases"][0]["top5"]:
        lists[f"A2.{name}"] = {c["id"]: c["top5"][name] for c in a2["cases"]}

    pq = {cond: {i: per_question(lst[i], cases[i]["gold_ids"]) for i in eligible} for cond, lst in lists.items()}
    table = {cond: {"all": summarize(list(v.values())),
                    **{t: summarize([v[i] for i in eligible if cases[i]["type"] == t]) for t in TYPES}}
             for cond, v in pq.items()}

    def cmp(a: str, b: str, key: str, subset: list[str]) -> dict:
        return {"a": a, "b": b, "metric": key,
                **bootstrap([pq[a][i][key] for i in subset], [pq[b][i][key] for i in subset])}

    ref = [i for i in eligible if cases[i]["type"] == "reference"]
    comparisons = [
        cmp("M.dense", "M.hybrid", "rr", eligible), cmp("M.sparse", "M.hybrid", "rr", eligible),
        cmp("M.hybrid", "M.hybrid_multi", "rr", eligible), cmp("M.hybrid_multi", "M.hybrid_rerank", "rr", eligible),
        cmp("M.hybrid", "M.hybrid_rerank", "rr", eligible),
        cmp("M.hybrid", "M.hybrid_rerank", "all5", ref), cmp("M.hybrid_multi", "M.hybrid_rerank", "all5", ref),
        cmp("A1.dense", "M.dense", "rr", eligible), cmp("A1.hybrid", "M.hybrid", "rr", eligible),
        cmp("A2.current_hybrid", "A2.bm25_kiwi_hybrid", "rr", eligible),
    ]

    dev = json.loads(DEV.read_text(encoding="utf-8"))
    overfit = {s: {"dev12_mrr": dev[s]["mrr"], "heldout_mrr": table[f"M.{s}"]["all"]["mrr"],
                   "drop": round(dev[s]["mrr"] - table[f"M.{s}"]["all"]["mrr"], 3)} for s in STAGES}

    top1 = json.loads((W / "heldout_v2__ai_basic_law_qa.top1.json").read_text(encoding="utf-8"))
    qid = {c["question"]: i for i, c in cases.items()}
    no_answer = {}
    for s in STAGES:
        pts = [(cases[qid[t["question"]]]["type"], t["top1_score"]) for t in top1 if t["stage"] == s]
        na = [x for t, x in pts if t == "no_answer" and x is not None]
        ans = [x for t, x in pts if t != "no_answer" and x is not None]
        no_answer[s] = {"no_answer_top1": [round(x, 4) for x in na],
                        "answerable_top1_median": round(statistics.median(ans), 4) if ans else None,
                        "answerable_top1_min": round(min(ans), 4) if ans else None}

    out = {"questions": len(cases), "retrieval_evaluated": len(eligible),
           "type_counts": {t: sum(cases[i]["type"] == t for i in eligible) for t in TYPES},
           "table": table, "comparisons": comparisons, "overfit": overfit, "no_answer_scores": no_answer,
           "bootstrap": {"n": N_BOOT, "seed": SEED, "paired": True, "ci": "percentile 95%"}}
    (W / "analysis.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    keys = ("hit@1", "hit@3", "hit@5", "mrr", "all_gold@5")
    print("조건 | 전체 " + " ".join(keys) + " | reference all_gold@5 | term mrr | paraphrase mrr | number mrr")
    for cond, t in table.items():
        print(cond, "|", " ".join(str(t["all"][k]) for k in keys), "|", t["reference"]["all_gold@5"], "|",
              t["term"]["mrr"], "|", t["paraphrase"]["mrr"], "|", t["number"]["mrr"])
    for c in comparisons:
        print("비교", c["a"], "→", c["b"], c["metric"], c["diff"], c["ci95"], c["판정"])
    print("과적합", overfit)
    print("정답없음", no_answer)


if __name__ == "__main__":
    main()
