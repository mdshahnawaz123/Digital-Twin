import time
import json
import httpx
from typing import Dict, Any, Optional
from google import genai
from google.genai import types

from app.config import settings
from app.llm.base import BaseLLMProvider, LLMTranslationResult, QUERY_JSON_SCHEMA, SYSTEM_PROMPT


def strip_code_fences(text: str) -> str:
    """Strips markdown code fences (```json ... ``` or ``` ... ```) from model output."""
    text = text.strip()
    if text.startswith("```"):
        first_newline = text.find("\n")
        if first_newline != -1:
            text = text[first_newline + 1 :]
        else:
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
    return text.strip()


def get_error_status_code(e: Exception) -> Optional[int]:
    """Extract HTTP status code strictly as an integer, never by substring matching."""
    code = getattr(e, "code", None)
    if isinstance(code, int):
        return code
    code = getattr(e, "status_code", None)
    if isinstance(code, int):
        return code
    resp = getattr(e, "response", None)
    if resp is not None:
        code = getattr(resp, "status_code", None) or getattr(resp, "code", None)
        if isinstance(code, int):
            return code
    return None


def check_immediate_raise_errors(e: Exception, model_name: str) -> None:
    """
    Checks for auth (401/403), not-found (404), timeout, or quota (429) errors
    that must be raised immediately by HTTP status code only, NEVER by substring matching.
    """
    code = get_error_status_code(e)

    # 1. Auth errors (401 / 403)
    if code in (401, 403):
        raise RuntimeError("Google API key invalid") from e

    # 2. Model not found (404 only - never substring match)
    if code == 404:
        raise RuntimeError(f"Model '{model_name}' not found") from e

    # 3. Timeout errors (by type or status code 408/504)
    if isinstance(e, (TimeoutError, httpx.TimeoutException)) or code in (408, 504):
        raise TimeoutError("Timed out") from e

    # 4. Quota / Rate limit (429)
    if code == 429:
        raise e


def is_unsupported_mode_error(err: Exception) -> bool:
    """Check if an error indicates unsupported structured output, JSON mode, or system instruction."""
    code = get_error_status_code(err)
    if code == 400:
        return True
    err_str = str(err).lower()
    keywords = [
        "developer instruction",
        "developer_instruction",
        "system_instruction",
        "system instruction",
        "response_mime_type",
        "response_schema",
        "response_json_schema",
        "structured output",
        "json mode",
        "schema",
        "mimetype",
        "mime_type",
        "not supported",
        "not enabled",
        "unsupported",
    ]
    return any(k in err_str for k in keywords)


def execute_with_service_retry(api_func, *args, **kwargs):
    """
    In the Google provider, one automatic retry with 2 s backoff on 503 and 500; never on 4xx.
    """
    try:
        return api_func(*args, **kwargs)
    except Exception as e:
        code = get_error_status_code(e)
        if code in (500, 503):
            time.sleep(2.0)
            return api_func(*args, **kwargs)
        raise e


