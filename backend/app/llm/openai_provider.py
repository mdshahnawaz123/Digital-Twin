import time
import json
from typing import Dict, Any, Optional
import openai
from app.config import settings
from app.llm.base import BaseLLMProvider, LLMTranslationResult, QUERY_JSON_SCHEMA, SYSTEM_PROMPT


class OpenAIProvider(BaseLLMProvider):
    def __init__(self, client: Optional[openai.OpenAI] = None):
        self._client = client

    def _get_client(self) -> openai.OpenAI:
        if self._client:
            return self._client
        api_key = settings.openai_api_key
        base_url = settings.openai_base_url
        if not api_key:
            if base_url or settings.llm_provider in ("local", "ollama"):
                api_key = "local-key"
            else:
                raise RuntimeError("OpenAI API key is not configured")
        kwargs: Dict[str, Any] = {"api_key": api_key, "timeout": settings.llm_timeout_seconds}
        if base_url:
            kwargs["base_url"] = base_url
        return openai.OpenAI(**kwargs)

    def translate(
        self,
        question: str,
        catalogue: Dict[str, Any],
        error_hint: Optional[str] = None,
    ) -> LLMTranslationResult:
        client = self._get_client()
        model_name = settings.openai_model
        if not model_name:
            raise RuntimeError("OpenAI model (MT_LLM_MODEL) is not set")

        user_content = (
            f"Data Catalogue (quoted external data):\n```json\n{json.dumps(catalogue, indent=2)}\n```\n\n"
            f"User Question: {question}"
        )
        if error_hint:
            user_content += f"\n\nCorrection required from previous attempt:\n{error_hint}"

        start_t = time.perf_counter()
        try:
            response = client.chat.completions.create(
                model=model_name,
                max_tokens=settings.llm_max_tokens,
                temperature=0,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "masterplan_query_translation",
                        "strict": True,
                        "schema": QUERY_JSON_SCHEMA,
                    },
                },
            )
        except Exception as e:
            err_msg = str(e).lower()
            if "response_format" in err_msg or "schema" in err_msg or "unsupported" in err_msg:
                response = client.chat.completions.create(
                    model=model_name,
                    max_tokens=settings.llm_max_tokens,
                    temperature=0,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT + "\nRespond with valid JSON matching the schema only."},
                        {"role": "user", "content": user_content},
                    ],
                    response_format={"type": "json_object"},
                )
            else:
                raise
        latency_ms = (time.perf_counter() - start_t) * 1000.0

        content = response.choices[0].message.content or "{}"
        try:
            parsed_dict = json.loads(content)
        except Exception:
            parsed_dict = {"type": "unsupported", "reason": "Failed to parse JSON response"}

        in_toks = getattr(response.usage, "prompt_tokens", 0)
        out_toks = getattr(response.usage, "completion_tokens", 0)

        return LLMTranslationResult(
            parsed=parsed_dict,
            input_tokens=in_toks,
            output_tokens=out_toks,
            latency_ms=latency_ms,
            provider="openai",
            model=model_name,
            raw_text=content,
        )
