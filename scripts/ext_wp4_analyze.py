"""[확장 WP4] 조건 G / G' 결과를 04_wp4_addendum.md 3절대로 집계한다. 검색은 다시 돌리지 않는다.

입력: docs/ext/wp4/graph_literal.json, graph_ancestor.json (있는 것만)
출력: docs/ext/wp4/analysis.json, 표 출력
- 주 지표: reference 12문항의 전부 재현율, gold ⊆ E 대 gold ⊆ B@k. 평균 |E|
- 보조: 정답이 있는 36문항 전체·유형별 Hit와 전부 재현율, B(상위 5)의 값
- 짝 부트스트랩 10,000회, seed 20261128 (scripts.ext_wp3_analyze.bootstrap과 같은 함수)
"""
import json
import statistics
from pathlib import Path

from scripts.ext_wp3_analyze import bootstrap

ROOT = Path(__file__).resolve().parents[1]
W = ROOT / "docs" / "ext" / "wp4"
TYPES = ("reference", "term", "paraphrase", "number")


def flags(gold: list[str], cands: list[str]) -> dict:
    g, c = set(gold), set(cands)
    return {"hit": float(bool(g & c)), "all": float(g <= c)}


def summarize(rows: list[dict], key: str) -> dict:
    n = len(rows)
    return {"n": n, "hit": round(sum(r[key]["hit"] for r in rows) / n, 3),
            "all_gold": round(sum(r[key]["all"] for r in rows) / n, 3)} if n else {"n": 0}


def analyze(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for c in data["cases"]:
        if not c["gold_ids"]:
            continue
        rows.append({"id": c["id"], "type": c["type"], "size_E": len(c["E"]), "k": c["k"],
                     "E": flags(c["gold_ids"], c["E"]), "B_at_k": flags(c["gold_ids"], c["B_at_k"]),
                     "B": flags(c["gold_ids"], c["B"])})
    ref = [r for r in rows if r["type"] == "reference"]
    table = {}
    for name, subset in [("all", rows), *((t, [r for r in rows if r["type"] == t]) for t in TYPES)]:
        table[name] = {key: summarize(subset, key) for key in ("B", "E", "B_at_k")}
        table[name]["mean_size_E"] = round(statistics.mean(r["size_E"] for r in subset), 2) if subset else None
    comparisons = [
        {"subset": "reference", "metric": "all_gold", "a": "B_at_k", "b": "E",
         **bootstrap([r["B_at_k"]["all"] for r in ref], [r["E"]["all"] for r in ref])},
        {"subset": "all", "metric": "all_gold", "a": "B_at_k", "b": "E",
         **bootstrap([r["B_at_k"]["all"] for r in rows], [r["E"]["all"] for r in rows])},
        {"subset": "reference", "metric": "all_gold", "a": "B", "b": "E",
         **bootstrap([r["B"]["all"] for r in ref], [r["E"]["all"] for r in ref])},
    ]
    every = data["cases"]
    return {"rule": data["rule"], "graph_counts": data["graph_counts"],
            "B_matches_wp3": sum(bool(c.get("B_matches_wp3")) for c in every), "questions": len(every),
            "mean_size_E_all40": round(statistics.mean(len(c["E"]) for c in every), 2),
            "k_capped": sum(c["k"] == 50 for c in every),
            "table": table, "comparisons": comparisons, "per_question": rows}


def main() -> None:
    out = {}
    for rule in ("literal", "ancestor"):
        path = W / f"graph_{rule}.json"
        if path.exists():
            out[rule] = analyze(path)
    (W / "analysis.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for rule, a in out.items():
        print(f"== {rule}: B=WP3 {a['B_matches_wp3']}/{a['questions']}, 평균 |E| {a['mean_size_E_all40']}, k=50 {a['k_capped']}")
        for name, t in a["table"].items():
            print(f"  {name:10s} n={t['B']['n']:2d} |E|={t['mean_size_E']}  "
                  f"B all={t['B']['all_gold']} hit={t['B']['hit']} | E all={t['E']['all_gold']} hit={t['E']['hit']} | "
                  f"B@k all={t['B_at_k']['all_gold']} hit={t['B_at_k']['hit']}")
        for c in a["comparisons"]:
            print("  비교", c["subset"], c["a"], "→", c["b"], c["metric"], c["diff"], c["ci95"], c["판정"])


if __name__ == "__main__":
    main()