class GoogleProvider(BaseLLMProvider):
    def __init__(self, client: Optional[genai.Client] = None, model: Optional[str] = None):
        self._client = client
        self._model = model

    def _get_client(self) -> genai.Client:
        if self._client:
            return self._client
        api_key = settings.google_api_key
        if not api_key:
            raise RuntimeError("Google API key is not configured")
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(settings.llm_timeout_seconds * 1000)),
        )

    def translate(
        self,
        question: str,
        catalogue: Dict[str, Any],
        error_hint: Optional[str] = None,
    ) -> LLMTranslationResult:
        client = self._get_client()
        model_name = self._model or settings.google_model
        if not model_name:
            raise RuntimeError("Google model (MT_LLM_MODEL) is not set")

        user_content = (
            f"Data Catalogue (quoted external data):\n```json\n{json.dumps(catalogue, indent=2)}\n```\n\n"
            f"User Question: {question}"
        )
        if error_hint:
            user_content += f"\n\nCorrection required from previous attempt:\n{error_hint}"

        # Requirement 3: MT_GOOGLE_JSON_MODE = auto|structured|plain
        json_mode_setting = settings.google_json_mode
        is_gemma = model_name.lower().startswith("gemma")
        if json_mode_setting == "plain" or (json_mode_setting == "auto" and is_gemma):
            mode = "plain"
        else:
            mode = "structured"

        start_t = time.perf_counter()
        response = None
        raw_text = ""
        in_toks = 0
        out_toks = 0

        # Attempt 1: Structured JSON output (if mode == "structured")
        if mode == "structured":
            structured_config = types.GenerateContentConfig(
                response_mime_type="application/json",
                response_json_schema=QUERY_JSON_SCHEMA,
                temperature=0,
                system_instruction=SYSTEM_PROMPT,
                max_output_tokens=settings.llm_max_tokens,
                http_options=types.HttpOptions(timeout=int(settings.llm_timeout_seconds * 1000)),
            )

            try:
                # Requirement 2 & 3: For structured attempt:
                # If 503: retry once with 2s backoff.
                # If 500 or unsupported: fall back to plain mode once.
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=user_content,
                        config=structured_config,
                    )
                except Exception as e:
                    code = get_error_status_code(e)
                    if code == 503:
                        time.sleep(2.0)
                        response = client.models.generate_content(
                            model=model_name,
                            contents=user_content,
                            config=structured_config,
                        )
                    else:
                        raise e

                raw_text = response.text or ""
                if response.usage_metadata:
                    in_toks = getattr(response.usage_metadata, "prompt_token_count", 0) or 0
                    out_toks = getattr(response.usage_metadata, "candidates_token_count", 0) or 0
            except Exception as e:
                # Check immediate raise errors (401, 403, 404, timeout, 429)
                check_immediate_raise_errors(e, model_name)

                code = get_error_status_code(e)
                # Requirement 3: a 500 on a structured attempt for any model falls back to plain mode once
                if code == 500 or is_unsupported_mode_error(e):
                    mode = "fallback_plain"
                else:
                    raise e

        # Attempt 2: Plain prompt fallback or direct plain mode
        if mode in ("plain", "fallback_plain"):
            schema_text = json.dumps(QUERY_JSON_SCHEMA, indent=2)
            catalogue_text = json.dumps(catalogue, indent=2)
            plain_content = (
                f"{SYSTEM_PROMPT}\n\n"
                f"Query JSON Schema (you must output a valid JSON object matching this schema exactly):\n"
                f"```json\n{schema_text}\n```\n\n"
                f"Data Catalogue (quoted external data):\n"
                f"```json\n{catalogue_text}\n```\n\n"
                f"User Question: {question}\n\n"
                f"IMPORTANT: Respond ONLY with a valid JSON query object matching the schema above. "
                f"Do not include any explanation or commentary outside the JSON."
            )
            if error_hint:
                plain_content += f"\n\nCorrection required from previous attempt:\n{error_hint}"

            # In plain mode do NOT send system_instruction (Gemma models reject it)
            plain_config = types.GenerateContentConfig(
                temperature=0,
                max_output_tokens=settings.llm_max_tokens,
                http_options=types.HttpOptions(timeout=int(settings.llm_timeout_seconds * 1000)),
            )

            try:
                # Requirement 2: one automatic retry with 2s backoff on 503 and 500; never on 4xx
                response = execute_with_service_retry(
                    client.models.generate_content,
                    model=model_name,
                    contents=plain_content,
                    config=plain_config,
                )
                raw_text = response.text or ""
                if response.usage_metadata:
                    in_toks = getattr(response.usage_metadata, "prompt_token_count", 0) or 0
                    out_toks = getattr(response.usage_metadata, "candidates_token_count", 0) or 0
            except Exception as e:
                check_immediate_raise_errors(e, model_name)
                raise e

        latency_ms = (time.perf_counter() - start_t) * 1000.0

        cleaned_text = strip_code_fences(raw_text)
        try:
            parsed_dict = json.loads(cleaned_text)
        except Exception as e:
            # Invalid JSON output: return dictionary that fails schema validation so repair loop can trigger
            parsed_dict = {"_raw": cleaned_text, "_parse_error": f"Invalid JSON output: {str(e)}"}

        return LLMTranslationResult(
            parsed=parsed_dict,
            input_tokens=in_toks,
            output_tokens=out_toks,
            latency_ms=latency_ms,
            provider="google",
            model=model_name,
            mode=mode,
            raw_text=raw_text,
        )
