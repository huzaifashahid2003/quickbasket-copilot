import os
from pathlib import Path

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter


def _load_environment() -> None:
    load_dotenv(Path.cwd() / ".env")


def get_model() -> BaseChatModel:
    _load_environment()
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    model_name = os.getenv("MODEL", "").strip()
    if not api_key:
        raise ValueError("GOOGLE_API_KEY is missing from the environment or .env file.")
    if not model_name:
        raise ValueError("MODEL is missing from the environment or .env file.")

    try:
        requests_per_minute = int(os.getenv("REQUESTS_PER_MINUTE", "6"))
    except ValueError as error:
        raise ValueError("REQUESTS_PER_MINUTE must be a positive integer.") from error
    if requests_per_minute <= 0:
        raise ValueError("REQUESTS_PER_MINUTE must be a positive integer.")

    rate_limiter = InMemoryRateLimiter(
        requests_per_second=requests_per_minute / 60,
        max_bucket_size=1,
    )
    return init_chat_model(
    model_name,
    model_provider="google_genai",
    rate_limiter=rate_limiter,
    retries=3,
    )


def store_today() -> str:
    _load_environment()
    today = os.getenv("STORE_TODAY", "").strip()
    if not today:
        raise ValueError("STORE_TODAY is missing from the environment or .env file.")
    return today


def main() -> None:
    model = get_model()
    response = model.invoke("Reply with a short greeting.")
    print(response.content)


if __name__ == "__main__":
    main()
