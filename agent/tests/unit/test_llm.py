import pytest
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI

from agent.config import Settings
from agent.harness.errors import InvalidRequest
from agent.llm import build_model


def settings(provider: str, name: str) -> Settings:
    return Settings(model_provider=provider, model_name=name)


def test_openai_uses_the_responses_api(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    model = build_model(settings("openai", "gpt-6-luna"))
    assert isinstance(model, ChatOpenAI) and model.use_responses_api is True


def test_anthropic_is_supported(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    assert isinstance(build_model(settings("anthropic", "claude-opus-5-5")), ChatAnthropic)


def test_ollama_sets_its_context_and_keeps_thinking_apart():
    from langchain_ollama import ChatOllama

    model = build_model(settings("ollama", "qwen3:0.6b").model_copy(update={"ollama_num_ctx": 8192}))
    assert isinstance(model, ChatOllama)
    assert model.num_ctx == 8192 and model.reasoning is True


def test_an_unknown_provider_is_refused():
    with pytest.raises(InvalidRequest, match="MODEL_PROVIDER"):
        build_model(settings("nope", "x"))


def test_settings_hold_no_llm_key():
    assert not [name for name in Settings.model_fields if "api_key" in name]
