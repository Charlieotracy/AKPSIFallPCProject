"""Test doubles for the chat pipeline: a scripted Claude client and a scripted Jev decider."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from app.agent.jev.models import Decision, Question


class FakeLLM:
    """Stands in for AsyncAnthropic. Each parse() call returns the next scripted output.

    An output is a parsed extraction model, None (a refusal), or an exception to raise.
    """

    def __init__(self, *outputs: Any):
        self.outputs = list(outputs)
        self.calls: list[dict[str, Any]] = []

        async def parse(**kwargs: Any) -> SimpleNamespace:
            self.calls.append(kwargs)
            out = self.outputs.pop(0)
            if isinstance(out, Exception):
                raise out
            return SimpleNamespace(
                stop_reason="refusal" if out is None else "end_turn",
                parsed_output=out,
                model=kwargs["model"],
                _request_id="req_test",
            )

        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=parse))

    def user_turns(self) -> list[str]:
        return [call["messages"][0]["content"] for call in self.calls]


class FakeDecider:
    """Stands in for decide(). answers: question name -> (answer, confidence).

    A question with no scripted answer raises KeyError, like a malformed Jev response.
    """

    def __init__(self, **answers: tuple[Any, float]):
        self.answers = answers
        self.calls: list[tuple[Any, list[str]]] = []

    def __call__(self, state: Any, questions: dict[str, Question]) -> dict[str, Decision]:
        self.calls.append((state, list(questions)))
        return {
            name: Decision(
                question=name,
                kind=q.type,
                answer=self.answers[name][0],
                confidence=self.answers[name][1],
                source="jev",
            )
            for name, q in questions.items()
        }

    def asked(self) -> list[str]:
        return [name for _, names in self.calls for name in names]
