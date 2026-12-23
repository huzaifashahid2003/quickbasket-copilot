import math
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from pinecone import Pinecone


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


def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    _load_environment()
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    model_name = os.getenv("EMBEDDING_MODEL", "").strip()
    dimension_text = os.getenv("EMBEDDING_DIM", "").strip()
    if not api_key:
        raise ValueError("GOOGLE_API_KEY is missing from the environment or .env file.")
    if not model_name:
        raise ValueError("EMBEDDING_MODEL is missing from the environment or .env file.")
    if not dimension_text:
        raise ValueError("EMBEDDING_DIM is missing from the environment or .env file.")
    try:
        dimension = int(dimension_text)
    except ValueError as error:
        raise ValueError("EMBEDDING_DIM must be a positive integer.") from error
    if dimension <= 0:
        raise ValueError("EMBEDDING_DIM must be a positive integer.")

    return GoogleGenerativeAIEmbeddings(
        model=model_name,
        google_api_key=api_key,
        output_dimensionality=dimension,
    )


def get_vector_client() -> object:
    _load_environment()
    api_key = os.getenv("PINECONE_API_KEY", "").strip()
    index_host = os.getenv("PINECONE_INDEX_HOST", "").strip()
    if not api_key:
        raise ValueError("PINECONE_API_KEY is missing from the environment or .env file.")
    if not index_host:
        raise ValueError("PINECONE_INDEX_HOST is missing from the environment or .env file.")

    pinecone = Pinecone(api_key=api_key)
    return pinecone.Index(host=index_host)


def _pinecone_namespace() -> str:
    _load_environment()
    return os.getenv("PINECONE_NAMESPACE", "").strip() or "quickbasket_help"


def _min_score() -> float:
    _load_environment()
    value = os.getenv("MIN_SCORE", "0.6").strip()
    try:
        score = float(value)
    except ValueError as error:
        raise ValueError("MIN_SCORE must be a valid number.") from error
    if not math.isfinite(score):
        raise ValueError("MIN_SCORE must be a finite number.")
    return score


def _run_rag_check() -> None:
    embeddings = get_embeddings()
    vector = embeddings.embed_query("QuickBasket Pinecone setup check")
    print(f"Embedding dimension: {len(vector)}")

    index = get_vector_client()
    index.describe_index_stats()
    print("Pinecone: OK")


def _safe_error_message(error: Exception) -> str:
    message = str(error)
    for name in ("GOOGLE_API_KEY", "PINECONE_API_KEY"):
        secret = os.getenv(name, "").strip()
        if secret:
            message = message.replace(secret, "[REDACTED]")
    message = re.sub(
        r"(?i)(authorization\s*[:=]\s*bearer\s+)\S+",
        r"\1[REDACTED]",
        message,
    )
    return message or "No additional error details were provided."


def main() -> None:
    if sys.argv[1:] == ["rag"]:
        try:
            _run_rag_check()
        except Exception as error:
            print(
                f"RAG check failed ({type(error).__name__}): "
                f"{_safe_error_message(error)}"
            )
            raise SystemExit(1)
        return

    model = get_model()
    response = model.invoke("Reply with a short greeting.")
    print(response.content)


if __name__ == "__main__":
    main()
