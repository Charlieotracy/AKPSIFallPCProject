"""Run one live OpenRouter decision using a synthetic course request.

From backend/: uv run python -m scripts.check_jev
"""

from app.agent.jev.client import JevClient
from app.agent.jev.decide import decide
from app.agent.jev.questions import QUESTIONS
from app.config import Settings


def main() -> None:
    settings = Settings()
    if not settings.openrouter_api_key:
        raise SystemExit("Set OPENROUTER_API_KEY in backend/.env to run the live check.")
    client = JevClient(
        openrouter_key=settings.openrouter_api_key.get_secret_value(),
        openrouter_model=settings.openrouter_jev_model,
        max_retries=0,
    )
    result = decide("Find open course sections for CS 577.", {"route": QUESTIONS["route"]},
                    client=client)["route"]
    if result.source != "jev":
        raise SystemExit("Live Jev decision unavailable. Check the key, model, and account balance.")
    print(f"OpenRouter {client.model}: route={result.answer}, confidence={result.confidence:.3f}")
    if result.answer != "courses":
        raise SystemExit("The live classifier did not recognize the course request.")


if __name__ == "__main__":
    main()
