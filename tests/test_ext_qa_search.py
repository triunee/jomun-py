"""[확장] 검색 개선판의 조문 번호 처리 테스트. Qdrant·임베딩 없이 문자열만 본다."""
from app.rag.qa_search import normalize_label, parse_refs


def test_normalize_label_matches_question_form():
    assert normalize_label("제37조③") == "제37조제3항"
    assert normalize_label("제6조②1호") == "제6조제2항제1호"
    assert normalize_label("제17조의2①") == "제17조의2제1항"
    assert normalize_label("제31조③ 후단") == "제31조제3항"
    assert normalize_label("제2조제4호") == "제2조제4호"


def test_parse_refs_reads_doc_paragraph_and_ho():
    assert parse_refs("인공지능기본법 시행령 제22조제2항 각 호에 적힌 정보는?") == [
        {"doc": "DECREE", "article": 22, "article_sub": None, "paragraph": 2, "ho": None}]
    assert parse_refs("인공지능기본법 제37조제3항의 내용은?")[0]["doc"] == "AIACT"
    r = parse_refs("법 제22조의2 제5항은?")[0]
    assert (r["article"], r["article_sub"], r["paragraph"]) == (22, 2, 5)
    assert parse_refs("제34조①은 무엇인가요?")[0]["paragraph"] == 1
    assert parse_refs("제2조제4호는?")[0]["ho"] == 4
    assert parse_refs("제34조가 뭐야?")[0]["doc"] is None


def test_parse_refs_ignores_other_laws():
    assert parse_refs("「개인정보 보호법」 제15조에 따른 동의가 필요한가요?") == []
    assert parse_refs("형법 제129조가 적용되나요?") == []
    assert parse_refs("같은 법 제7조는?") == []
    assert parse_refs("고영향 인공지능이란 무엇인가요?") == []


def test_parse_refs_keeps_order_and_multiple():
    refs = parse_refs("법 제31조와 시행령 제23조의 관계는?")
    assert [(r["doc"], r["article"]) for r in refs] == [("AIACT", 31), ("DECREE", 23)]
