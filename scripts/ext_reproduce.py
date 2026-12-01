"""[확장 WP0] 팀 평가 스크립트 세 개를 출력 경로만 바꿔 실행한다. 팀 결과 파일은 덮어쓰지 않는다.

실행: python -m scripts.ext_reproduce [--collection 이름] [--only evaluate_qa,vectordb,bm25] [--out docs/ext/wp0]
결과: <out>/{evaluate_qa,vectordb_compare,bm25_compare}__<컬렉션>.json
질문은 기존 개발 질문 data/eval/qa_golden.jsonl(12문항)만 쓴다.
"""
import argparse
import os
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--collection", default=os.environ.get("QDRANT_COLLECTION", "ai_basic_law_qa"))
parser.add_argument("--only", default="evaluate_qa,vectordb,bm25")
parser.add_argument("--out", default="docs/ext/wp0", help="결과 폴더 (저장소 기준)")
args = parser.parse_args()
os.environ["QDRANT_COLLECTION"] = args.collection   # app.config를 import하기 전에 정한다

from app.config import BASE_DIR, QDRANT_COLLECTION  # noqa: E402

OUT = BASE_DIR / args.out


def main() -> None:
    assert QDRANT_COLLECTION == args.collection
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = args.only.split(",")
    if "evaluate_qa" in jobs:
        from scripts import evaluate_qa
        res = evaluate_qa.run(output=OUT / f"evaluate_qa__{args.collection}.json")
        print("evaluate_qa", {s: res[s] for s in evaluate_qa.STAGES})
    if "vectordb" in jobs:
        from scripts import compare_vectordb
        res = compare_vectordb.run(output=OUT / f"vectordb_compare__{args.collection}.json")
        print("vectordb", {k: (v["hit@3"], v["mrr"]) for k, v in res["rows"].items()},
              res["dense_agreement"], res["latency_ms"])
    if "bm25" in jobs:
        from scripts import compare_bm25
        res = compare_bm25.run(output=OUT / f"bm25_compare__{args.collection}.json")
        print("bm25", {k: (v["hit@3"], v["mrr"]) for k, v in res["rows"].items()}, "kiwi", res["meta"]["kiwi"])


if __name__ == "__main__":
    sys.exit(main())
