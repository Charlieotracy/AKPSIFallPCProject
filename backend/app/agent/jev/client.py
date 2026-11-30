"""HTTP transport for Jev, including OpenRouter's typed Decisions API."""

from __future__ import annotations

import os
import time

import httpx

from .models import Question

JEV_MODEL_DEFAULT = "jev-latest"
OPENROUTER_MODEL = "typesafe/jev-1.14"
OPENROUTER_URL = "https://openrouter.ai/api/alpha/decisions"
FIT_LEVELS = ["Poor fit", "Fair fit", "Good fit", "Very good fit", "Ideal fit"]


class JevUnavailableError(Exception):
    """The provider could not return a usable decision."""


def _openrouter_question(question: Question) -> dict:
    spec = {"type": question.type, "instructions": question.instructions}
    if question.type == "choice":
        if not question.options:
            raise ValueError("A Jev choice question needs options")
        spec["criteria"] = {option: option.replace("_", " ") for option in question.options}
    elif question.type == "score":
        spec["criteria"] = FIT_LEVELS
    return spec


class JevClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str = JEV_MODEL_DEFAULT,
        timeout_s: float = 10.0,
        max_retries: int = 2,
        backoff_base_s: float = 0.5,
        *,
        openrouter_key: str | None = None,
        openrouter_model: str = OPENROUTER_MODEL,
    ) -> None:
        self.openrouter = bool(openrouter_key)
        if self.openrouter:
            self.url = OPENROUTER_URL
            self.api_key = openrouter_key
            self.model = openrouter_model
        else:
            base = base_url or os.environ.get("JEV_API_BASE_URL", "https://api.typesafe.ai")
            self.url = f"{base.rstrip('/')}/v1/decide"
            self.api_key = api_key or os.environ.get("JEV_API_KEY")
            self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.backoff_base_s = backoff_base_s

    def decide_raw(self, state: str | dict, questions: dict[str, Question]) -> dict:
        if not self.api_key:
            raise JevUnavailableError("Jev credentials are not configured")

        payload = {
            "model": self.model,
            "state": {"text": state} if self.openrouter and isinstance(state, str) else state,
            "questions": {
                name: _openrouter_question(q) if self.openrouter else q.model_dump(exclude_none=True)
                for name, q in questions.items()
            },
        }
        for attempt in range(self.max_retries + 1):
            try:
                response = httpx.post(
                    self.url,
                    json=payload,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    timeout=self.timeout_s,
                )
                if response.is_success:
                    return response.json()
                reason = f"Jev returned HTTP {response.status_code}"
                if response.status_code != 429 and response.status_code < 500:
                    raise JevUnavailableError(reason)
            except httpx.TransportError:
                reason = "Jev transport failed"
            except ValueError as exc:
                raise JevUnavailableError("Invalid JSON from Jev") from exc
            if attempt < self.max_retries:
                time.sleep(self.backoff_base_s * (2**attempt))
        raise JevUnavailableError(reason)
