"""[확장 WP3] 사전 등록(docs/ext/02_prereg.md 3절)의 조건을 한 번씩 실행한다.

팀 평가 코드를 그대로 부르고, 바꾸는 것은 질문 파일과 출력 경로뿐이다.
- stages: scripts.evaluate_qa.run (조건 M, A1). 각 단계 1위 점수를 옆 파일(<out>.top1.json)에 함께 기록한다
  (정답 없음 문항의 점수 분포용. 검색 결과는 바꾸지 않는다).
- bm25:   scripts.compare_bm25.run (조건 A2). GOLD만 바꾼다.

지킬 것
- 실행 전에 Qdrant 서버 컬렉션 지문이 사전 등록 값과 같은지 확인하고, 다르면 멈춘다.
- 출력 파일이 이미 있으면 멈춘다(조건마다 한 번). --allow-existing은 개발 문항 확인용으로만 쓴다.

실행 예
  QDRANT_URL=http://127.0.0.1:6333 python -m scripts.ext_wp3_run stages --collection ai_basic_law_qa \
      --out docs/ext/wp3/heldout_v2__ai_basic_law_qa.json
"""
import argparse
import functools
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELDOUT = ROOT / "data" / "eval" / "qa_heldout_v2.jsonl"
FINGERPRINTS = {  # docs/ext/02_prereg.md 3절
    "ai_basic_law_qa": (395, "ade3f1f435f761ef026946a1f9728e9494e2664e79d4150863a43590fa7daf1d"),
    "ai_basic_law_qa_nolead": (395, "b0df76268bc70e2baf9d37340f5fb5b7a7e856d4d07fb621165dc74af7fcd005"),
}


def check_fingerprint(collection: str) -> dict:
    from qdrant_client import QdrantClient
    from scripts.ext_collection_fingerprint import fingerprint
    url = os.environ.get("QDRANT_URL")
    if not url:
        sys.exit("QDRANT_URL이 없다. 사전 등록 조건은 서버 컬렉션이다")
    fp = fingerprint(QdrantClient(url=url, timeout=60), collection)
    expected = FINGERPRINTS.get(collection)
    if expected is None or (fp["points"], fp["sha256"]) != expected:
        sys.exit(f"컬렉션 지문이 사전 등록과 다르다: {fp} != {expected}")
    return fp


def _recording(fn, log: list, stage: str, score_key: str):
    @functools.wraps(fn)
    def wrapper(question, *args, **kwargs):
        hits = fn(question, *args, **kwargs)
        log.append({"question": question, "stage": stage,
                    "top1_id": hits[0]["id"] if hits else None,
                    "top1_score": float(hits[0].get(score_key, 0.0)) if hits else None})
        return hits
    return wrapper


def run_stages(gold: Path, out: Path, stages: tuple[str, ...]) -> None:
    from scripts import evaluate_qa as ev
    log: list = []
    ev.search_dense = _recording(ev.search_dense, log, "dense", "score")
    ev.search_sparse = _recording(ev.search_sparse, log, "sparse", "score")
    ev.search_hybrid = _recording(ev.search_hybrid, log, "hybrid", "score")
    ev.retrieve_multi = _recording(ev.retrieve_multi, log, "hybrid_multi", "fusion_score")
    ev.retrieve = _recording(ev.retrieve, log, "hybrid_rerank", "rerank_score")
    result = ev.run(output=out, stages=stages, gold=gold)
    top1 = out.with_suffix(".top1.json")
    top1.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("count", "retrieval_evaluated", *stages)}, ensure_ascii=False))


def run_bm25(gold: Path, out: Path) -> None:
    from scripts import compare_bm25 as cb
    cb.GOLD = gold
    result = cb.run(output=out)
    print(json.dumps(result["rows"], ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["stages", "bm25"])
    parser.add_argument("--collection", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--stages", default="dense,sparse,hybrid,hybrid_multi,hybrid_rerank")
    parser.add_argument("--gold", type=Path, default=HELDOUT)
    parser.add_argument("--allow-existing", action="store_true", help="개발 문항 확인용. held-out에는 쓰지 않는다")
    args = parser.parse_args()
    out = args.out if args.out.is_absolute() else ROOT / args.out
    if out.exists() and not args.allow_existing:
        sys.exit(f"{out}가 이미 있다. 사전 등록 조건은 한 번만 실행한다")
    if args.allow_existing and args.gold.resolve() == HELDOUT.resolve():
        sys.exit("--allow-existing은 held-out에 쓰지 않는다")
    os.environ["QDRANT_COLLECTION"] = args.collection  # app.config를 import하기 전에 정한다
    fp = check_fingerprint(args.collection)
    print("지문 일치", fp, flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.mode == "stages":
        run_stages(args.gold, out, tuple(args.stages.split(",")))
    else:
        run_bm25(args.gold, out)


if __name__ == "__main__":
    main()
