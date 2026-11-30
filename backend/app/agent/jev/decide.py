"""The single entrypoint everyone else calls instead of touching Jev or the
fallback classifier directly, so retries, logging, and fallback behavior
live in one place (per jev-uw-team-plan.md: "Nobody calls Jev directly").
"""

from __future__ import annotations

from .client import FIT_LEVELS, JevClient, JevUnavailableError
from .fallback import FallbackClassifier, HeuristicFallback
from .logging_util import timed_call
from .models import Decision, Question


def decide(
    state: str | dict,
    questions: dict[str, Question],
    client: JevClient | None = None,
    fallback: FallbackClassifier | None = None,
) -> dict[str, Decision]:
    """Answer each named question against `state`.

    Tries Jev first for the whole batch; if Jev is unavailable, falls back
    to an LLM classifier per question so a single outage doesn't block every
    decision type.
    """
    client = client or JevClient()
    fallback = fallback or HeuristicFallback()

    try:
        with timed_call("+".join(questions), "jev") as finish:
            raw = client.decide_raw(state, questions)
            decisions = _parse_jev_response(raw, questions)
            avg_conf = sum(d.confidence for d in decisions.values()) / len(decisions)
            usage = raw.get("usage") or {}
            finish(confidence=avg_conf, cost_usd=usage.get("cost", usage.get("cost_usd")))
        return decisions
    except JevUnavailableError:
        return {
            name: _classify_with_logging(fallback, name, q, state)
            for name, q in questions.items()
        }


def _classify_with_logging(fallback: FallbackClassifier, name: str, question: Question, state) -> Decision:
    with timed_call(name, "llm_fallback") as finish:
        decision = fallback.classify(name, question, state)
        finish(confidence=decision.confidence, cost_usd=None)
    return decision


def _parse_jev_response(raw: dict, questions: dict[str, Question]) -> dict[str, Decision]:
    """Accept typed Decisions API answers and legacy direct-client answers."""
    try:
        answers = raw.get("answers", raw)
        return {name: _parse_answer(name, q, answers[name]) for name, q in questions.items()}
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise JevUnavailableError("Malformed Jev decision") from exc


def _probability(value: object) -> float:
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError("Invalid probability")
    return float(value)


def _parse_answer(name: str, question: Question, entry: dict) -> Decision:
    kind = question.type
    if "type" not in entry:  # Legacy TypeSafe gateway.
        answer = entry["answer"]
        confidence = _probability(entry.get("confidence", 0.0))
    elif entry["type"] != kind:
        raise ValueError("Answer type differs from the question")
    elif kind == "noul":
        probability = _probability(entry["noul"])
        answer = probability >= 0.5
        confidence = max(probability, 1 - probability)
    elif kind == "choice":
        answer = entry["choice"]
        confidence = _probability(entry["confidence"])
    else:
        answer = _probability(entry["score"] / (len(FIT_LEVELS) - 1))
        confidence = _probability(entry["confidence"])
    if kind == "choice" and answer not in (question.options or []):
        raise ValueError("Unrecognized choice")
    if kind == "noul" and type(answer) is not bool:
        raise ValueError("Expected a boolean decision")
    return Decision(question=name, kind=kind, answer=answer, confidence=confidence,
                    source="jev", raw=entry)
