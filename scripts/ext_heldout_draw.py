"""[확장 WP2] held-out v2의 대상 조문을 고정 seed로 뽑는다. 검색은 하지 않는다(청크 원문만 읽는다).

실행: python -m scripts.ext_heldout_draw [--out docs/ext/wp2/draw.json]

규칙 (docs/ext/02_prereg.md 2절과 같다. 뽑기 전에 정했다)
- 모집단: QA 컬렉션에 들어가는 청크 395개(AIACT 243 + DECREE 152).
- 제외 1: 기존 평가셋(qa_golden.jsonl 12, qa_heldout.jsonl 10)의 정답 청크.
- 제외 2: 하위 청크가 따로 있는 상위 청크(예: "다음 각 호와 같다"만 담은 ARTICLE_2). 내용은 하위 청크에 있다.
- 한 조문(doc, article, article_sub)에서는 대상을 하나만 뽑는다.
- 참조·위임 후보: 아래 중 하나에 해당하는 청크.
  (a) 법 청크인데, 시행령 청크가 "법 제N조"로 그 조문을 인용한다(위임이 시행령에서 채워짐).
  (b) 법 청크인데, 법의 다른 조문이 "제N조"로 그 조문을 인용한다(제재·조사·대리 등 다른 조문이 따라 붙음).
  (c) 법 청크인데, 본문이 이 법의 다른 조문을 "제N조"로 인용한다.
  (d) 시행령 청크인데, 본문이 "법 제N조"를 인용한다.
  다른 법률(「…」 제N조, 같은 법 제N조)의 인용은 세지 않는다.
- 순서: 후보 ID를 정렬한 뒤 random.Random(SEED)로 섞는다. 섞은 순서대로
  1) 참조·위임 후보에서 12개, 2) 나머지에서 24개를 뽑는다(조문 중복 금지는 두 단계에 함께 적용).
  2)의 24개에는 SEED로 섞은 유형 목록(용어 8, 일상어 10, 번호 6)을 차례로 붙인다.
- 정답 없음 4문항은 대상 조문 없이 따로 쓴다.
"""
import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

SEED = 20261128
N_REF = 12
TYPE_COUNTS = {"term": 8, "paraphrase": 10, "number": 6}
ROOT = Path(__file__).resolve().parents[1]
CHUNKS = ROOT / "data" / "processed" / "chunks.json"
EXCLUDE_SETS = [ROOT / "data" / "eval" / "qa_golden.jsonl", ROOT / "data" / "eval" / "qa_heldout.jsonl"]

# 다른 법률을 가리키는 인용(「…」 제N조, 같은 법 제N조)은 앞에 "」 " 또는 "같은 법 "이 온다.
# 항·호까지 적힌 인용은 그 항·호의 청크만, 조까지만 적힌 인용은 그 조의 모든 청크를 가리킨다고 본다.
# 호를 따로 나눈 청크는 ref_label에 "N호"가 있다. 호를 본문에 함께 담은 청크는 그 항의 인용이면 맞는 것으로 본다.
INTERNAL_REF = re.compile(r"(?<!」 )(?<!」)(?<!같은 법 )(?<!법 )제(\d+)조(?:의(\d+))?(?:제(\d+)항)?(?:제(\d+)호(?:의(\d+))?)?")
DECREE_TO_LAW = re.compile(r"(?<![」\w])법 제(\d+)조(?:의(\d+))?(?:제(\d+)항)?(?:제(\d+)호(?:의(\d+))?)?")
LABEL_HO = re.compile(r"(\d+)(?:-(\d+))?호")


def _refs(pattern: re.Pattern, text: str) -> list[tuple]:
    num = lambda x: int(x) if x else None
    return [(int(a), num(s), num(h), (int(o), num(os_)) if o else None) for a, s, h, o, os_ in pattern.findall(text)]


def _hits(ref: tuple, c: dict) -> bool:
    a, s, h, ho = ref
    if (c["article"], c["article_sub"]) != (a, s) or (h is not None and c["paragraph"] not in (h, None)):
        return False
    m = LABEL_HO.search(c["ref_label"])
    if h is not None and c["paragraph"] is None and not m:
        return False  # 항 인용인데 항·호 정보가 없는 조 단위 청크
    if ho is not None and m:
        return (int(m.group(1)), int(m.group(2)) if m.group(2) else None) == ho
    return True


