"""[확장] v3 결과를 사전 등록(docs/ext/06_prereg_v3.md 4절)대로 집계한다. 검색은 다시 돌리지 않는다.

입력: docs/ext/v3/run_v3.json   출력: docs/ext/v3/analysis.json, 표 출력
- 지표(정답 없음 제외): Hit@1/3/5, MRR(상위 5), all_gold@5. 유형별, 번호(direct+indirect)·비번호 묶음
- 짝 부트스트랩 10,000회, seed 20261211, 백분위 95% 구간
"""
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V3 = ROOT / "docs" / "ext" / "v3"
SEED, N = 20261211, 10_000
NUMBER = {"number_direct", "number_indirect"}


def per_q(ids: list[str], gold: list[str]) -> dict:
    r = next((i for i, c in enumerate(ids[:5], 1) if c in gold), None)
    return {"rr": 1 / r if r else 0.0, "h1": float(r == 1), "h3": float(bool(r) and r <= 3), "h5": float(bool(r)),
            "all5": float(set(gold) <= set(ids[:5]))}


def summ(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    return {"n": n, **{k: round(sum(r[k] for r in rows) / n, 3) for k in ("h1", "h3", "h5", "rr", "all5")}}


def boot(a: list[float], b: list[float]) -> dict:
    rng = random.Random(SEED)
    n = len(a)
    d = [y - x for x, y in zip(a, b)]
    means = sorted(sum(d[rng.randrange(n)] for _ in range(n)) / n for _ in range(N))
    lo, hi = means[int(0.025 * N)], means[int(0.975 * N) - 1]
    verdict = "개선 확인" if lo > 0 else ("나빠짐 확인" if hi < 0 else "차이를 확인하지 못함")
    return {"n": n, "diff": round(sum(d) / n, 3), "ci95": [round(lo, 3), round(hi, 3)], "판정": verdict}


def main() -> None:
    data = json.loads((V3 / "run_v3.json").read_text(encoding="utf-8"))
    cases = [c for c in data["cases"] if c["gold_ids"]]
    pq = {cond: {c["id"]: per_q(c[cond], c["gold_ids"]) for c in cases} for cond in ("C0", "C1", "C2")}
    groups = {"all": cases, "number": [c for c in cases if c["type"] in NUMBER],
              "non_number": [c for c in cases if c["type"] not in NUMBER]}
    for t in sorted({c["type"] for c in cases}):
        groups[t] = [c for c in cases if c["type"] == t]
    table = {cond: {g: summ([pq[cond][c["id"]] for c in cs]) for g, cs in groups.items()} for cond in pq}

    def cmp(a, b, g, key="rr"):
        cs = groups[g]
        return {"a": a, "b": b, "group": g, "metric": key,
                **boot([pq[a][c["id"]][key] for c in cs], [pq[b][c["id"]][key] for c in cs])}

    primary = [cmp("C0", "C2", "all"), cmp("C0", "C1", "all"), cmp("C1", "C2", "number"), cmp("C1", "C2", "non_number")]
    ref = groups["reference"]
    allE = lambda c: float(set(c["gold_ids"]) <= set(c["C2"][:5] + c["C3_extra"]))
    allBk = lambda c: float(set(c["gold_ids"]) <= set(c["C2_at_k"]))
    graph = {"reference_all_E": round(sum(map(allE, ref)) / len(ref), 3),
             "reference_all_C2_at_k": round(sum(map(allBk, ref)) / len(ref), 3),
             "mean_extra": round(sum(len(c["C3_extra"]) for c in data["cases"]) / len(data["cases"]), 2),
             "compare_reference": boot([allBk(c) for c in ref], [allE(c) for c in ref]),
             "compare_number_indirect": boot([allBk(c) for c in groups["number_indirect"]],
                                             [allE(c) for c in groups["number_indirect"]])}
    na = [c for c in data["cases"] if not c["gold_ids"]]
    no_answer = {"top1_score_C1": [round(c["top1_score_C1"] or 0, 4) for c in na],
                 "numbers_parsed": [c["numbers_parsed"] for c in na]}
    out = {"questions": len(data["cases"]), "evaluated": len(cases), "table": table, "primary": primary,
           "graph": graph, "no_answer": no_answer}
    (V3 / "analysis.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for cond, t in table.items():
        print(cond, {g: (v.get("rr"), v.get("all5")) for g, v in t.items()})
    for p in primary:
        print("비교", p["group"], p["a"], "→", p["b"], p["diff"], p["ci95"], p["판정"])
    print("그래프", graph)
    print("정답없음", no_answer)


if __name__ == "__main__":
    main()
