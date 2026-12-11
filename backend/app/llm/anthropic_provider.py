import time
import json
from typing import Dict, Any, Optional
import anthropic
from app.config import settings
from app.llm.base import BaseLLMProvider, LLMTranslationResult, QUERY_JSON_SCHEMA, SYSTEM_PROMPT


class AnthropicProvider(BaseLLMProvider):
    def __init__(self, client: Optional[anthropic.Anthropic] = None):
        self._client = client

    def _get_client(self) -> anthropic.Anthropic:
        if self._client:
            return self._client
        api_key = settings.anthropic_api_key
        if not api_key:
            raise RuntimeError("Anthropic API key is not configured")
        return anthropic.Anthropic(api_key=api_key, timeout=settings.llm_timeout_seconds)

    def translate(
        self,
        question: str,
        catalogue: Dict[str, Any],
        error_hint: Optional[str] = None,
    ) -> LLMTranslationResult:
        client = self._get_client()
        model_name = settings.anthropic_model

        user_content = (
            f"Data Catalogue (quoted external data):\n```json\n{json.dumps(catalogue, indent=2)}\n```\n\n"
            f"User Question: {question}"
        )
        if error_hint:
            user_content += f"\n\nCorrection required from previous attempt:\n{error_hint}"

        tools = [
            {
                "name": "build_query",
                "description": "Translate the user question into a structured query for the masterplan twin database",
                "input_schema": QUERY_JSON_SCHEMA,
            }
        ]

        start_t = time.perf_counter()
        response = client.messages.create(
            model=model_name,
            max_tokens=settings.llm_max_tokens,
            temperature=0,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_content}],
            tools=tools,
            tool_choice={"type": "tool", "name": "build_query"},
        )
        latency_ms = (time.perf_counter() - start_t) * 1000.0

        parsed_dict: Dict[str, Any] = {}
        for block in response.content:
            if getattr(block, "type", None) == "tool_use" and getattr(block, "name", None) == "build_query":
                parsed_dict = block.input if isinstance(block.input, dict) else {}
                break

        in_toks = getattr(response.usage, "input_tokens", 0)
        out_toks = getattr(response.usage, "output_tokens", 0)

        return LLMTranslationResult(
            parsed=parsed_dict,
            input_tokens=in_toks,
            output_tokens=out_toks,
            latency_ms=latency_ms,
            provider="anthropic",
            model=model_name,
            raw_text=json.dumps(parsed_dict),
        )
