"""Tests for the Ollama client wrapper."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from modules.ollama_client import (
    OllamaClient,
    OllamaConnectionError,
    OllamaModelError,
)


def test_health_check_calls_local_ollama_endpoint(
    app_settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The health check should query the Ollama tags endpoint."""

    mock_response = Mock()
    mock_response.raise_for_status.return_value = None

    mock_get = Mock(return_value=mock_response)
    monkeypatch.setattr("modules.ollama_client.requests.get", mock_get)

    client = OllamaClient(settings=app_settings)

    assert client.health_check() is True
    mock_get.assert_called_once_with(
        "http://localhost:11434/api/tags",
        timeout=10,
    )


def test_ensure_connection_raises_domain_error_on_request_failure(
    app_settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A request failure should be translated into a domain-specific error."""

    mock_get = Mock(side_effect=requests.RequestException("service unavailable"))
    monkeypatch.setattr("modules.ollama_client.requests.get", mock_get)

    client = OllamaClient(settings=app_settings)

    with pytest.raises(OllamaConnectionError):
        client.ensure_connection()


def test_ensure_required_models_pulls_only_missing_models(
    app_settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing configured models should be pulled automatically."""

    tags_before = Mock()
    tags_before.raise_for_status.return_value = None
    tags_before.json.return_value = {"models": [{"name": "qwen2.5:7b"}]}

    tags_after = Mock()
    tags_after.raise_for_status.return_value = None
    tags_after.json.return_value = {
        "models": [{"name": "qwen2.5:7b"}, {"name": "nomic-embed-text"}]
    }

    mock_get = Mock(side_effect=[tags_before, tags_after])
    mock_post = Mock(return_value=Mock(raise_for_status=Mock(return_value=None)))

    monkeypatch.setattr("modules.ollama_client.requests.get", mock_get)
    monkeypatch.setattr("modules.ollama_client.requests.post", mock_post)

    client = OllamaClient(settings=app_settings)
    client.ensure_required_models()

    mock_post.assert_called_once_with(
        "http://localhost:11434/api/pull",
        json={"model": "nomic-embed-text", "stream": False},
        timeout=600,
    )


def test_ensure_required_models_raises_when_auto_pull_disabled(
    app_settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The client should fail fast when auto-pull is disabled."""

    settings_without_auto_pull = app_settings.model_copy(
        update={"ollama_auto_pull_models": False}
    )

    tags_response = Mock()
    tags_response.raise_for_status.return_value = None
    tags_response.json.return_value = {"models": []}

    mock_get = Mock(return_value=tags_response)
    mock_post = Mock()

    monkeypatch.setattr("modules.ollama_client.requests.get", mock_get)
    monkeypatch.setattr("modules.ollama_client.requests.post", mock_post)

    client = OllamaClient(settings=settings_without_auto_pull)

    with pytest.raises(OllamaModelError):
        client.ensure_required_models()

    mock_post.assert_not_called()


def test_get_chat_model_uses_configured_defaults(
    app_settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The chat factory should forward the expected configuration."""

    monkeypatch.setattr(
        "modules.ollama_client.ChatOllama",
        lambda **kwargs: SimpleNamespace(**kwargs),
    )

    client = OllamaClient(settings=app_settings)
    chat_model = client.get_chat_model()

    assert chat_model.base_url == "http://localhost:11434"
    assert chat_model.model == "qwen2.5:7b"
    assert chat_model.temperature == 0.1


def test_get_embedding_model_uses_configured_embedding_name(
    app_settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The embedding factory should forward the configured model name."""

    monkeypatch.setattr(
        "modules.ollama_client.OllamaEmbeddings",
        lambda **kwargs: SimpleNamespace(**kwargs),
    )

    client = OllamaClient(settings=app_settings)
    embedding_model = client.get_embedding_model()

    assert embedding_model.base_url == "http://localhost:11434"
    assert embedding_model.model == "nomic-embed-text"
