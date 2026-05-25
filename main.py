"""Application entrypoint for the local RAG reservation chatbot."""

from __future__ import annotations

import logging

from config.logging_config import configure_logging
from config.settings import get_settings
from modules.ollama_client import (
    OllamaClient,
    OllamaConnectionError,
    OllamaModelError,
)


def main() -> None:
    """Start the foundation services and validate local dependencies."""

    settings = get_settings()
    configure_logging(settings.log_level)

    logger = logging.getLogger(__name__)
    ollama_client = OllamaClient(settings=settings)

    try:
        ollama_client.ensure_connection()
        logger.info("Ollama connection verified.")
        ollama_client.ensure_required_models()
        logger.info("Required Ollama models are available locally.")
        logger.info("Chat model: %s", settings.ollama_chat_model)
        logger.info("Embedding model: %s", settings.ollama_embed_model)
        logger.info("Knowledge base path: %s", settings.kb_source_path)
        logger.info("SQLite path: %s", settings.sqlite_db_full_path)
        logger.info("Chroma path: %s", settings.chroma_persist_path)
    except (OllamaConnectionError, OllamaModelError) as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
