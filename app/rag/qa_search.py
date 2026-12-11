"""[확장] 법률 QA 검색 개선판. 팀의 retrieve()(다중 질의 → hybrid → 규칙 재정렬)를 대신할 수 있는 경로다.

모드 (QA_RETRIEVAL_MODE)
- rerank   : 팀 원래 경로 qa_retriever.retrieve (다중 질의 → hybrid → 규칙 재정렬)
- hybrid   : Qdrant hybrid(RRF) 순위표를 그대로 쓴다 (규칙 재정렬·다중 질의 없음)
- improved : (기본값. 2026-12-12 held-out v3로 정함) hybrid + 조문 번호 필터. 질문에 "제N조(의M)(제K항)(제J호)"가 있으면 그 조문 조각을
             payload 필터로 찾아 앞에 끼워 넣는다(항·호까지 적으면 1개, 조까지면 2개, 합쳐 2개까지)
그래프 (QA_GRAPH_EXPAND=1)
- 최종 상위 3개 조각에서 Neo4j 관계(팀 태깅 IMPLEMENTS·SANCTION·REFERS·PART_OF + 원문 인용 CITES)를
  한 단계 따라간 이웃을 질문 벡터와의 코사인으로 정렬해 3개까지 덧붙인다. Neo4j가 없으면 조용히 건너뛴다.

근거: docs/ext/03_stages.md(재정렬이 held-out에서 hybrid보다 나쁨, 번호 질문 MRR 0~0.033),
      docs/ext/05_graph.md(그래프 확장, 커버리지 보강), 외부 리뷰의 상한·유사도 정렬 제안.
"""
import logging
import os
import re
from functools import lru_cache

from qdrant_client import models

from app.config import QA_TOP_K
from app.rag import qdrant_store

log = logging.getLogger(__name__)
HYBRID_DEPTH = 50
GRAPH_SEEDS, GRAPH_CAP = 3, 3
_CIRCLED = {c: i for i, c in enumerate("①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳", start=1)}
_REF = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?(?:\s*제?\s*(\d+)\s*항|\s*([①-⑳]))?(?:\s*제?\s*(\d+)\s*호)?")
_INTERNAL_LAW_WORDS = {"법", "기본법", "인공지능기본법", "시행령", "이"}


def mode() -> str:
    # 기본값은 사전 등록 v3(4절)의 규칙으로 정했다: 현재 경로(rerank) 대비 전체 MRR "개선 확인",
    # 번호 없는 질문은 hybrid와 같음. 근거: docs/ext/07_v3_results.md
    return os.getenv("QA_RETRIEVAL_MODE", "improved").strip().lower()


def graph_enabled() -> bool:
    return os.getenv("QA_GRAPH_EXPAND", "").strip().lower() in {"1", "true", "yes", "on"}


# ── 조문 번호 ───────────────────────────────────────────────────────────

def normalize_label(ref_label: str) -> str:
    """청크 표시("제37조③", "제6조②1호", "제17조의2①")를 질문에 쓰는 꼴("제37조제3항" 등)로 바꾼다."""
    s = ref_label.replace(" 후단", "").replace(" 단서", "")
    s = re.sub(r"[①-⑳]", lambda m: f"제{_CIRCLED[m.group()]}항", s)
    s = re.sub(r"(?<=[항조])(\d+(?:-\d+)?)호", r"제\1호", s)
    return s


def parse_refs(question: str) -> list[dict]:
    """질문 속 이 법·시행령의 조문 번호. 다른 법률(「…」, ○○법 제N조, 같은 법)의 번호는 뺀다."""
    refs = []
    for m in _REF.finditer(question):
        before = question[:m.start()].rstrip()
        if before.endswith("」") or before.endswith("같은 법"):
            continue
        prev = before.split()[-1] if before.split() else ""
        if prev.endswith(("법", "법률")) and prev not in _INTERNAL_LAW_WORDS:
            continue
        window = question[max(0, m.start() - 15):m.start()]
        doc = "DECREE" if "시행령" in window else ("AIACT" if "법" in window else None)
        para = int(m.group(3)) if m.group(3) else (_CIRCLED.get(m.group(4)) if m.group(4) else None)
        refs.append({"doc": doc, "article": int(m.group(1)), "article_sub": int(m.group(2)) if m.group(2) else None,
                     "paragraph": para, "ho": int(m.group(5)) if m.group(5) else None})
    return refs


