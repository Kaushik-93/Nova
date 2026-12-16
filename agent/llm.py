"""The chat model. The provider is configuration: nothing else in Nova depends on it.

API keys are read from the environment by the provider libraries. They are not in
Settings, so they can't end up in a prompt, a log line or a tool result.
"""

from __future__ import annotations

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel

from agent.config import Settings
from agent.harness.errors import InvalidRequest

REQUEST_TIMEOUT_SECONDS = 300
MAX_RETRIES = 4  # with backoff, inside the provider client


def build_model(settings: Settings, *, effort: str | None = None) -> BaseChatModel:
    """`effort` lowers how hard an OpenAI model reasons, for answers someone is waiting on. Claude's
    equivalent hasn't been checked live (docs/VERSIONS.md), so Claude keeps its default."""
    common = {"timeout": REQUEST_TIMEOUT_SECONDS, "max_retries": MAX_RETRIES}
    match settings.model_provider:
        case "openai":
            # Luna rejects tools plus reasoning on chat completions, so this has to
            # be the Responses API.
            reasoning = {"reasoning": {"effort": effort}} if effort else {}
            return init_chat_model(f"openai:{settings.model_name}", use_responses_api=True, **reasoning, **common)
        case "anthropic":
            return init_chat_model(f"anthropic:{settings.model_name}", max_tokens=16_000, **common)
        case "ollama":
            # The native API, not Ollama's OpenAI-compatible one, because only this one takes
            # num_ctx: otherwise the server's small default context silently cuts the prompt.
            # reasoning=True keeps a thinking model's thoughts out of the answer text. `effort`
            # doesn't apply.
            return init_chat_model(f"ollama:{settings.model_name}", base_url=settings.ollama_base_url,
                                   num_ctx=settings.ollama_num_ctx, reasoning=True,
                                   client_kwargs={"timeout": REQUEST_TIMEOUT_SECONDS})
    raise InvalidRequest(f"unknown MODEL_PROVIDER {settings.model_provider!r}; use 'openai', 'anthropic' or 'ollama'")
