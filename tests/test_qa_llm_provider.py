"""/ask 답변 LLM의 키와 주소 선택. 네트워크 호출은 하지 않는다."""
import os
import subprocess
import sys

import pytest

from app.config import BASE_DIR
from app.rag import qa_pipeline


def _set(monkeypatch, provider, openai="", monorouter="", model="gpt-4.1"):
    monkeypatch.setattr(qa_pipeline, "QA_LLM_PROVIDER", provider)
    monkeypatch.setattr(qa_pipeline, "OPENAI_API_KEY", openai)
    monkeypatch.setattr(qa_pipeline, "MONOROUTER_API_KEY", monorouter)
    monkeypatch.setattr(qa_pipeline, "MONOROUTER_BASE_URL", "https://router.test/v1")
    monkeypatch.setattr(qa_pipeline, "QA_LLM_MODEL", model)


def test_openai_uses_openai_key_and_not_monorouter_url(monkeypatch):
    _set(monkeypatch, "openai", openai="test-openai", monorouter="test-router")
    llm = qa_pipeline._chat_model()
    assert llm.openai_api_key.get_secret_value() == "test-openai"
    assert "router.test" not in str(llm.openai_api_base or "")


def test_monorouter_uses_router_key_and_url(monkeypatch):
    _set(monkeypatch, "monorouter", openai="test-openai", monorouter="test-router")
    llm = qa_pipeline._chat_model()
    assert llm.openai_api_key.get_secret_value() == "test-router"
    assert llm.openai_api_base == "https://router.test/v1"


@pytest.mark.parametrize("provider, message", [
    ("openai", "OPENAI_API_KEY"),
    ("monorouter", "MONOROUTER_API_KEY"),
    ("other", "QA_LLM_PROVIDER"),
])
def test_missing_key_or_unknown_provider_is_explained(monkeypatch, provider, message):
    _set(monkeypatch, provider)
    with pytest.raises(RuntimeError, match=message):
        qa_pipeline._chat_model()


def test_claude_model_needs_monorouter(monkeypatch):
    _set(monkeypatch, "openai", openai="test-openai", model="claude-test")
    with pytest.raises(RuntimeError, match="monorouter"):
        qa_pipeline._chat_model()


@pytest.mark.parametrize("provider, openai, monorouter, expected", [
    ("", "k", "", "openai"),
    ("", "", "k", "monorouter"),
    ("", "k", "k", "openai"),
    ("", "", "", "openai"),
    ("monorouter", "k", "k", "monorouter"),
])
def test_default_provider(provider, openai, monorouter, expected):
    # 값을 비워서라도 넘기면 개인 설정 파일의 값이 이 테스트에 섞이지 않는다
    env = {**os.environ, "QA_LLM_PROVIDER": provider, "OPENAI_API_KEY": openai, "MONOROUTER_API_KEY": monorouter}
    out = subprocess.run([sys.executable, "-c", "from app.config import QA_LLM_PROVIDER; print(QA_LLM_PROVIDER)"],
                         cwd=BASE_DIR, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == expected