def article_key(c: dict) -> tuple:
    return c["doc"], c["article"], c["article_sub"]


def load() -> list[dict]:
    data = json.loads(CHUNKS.read_text(encoding="utf-8"))
    return [c for c in data if c["doc"] in ("AIACT", "DECREE") and c["text"].strip()]


def excluded_gold() -> set[str]:
    ids = set()
    for path in EXCLUDE_SETS:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                ids.update(json.loads(line)["gold_ids"])
    return ids


def ref_candidates(chunks: list[dict]) -> dict[str, str]:
    """참조·위임 후보 청크 ID -> 근거 표시(a/b/c/d)."""
    law = [c for c in chunks if c["doc"] == "AIACT"]
    decree = [c for c in chunks if c["doc"] == "DECREE"]
    law_articles = {(c["article"], c["article_sub"]) for c in law}
    decree_refs = [r for c in decree for r in _refs(DECREE_TO_LAW, c["text"])]
    out = {}
    for c in law:
        own = (c["article"], c["article_sub"])
        outgoing = [r for r in _refs(INTERNAL_REF, c["text"]) if r[:2] in law_articles and r[:2] != own]
        incoming = [r for o in law if (o["article"], o["article_sub"]) != own
                    for r in _refs(INTERNAL_REF, o["text"]) if r[:2] in law_articles]
        tags = "".join(t for t, ok in (("a", any(_hits(r, c) for r in decree_refs)),
                                       ("b", any(_hits(r, c) for r in incoming)),
                                       ("c", bool(outgoing))) if ok)
        if tags:
            out[c["id"]] = tags
    for c in decree:
        if DECREE_TO_LAW.search(c["text"]):
            out[c["id"]] = "d"
    return out


def draw() -> dict:
    chunks = load()
    ids = {c["id"] for c in chunks}
    by_id = {c["id"]: c for c in chunks}
    parents = {i for i in ids if any(j.startswith(i + "_") for j in ids)}
    gold = excluded_gold()
    pool = sorted(ids - parents - gold)
    rng = random.Random(SEED)
    order = pool[:]
    rng.shuffle(order)
    types = [t for t, n in TYPE_COUNTS.items() for _ in range(n)]
    rng.shuffle(types)
    refs = ref_candidates(chunks)

    used_articles, picked = set(), []
    for cid in order:
        if len([p for p in picked if p["type"] == "reference"]) == N_REF:
            break
        if cid in refs and article_key(by_id[cid]) not in used_articles:
            used_articles.add(article_key(by_id[cid]))
            picked.append({"chunk_id": cid, "type": "reference", "ref_basis": refs[cid]})
    rest = iter(types)
    for cid in order:
        if len(picked) == N_REF + len(types):
            break
        if article_key(by_id[cid]) in used_articles:
            continue
        used_articles.add(article_key(by_id[cid]))
        picked.append({"chunk_id": cid, "type": next(rest)})
    for p in picked:
        c = by_id[p["chunk_id"]]
        p.update(ref_label=c["ref_label"], doc=c["doc"], title=c["title"])
    return {
        "seed": SEED,
        "population": len(chunks),
        "excluded_parent_chunks": len(parents),
        "excluded_existing_gold": len(gold & ids),
        "pool": len(pool),
        "reference_candidates_in_pool": len(set(refs) & set(pool)),
        "type_counts": dict(Counter(p["type"] for p in picked)),
        "doc_counts": dict(Counter(p["doc"] for p in picked)),
        "picked": picked,
        "order_head": order[:80],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="docs/ext/wp2/draw.json")
    args = parser.parse_args()
    result = draw()
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({k: v for k, v in result.items() if k not in ("picked", "order_head")})
    for p in result["picked"]:
        print(p["type"], p["chunk_id"], p["ref_label"], p.get("ref_basis", ""), p["title"])


if __name__ == "__main__":
    main()
