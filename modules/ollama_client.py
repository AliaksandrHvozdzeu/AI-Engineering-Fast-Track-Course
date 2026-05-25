"""Utilities for working with a local Ollama instance."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import requests
from langchain_ollama import ChatOllama, OllamaEmbeddings

from config.settings import AppSettings


logger = logging.getLogger(__name__)


class OllamaConnectionError(RuntimeError):
    """Raised when the local Ollama instance cannot be reached."""


class OllamaModelError(RuntimeError):
    """Raised when required Ollama models are unavailable."""


@dataclass(slots=True)
class OllamaClient:
    """Thin wrapper around LangChain Ollama integrations.

    The class centralizes connection settings so the rest of the application
    can request chat or embedding clients without duplicating model details.
    """

    settings: AppSettings
    timeout_seconds: int = 10

    def health_check(self) -> bool:
        """Return ``True`` when the local Ollama server is reachable."""

        response = requests.get(
            f"{self.settings.ollama_base_url}/api/tags",
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        return True

    def ensure_connection(self) -> None:
        """Raise a domain-specific error when Ollama is unavailable."""

        try:
            self.health_check()
        except requests.RequestException as exc:
            raise OllamaConnectionError(
                "Unable to connect to the local Ollama server. "
                "Make sure Ollama is installed and running locally."
            ) from exc

    def list_available_models(self) -> set[str]:
        """Return the set of locally available Ollama model names."""

        response = requests.get(
            f"{self.settings.ollama_base_url}/api/tags",
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        models = payload.get("models", [])
        return {
            model["name"]
            for model in models
            if isinstance(model, dict) and isinstance(model.get("name"), str)
        }

    def pull_model(self, model_name: str) -> None:
        """Pull a missing model into the local Ollama registry."""

        logger.info("Pulling missing Ollama model: %s", model_name)
        response = requests.post(
            f"{self.settings.ollama_base_url}/api/pull",
            json={"model": model_name, "stream": False},
            timeout=600,
        )
        response.raise_for_status()

    def ensure_required_models(self) -> None:
        """Ensure the configured chat and embedding models exist locally."""

        required_models = {
            self.settings.ollama_chat_model,
            self.settings.ollama_embed_model,
        }
        available_models = self.list_available_models()
        missing_models = sorted(required_models - available_models)

        if not missing_models:
            return

        if not self.settings.ollama_auto_pull_models:
            missing_models_text = ", ".join(missing_models)
            raise OllamaModelError(
                "Required Ollama models are missing: "
                f"{missing_models_text}. Enable OLLAMA_AUTO_PULL_MODELS or pull them manually."
            )

        for model_name in missing_models:
            try:
                self.pull_model(model_name)
            except requests.RequestException as exc:
                raise OllamaModelError(
                    f"Failed to pull required Ollama model: {model_name}"
                ) from exc

        refreshed_models = self.list_available_models()
        unresolved_models = sorted(required_models - refreshed_models)
        if unresolved_models:
            unresolved_models_text = ", ".join(unresolved_models)
            raise OllamaModelError(
                "Ollama model bootstrap finished, but some models are still missing: "
                f"{unresolved_models_text}"
            )

    def get_chat_model(self, **kwargs: Any) -> ChatOllama:
        """Build and return a configured LangChain chat client."""

        return ChatOllama(
            base_url=self.settings.ollama_base_url,
            model=self.settings.ollama_chat_model,
            temperature=0.1,
            **kwargs,
        )

    def get_embedding_model(self, **kwargs: Any) -> OllamaEmbeddings:
        """Build and return a configured LangChain embedding client."""

        return OllamaEmbeddings(
            base_url=self.settings.ollama_base_url,
            model=self.settings.ollama_embed_model,
            **kwargs,
        )
