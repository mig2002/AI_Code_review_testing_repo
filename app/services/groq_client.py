import json
import re
import logging
from typing import Dict, Any, Optional
from openai import OpenAI, APIError
from app.config import settings

logger = logging.getLogger(__name__)


class GroqClient:
    """Client for Groq LLM inference endpoints (OpenAI-compatible)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.api_key = api_key or settings.effective_llm_api_key
        self.base_url = base_url or settings.effective_llm_base_url
        self.model = model or settings.effective_llm_model
        self.provider = settings.effective_llm_provider

        if not self.api_key:
            logger.warning(
                f"LLM API Key is not configured! Please provide your {self.provider.upper()} API key in .env"
            )

        self._client: Optional[OpenAI] = None

    @property
    def client(self) -> OpenAI:
        """Lazy-initialize OpenAI-compatible client."""
        if self._client is None:
            if not self.api_key or "your_" in self.api_key:
                raise ValueError(
                    f"Missing {self.provider.upper()} API Key. Please set GROQ_API_KEY in your .env file."
                )
            self._client = OpenAI(
                base_url=self.base_url,
                api_key=self.api_key,
            )
        return self._client

    def check_connection(self) -> Dict[str, Any]:
        """Test API connection with a minimal prompt."""
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": "You are a helpful coding assistant."},
                    {"role": "user", "content": "Respond with: {'status': 'ok', 'message': 'LLM Connected'}"},
                ],
                max_tokens=60,
                temperature=0.1,
            )
            raw = response.choices[0].message.content or ""
            # Strip think tags if model is DeepSeek R1
            clean = re.sub(r"<think>[\s\S]*?</think>", "", raw).strip()
            return {
                "success": True,
                "provider": self.provider,
                "model": self.model,
                "response": clean or raw.strip(),
            }
        except APIError as e:
            logger.error(f"{self.provider.upper()} API Error: {e}")
            return {"success": False, "provider": self.provider, "error": str(e)}
        except Exception as e:
            logger.error(f"Unexpected error connecting to {self.provider} API: {e}")
            return {"success": False, "provider": self.provider, "error": str(e)}

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Send prompt to model and enforce structured JSON parsing with DeepSeek-R1 support."""
        if max_tokens is None:
            if self.provider == "groq" and "qwen" in self.model.lower():
                max_tokens = 900
            else:
                max_tokens = 2048
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        # Some Hugging Face endpoints reject response_format={"type": "json_object"}
        # We try with json_object if supported, and gracefully fall back if rejected.
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"} if self.provider == "groq" else None,
            )
        except Exception as e:
            err_msg = str(e).lower()
            if any(k in err_msg for k in ("response_format", "json_object", "schema", "validate json", "json_validate")):
                logger.info("Retrying completion without response_format...")
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            else:
                raise

        raw_text = response.choices[0].message.content or "{}"
        raw_text = raw_text.strip()

        # DeepSeek-R1 / Reasoning models: strip <think>...</think> reasoning blocks
        if "<think>" in raw_text:
            raw_text = re.sub(r"<think>[\s\S]*?</think>", "", raw_text).strip()

        # Strip markdown json code fences
        if raw_text.startswith("```json"):
            raw_text = raw_text[len("```json"):]
        if raw_text.startswith("```"):
            raw_text = raw_text[len("```"):]
        if raw_text.endswith("```"):
            raw_text = raw_text[:-3]

        raw_text = raw_text.strip()

        try:
            return json.loads(raw_text)
        except json.JSONDecodeError as jde:
            logger.warning(f"Initial JSON decode failed, extracting JSON braces from {self.model} output...")
            # Extract outermost { ... }
            first_brace = raw_text.find("{")
            last_brace = raw_text.rfind("}")
            if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
                try:
                    return json.loads(raw_text[first_brace : last_brace + 1])
                except Exception:
                    pass
            raise ValueError(f"Model output was not valid JSON: {raw_text[:200]}") from jde


# Backward-compatible generic client name.
LLMClient = GroqClient