def _filter(ref: dict) -> models.Filter:
    must = [models.FieldCondition(key="article", match=models.MatchValue(value=ref["article"]))]
    if ref["doc"]:
        must.append(models.FieldCondition(key="doc", match=models.MatchValue(value=ref["doc"])))
    if ref["article_sub"] is None:  # 제N조는 제N조의M(가지조문)을 포함하지 않는다
        must.append(models.IsNullCondition(is_null=models.PayloadField(key="article_sub")))
    else:
        must.append(models.FieldCondition(key="article_sub", match=models.MatchValue(value=ref["article_sub"])))
    if ref["paragraph"] is not None:
        must.append(models.FieldCondition(key="paragraph", match=models.MatchValue(value=ref["paragraph"])))
    return models.Filter(must=must)


def _ranked(query: str, limit: int, flt: models.Filter | None = None) -> list[dict]:
    """qdrant_store.search_hybrid와 같은 RRF·동점 규칙에 payload 필터를 건 순위표."""
    depth = max(limit * 2, 20)
    result = qdrant_store.client().query_points(
        collection_name=qdrant_store.QDRANT_COLLECTION,
        prefetch=[models.Prefetch(query=qdrant_store.dense_query(query), using=qdrant_store.DENSE, limit=depth, filter=flt),
                  models.Prefetch(query=qdrant_store.lexical_vector(query), using=qdrant_store.SPARSE, limit=depth,
                                  filter=flt)],
        query=models.FusionQuery(fusion=models.Fusion.RRF), limit=depth * 2, with_payload=True)
    hits = sorted(qdrant_store._hits(result.points), key=lambda h: (-round(h["score"], 6), str(h.get("id") or "")))
    return hits[:limit]


def number_hits(question: str) -> list[dict]:
    """질문의 조문 번호에 맞는 조각. 항·호까지 적으면 1개, 조까지면 2개, 합쳐 2개까지."""
    out, seen = [], set()
    for ref in parse_refs(question)[:2]:
        cands = _ranked(question, 20, _filter(ref))
        if ref["ho"] is not None:
            tagged = [h for h in cands if re.search(rf"(?<!\d){ref['ho']}호", h.get("ref_label") or "")]
            cands = tagged or cands
        cap = 1 if (ref["paragraph"] is not None or ref["ho"] is not None) else 2
        for h in cands[:cap]:
            if h["id"] not in seen and len(out) < 2:
                out.append(h)
                seen.add(h["id"])
    return out


# ── 검색 ───────────────────────────────────────────────────────────────

def ranking(question: str, use_numbers: bool, depth: int = HYBRID_DEPTH) -> list[dict]:
    """hybrid 순위표(깊이 고정). use_numbers면 번호 조각을 맨 앞에 두고 나머지는 순위표 순서."""
    base = qdrant_store.search_hybrid(question, limit=depth) if qdrant_store.ready() else []
    if not use_numbers:
        return base
    front = number_hits(question)
    ids = {h["id"] for h in front}
    return front + [h for h in base if h["id"] not in ids]


def retrieve_for_qa(question: str, features=None, limit: int = QA_TOP_K) -> list[dict]:
    m = mode()
    if m == "hybrid":
        return ranking(question, use_numbers=False)[:limit]
    if m == "improved":
        return ranking(question, use_numbers=True)[:limit]
    from app.rag.qa_retriever import retrieve
    return retrieve(question, features=features, limit=limit)


# ── 그래프 ─────────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _graph_driver():
    from app.rag import graph_store
    drv = graph_store.driver()
    drv.verify_connectivity()
    return drv


def graph_extra_ids(question: str, top_ids: list[str], cap: int = GRAPH_CAP, seeds: int = GRAPH_SEEDS) -> list[str]:
    """상위 seeds개 조각의 그래프 이웃 중 질문과 가까운 cap개. Neo4j 장애 시 빈 목록(서비스는 계속)."""
    try:
        from app.rag import graph_store
        return graph_store.expand_ranked(_graph_driver(), top_ids[:seeds], exclude=top_ids,
                                         query_vector=qdrant_store.dense_query(question), cap=cap)
    except Exception as exc:  # fail-open
        log.warning("그래프 확장 건너뜀: %s", exc)
        return []
