"""Offline contract tests for the Pydantic AI query normalizer."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel as PydanticTestModel

from radar_worker import chat_service


def test_pydantic_ai_structured_output_runs_on_local_test_model():
    agent = Agent(
        PydanticTestModel(custom_output_args={"query": "pastilha Bosch Gol 2001"}),
        output_type=chat_service.CatalogIntent,
    )

    result = agent.run_sync("tem pastilha Bosch para Gol 2001?")

    assert result.output == chat_service.CatalogIntent(query="pastilha Bosch Gol 2001")


def test_interpret_uses_bounded_structured_request_without_retries():
    captured = {}

    class SyntheticAgent:
        def __init__(self, model, **kwargs):
            captured.update(model=model, **kwargs)

        def run_sync(self, question, *, usage_limits):
            captured.update(question=question, usage_limits=usage_limits)
            return SimpleNamespace(output=chat_service.CatalogIntent(query="pastilha de freio Bosch Gol 2001"))

    with patch.dict("os.environ", {"RADAR_CHAT_MODEL": "synthetic-model", "RADAR_CHAT_FALLBACK_MODEL": ""}), \
         patch("radar_worker.chat_service.Agent", SyntheticAgent), \
         patch("radar_worker.chat_service.record_usage"):
        result = chat_service.interpret("tem pastilha Bosch para Gol 2001?")

    assert result.query == "pastilha de freio Bosch Gol 2001"
    assert captured["output_type"] is chat_service.CatalogIntent
    assert captured["retries"] == 0
    assert captured["model_settings"] == {"timeout": 4, "max_tokens": 400}
    assert captured["usage_limits"].request_limit == 1
    instructions = captured["instructions"].lower()
    assert "preserve every numeric code, brand, model year and vehicle name" in instructions
    assert "never add or change digits" in instructions


def test_catalog_intent_rejects_empty_or_overlong_model_output():
    with pytest.raises(ValidationError):
        chat_service.CatalogIntent(query="x")
    with pytest.raises(ValidationError):
        chat_service.CatalogIntent(query="x" * 161)


@pytest.mark.parametrize("query", [
    "   ",
    "https://example.com/oferta",
    "pecasnoradar.com.br/peca/pastilha",
    "fale com cliente@example.com",
    "ligue 11 98765-4321",
    "pastilha R$ 120",
    "pastilha em estoque",
    "pastilha compatível com Gol",
])
def test_catalog_intent_rejects_non_search_content(query):
    with pytest.raises(ValidationError):
        chat_service.CatalogIntent(query=query)


def test_numeric_codes_must_be_preserved_without_new_digits():
    source = "pastilha Bosch Gol 2001 MPN AB-1234"
    assert chat_service._validated_intent(source, {"query": "pastilha Bosch Gol 2001 AB1234"}).query
    with pytest.raises(ValueError, match="omitted"):
        chat_service._validated_intent(source, {"query": "pastilha Bosch Gol"})
    with pytest.raises(ValueError, match="omitted|added"):
        chat_service._validated_intent(source, {"query": "pastilha Bosch Gol 2002 AB1234"})


@pytest.mark.parametrize("finish_reason", ["length", "content_filter", "error"])
def test_unsafe_finish_reason_rejects_even_valid_looking_output_and_uses_fallback(finish_reason):
    calls = []

    class SyntheticAgent:
        def __init__(self, model, **kwargs):
            self.model = model

        def run_sync(self, question, *, usage_limits):
            calls.append(self.model)
            result = SimpleNamespace(output=chat_service.CatalogIntent(query="filtro Mahle Gol 2001"))
            if self.model == "primary":
                result.response = SimpleNamespace(finish_reason=finish_reason)
            return result

    with patch.dict("os.environ", {"RADAR_CHAT_MODEL": "primary", "RADAR_CHAT_FALLBACK_MODEL": "reserve"}), \
         patch("radar_worker.chat_service.Agent", SyntheticAgent), \
         patch("radar_worker.chat_service.record_usage"):
        result = chat_service.interpret("tem filtro Mahle para Gol 2001?")

    assert result.query == "filtro Mahle Gol 2001"
    assert calls == ["primary", "reserve"]


@pytest.mark.parametrize("bad_query", [
    "", "oferta https://radar.example", "Bosch suporte@bosch.example",
    "pastilha R$ 80", "pastilha disponível em estoque", "pastilha serve no Gol",
    "filtro Mahle Gol 2020",
])
def test_invalid_or_unsafe_output_uses_fallback(bad_query):
    calls = []

    class SyntheticAgent:
        def __init__(self, model, **kwargs):
            self.model = model

        def run_sync(self, question, *, usage_limits):
            calls.append(self.model)
            query = bad_query if self.model == "primary" else "filtro Mahle Gol 2001"
            return SimpleNamespace(output={"query": query})

    with patch.dict("os.environ", {"RADAR_CHAT_MODEL": "primary", "RADAR_CHAT_FALLBACK_MODEL": "reserve"}), \
         patch("radar_worker.chat_service.Agent", SyntheticAgent), \
         patch("radar_worker.chat_service.record_usage"):
        result = chat_service.interpret("tem filtro Mahle para Gol 2001?")

    assert result.query == "filtro Mahle Gol 2001"
    assert calls == ["primary", "reserve"]


def test_two_model_failures_are_bounded_and_return_controlled_error():
    calls = []

    class FailedAgent:
        def __init__(self, model, **kwargs):
            self.model = model

        def run_sync(self, question, *, usage_limits):
            calls.append(self.model)
            raise TimeoutError("synthetic timeout")

    with patch.dict("os.environ", {"RADAR_CHAT_MODEL": "primary", "RADAR_CHAT_FALLBACK_MODEL": "reserve"}), \
         patch("radar_worker.chat_service.Agent", FailedAgent), \
         patch("radar_worker.chat_service.record_usage"):
        with pytest.raises(RuntimeError, match="No valid interpretation"):
            chat_service.interpret("filtro Mahle Gol 2001")

    assert calls == ["primary", "reserve"]


def test_duplicate_model_ids_are_called_once():
    calls = []

    class FailedAgent:
        def __init__(self, model, **kwargs):
            self.model = model

        def run_sync(self, question, *, usage_limits):
            calls.append(self.model)
            raise TimeoutError("synthetic timeout")

    with patch.dict("os.environ", {"RADAR_CHAT_MODEL": "same-model", "RADAR_CHAT_FALLBACK_MODEL": "same-model"}), \
         patch("radar_worker.chat_service.Agent", FailedAgent), \
         patch("radar_worker.chat_service.record_usage"):
        with pytest.raises(RuntimeError, match="No valid interpretation"):
            chat_service.interpret("filtro Mahle Gol 2001")

    assert calls == ["same-model"]


def test_missing_primary_model_configuration_never_calls_provider():
    with patch.dict("os.environ", {"RADAR_CHAT_MODEL": "", "RADAR_CHAT_FALLBACK_MODEL": "reserve"}), \
         patch("radar_worker.chat_service.Agent") as agent:
        with pytest.raises(RuntimeError, match="No valid interpretation"):
            chat_service.interpret("filtro Mahle Gol 2001")

    agent.assert_not_called()


def test_http_input_limit_rejects_overlong_question_before_model_call():
    # Local loopback only. The service rejects >500 characters; it does not truncate.
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    import json
    import os

    server = ThreadingHTTPServer(("127.0.0.1", 0), chat_service.Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with patch.dict(os.environ, {"RADAR_CHAT_SERVICE_TOKEN": "t" * 40}), \
             patch("radar_worker.chat_service.interpret") as interpret:
            request = Request(
                f"http://127.0.0.1:{server.server_port}/interpret",
                data=json.dumps({"question": "x" * 501}).encode(),
                headers={"Content-Type": "application/json", "Authorization": "Bearer " + "t" * 40},
                method="POST",
            )
            with pytest.raises(HTTPError) as error:
                urlopen(request, timeout=2)
            assert error.value.code == 400
            interpret.assert_not_called()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("question", [
    "meu email é cliente@example.com",
    "pastilha Gol, me liga 21 99999-1234",
    "pastilha Gol, ligue (021) 99999-1234",
    "veja https://example.com/peca",
])
def test_contact_details_never_reach_the_provider(question):
    with patch.dict("os.environ", {"RADAR_CHAT_MODEL": "primary"}), \
         patch("radar_worker.chat_service.Agent") as agent:
        with pytest.raises(ValueError):
            chat_service.interpret(question)

    agent.assert_not_called()


@pytest.mark.parametrize("question", [
    "pastilha Bosch 0986494123",
    "embreagem LuK 619315600",
    "filtro Mahle OC123 Gol 2001",
])
def test_part_codes_are_not_mistaken_for_phone_numbers(question):
    class SyntheticAgent:
        def __init__(self, model, **kwargs):
            pass

        def run_sync(self, text, *, usage_limits):
            return SimpleNamespace(output={"query": text})

    with patch.dict("os.environ", {"RADAR_CHAT_MODEL": "primary"}), \
         patch("radar_worker.chat_service.Agent", SyntheticAgent), \
         patch("radar_worker.chat_service.record_usage"):
        assert chat_service.interpret(question).query == question
