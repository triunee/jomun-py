"""[확장] held-out v3의 대상 조각을 고정 seed로 뽑는다. 검색은 하지 않는다(청크 원문만 읽는다).

규칙(docs/ext/06_prereg_v3.md 2절과 같다. 뽑기 전에 정했다)
- 모집단: QA 청크 395개. 제외: 하위 청크가 있는 상위 청크, 개발 12문항·팀 held-out·v2의 **정답 청크**(청크 단위).
- v3 안에서는 한 조문(doc, article, article_sub)에서 대상을 하나만 뽑는다.
- 유형과 개수: number_direct 8, number_indirect 6, reference 10, paraphrase 8, term 6 (+ no_answer 4는 대상 없이 쓴다).
- number_indirect 후보: 다른 조문과 본문 인용으로 이어진 청크(이 청크가 인용하거나 인용받음, scripts/ext_graph_citations.py와
  같은 규칙). 대상은 "답이 되는 청크"이고, 질문에는 이어진 다른 조문의 번호를 쓴다.
- 순서: 정렬한 ID를 SEED로 섞고, ① number_indirect 후보에서 6개, ② 나머지에서 유형 목록(SEED로 섞음)대로 32개를 뽑는다.
- reference 예비: reference 대상은 원문을 읽어 함께 봐야 할 조각이 없으면 건너뛴다. 이때 쓰도록 같은 순서에서 예비 10개를 더 뽑는다.
  건너뛴 대상과 이유는 문항 파일의 rationale과 사전 등록에 적는다.

실행: python -m scripts.ext_v3_draw [--out docs/ext/v3/draw.json]
"""
import argparse
import json
import random
from collections import Counter
from pathlib import Path

from scripts import ext_heldout_draw as v2draw
from scripts.ext_graph_citations import citation_edges

SEED = 20261211
COUNTS = {"number_direct": 8, "reference": 10, "paraphrase": 8, "term": 6}
N_INDIRECT, N_REF_RESERVE = 6, 10
ROOT = Path(__file__).resolve().parents[1]
EXCLUDE = [ROOT / "data" / "eval" / f for f in ("qa_golden.jsonl", "qa_heldout.jsonl", "qa_heldout_v2.jsonl")]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="docs/ext/v3/draw.json")
    args = parser.parse_args()
    chunks = v2draw.load()
    by_id = {c["id"]: c for c in chunks}
    ids = set(by_id)
    parents = {i for i in ids if any(j.startswith(i + "_") for j in ids)}
    gold = set()
    for path in EXCLUDE:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                gold.update(json.loads(line)["gold_ids"])
    pool = sorted(ids - parents - gold)
    linked = {x for a, b, _ in citation_edges(chunks, legacy=True) for x in (a, b)}  # 추첨은 옛 규칙으로 실행했다
    rng = random.Random(SEED)
    order = pool[:]
    rng.shuffle(order)
    types = [t for t, n in COUNTS.items() for _ in range(n)]
    rng.shuffle(types)

    used, picked = set(), []
    for cid in order:
        if len(picked) == N_INDIRECT:
            break
        key = v2draw.article_key(by_id[cid])
        if cid in linked and key not in used:
            used.add(key)
            picked.append({"chunk_id": cid, "type": "number_indirect"})
    it = iter(types)
    reserve = []
    for cid in order:
        key = v2draw.article_key(by_id[cid])
        if key in used or any(p["chunk_id"] == cid for p in picked):
            continue
        if len(picked) < N_INDIRECT + len(types):
            used.add(key)
            picked.append({"chunk_id": cid, "type": next(it)})
        elif len(reserve) < N_REF_RESERVE:
            used.add(key)
            reserve.append({"chunk_id": cid, "type": "reference_reserve"})
        else:
            break
    for p in picked + reserve:
        c = by_id[p["chunk_id"]]
        p.update(ref_label=c["ref_label"], doc=c["doc"], title=c["title"])
    out = {"seed": SEED, "population": len(chunks), "excluded_parent_chunks": len(parents),
           "excluded_gold_chunks": len(gold & ids), "pool": len(pool),
           "indirect_candidates_in_pool": len(linked & set(pool)),
           "type_counts": dict(Counter(p["type"] for p in picked)), "doc_counts": dict(Counter(p["doc"] for p in picked)),
           "picked": picked, "reference_reserve": reserve}
    path = ROOT / args.out
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({k: v for k, v in out.items() if k not in ("picked", "reference_reserve")})
    for p in picked + reserve:
        print(p["type"], p["chunk_id"], p["ref_label"], p["title"])


if __name__ == "__main__":
    main()
