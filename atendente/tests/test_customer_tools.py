"""Offline contract checks for grounded, scoped private customer tools."""
from uuid import UUID

import pytest
from pydantic_ai import Agent, models
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from radar_worker import chat_service, customer_tools


PRIMARY = "fixture:customer-primary"
FALLBACK = "fixture:customer-fallback"
CUSTOMER_ID = UUID("6aa77f70-7be4-4fcf-8754-943133b12b23")
MODEL_CHOSEN_ID = UUID("fef8a40a-8e3c-4fda-8f7a-2d6ec65bb734")
CHAT_TOKEN = "synthetic-chat-token-never-send-to-model"
CHAT_RECORD = "synthetic-chat-registration-never-send-to-model"


TOOL_CASES = [
    pytest.param("garage", "get_customer_vehicles", {}, "Quais veículos estão salvos na minha garagem?", id="get-vehicles"),
    pytest.param("garage", "add_vehicle", {
        "make": "Volkswagen", "model": "Gol", "year": "2001",
        "engine": "1.0 8V", "segment": "carro",
    }, "Adicione o carro Volkswagen Gol 2001, motor 1.0 8V.", id="add-vehicle"),
    pytest.param("garage", "update_vehicle", {
        "vehicle": "Gol 2001", "field": "nickname", "value": "Carro da família",
    }, "Mude o apelido do Gol 2001 para Carro da família.", id="update-vehicle"),
    pytest.param("garage", "remove_vehicle", {"vehicle": "Fusca 1990"}, "Remova o Fusca 1990 da minha garagem.", id="remove-vehicle"),
    pytest.param("alerts", "get_price_alerts", {}, "Liste os alertas de preço ativos.", id="get-alerts"),
    pytest.param("alerts", "create_price_alert", {
        "part": "amortecedor Cofap", "price": "199,90", "vehicle": "Gol 2001",
    }, "Avise quando o amortecedor Cofap ficar por até 199,90 reais para o Gol 2001.", id="create-alert"),
    pytest.param("alerts", "cancel_price_alert", {"part": "filtro de óleo"}, "Cancele o alerta do filtro de óleo.", id="cancel-alert"),
    pytest.param("preferences", "save_preference", {
        "brands": "Bosch, Mann", "budget": "500",
    }, "Prefiro as marcas Bosch e Mann e meu orçamento é até 500 reais.", id="save-preference"),
    pytest.param("fitment", "check_compatibility", {}, "Confira se esta peça serve no meu Gol 2001.", id="check-compatibility"),
    pytest.param("search", "search_parts", {"query": "filtro de óleo Bosch Gol 2001"}, "Pesquise filtro de óleo Bosch para Gol 2001.", id="search-parts"),
]


def task(scope: str, question: str) -> customer_tools.PrivateTask:
    return customer_tools.PrivateTask(customer_id=CUSTOMER_ID, scope=scope, question=question)


def install_function_agents(monkeypatch, responder):
    monkeypatch.setenv("RADAR_CHAT_MODEL", PRIMARY)
    monkeypatch.setenv("RADAR_CHAT_FALLBACK_MODEL", FALLBACK)
    monkeypatch.setenv("RADAR_CHAT_SERVICE_TOKEN", CHAT_TOKEN)
    monkeypatch.setenv("RADAR_CHAT_REGISTRATION_RECORD", CHAT_RECORD)
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", False)
    models_seen = []
    prompts_seen = []

    def agent_factory(model, **kwargs):
        def answer(messages, info):
            models_seen.append(model)
            prompts_seen.append((str(messages), str(kwargs)))
            return responder(model, messages, info)

        return Agent(FunctionModel(answer), **kwargs)

    monkeypatch.setattr(chat_service, "Agent", agent_factory)
    return models_seen, prompts_seen


def call_tool(info, name: str, args: dict, *, finish_reason="tool_call"):
    output = next((tool for tool in info.output_tools if tool.name == name), None)
    assert output is not None, f"tool output ausente: {name}"
    return ModelResponse(parts=[ToolCallPart(output.name, args)], finish_reason=finish_reason)


@pytest.mark.parametrize(("scope", "name", "args", "question"), TOOL_CASES)
def test_each_customer_tool_receives_only_grounded_string_arguments_and_backend_identity(
    monkeypatch, caplog, scope, name, args, question,
):
    def respond(_model, _messages, info):
        return call_tool(info, name, args)

    models_seen, prompts_seen = install_function_agents(monkeypatch, respond)
    result = chat_service.interpret_tool(task(scope, question))

    assert result.name == name
    assert result.fields == args
    assert result.customer_id == CUSTOMER_ID
    assert "customer_id" not in result.model_dump()
    assert all(isinstance(value, str) for value in result.fields.values())
    for key, value in result.fields.items():
        if key == "field":
            assert value == "nickname" and "apelido" in question
        elif key == "query":
            assert all(term in question.casefold() for term in value.casefold().split())
        else:
            items = value.split(", ") if key == "brands" else [value]
            assert all(term.casefold() in question.casefold() for term in items)
    assert models_seen == [PRIMARY]

    prompt_and_logs = repr(prompts_seen) + caplog.text
    for private_value in (str(CUSTOMER_ID), CHAT_TOKEN, CHAT_RECORD):
        assert private_value not in prompt_and_logs


def test_length_response_uses_configured_fallback(monkeypatch):
    def respond(model, _messages, info):
        reason = "length" if model == PRIMARY else "tool_call"
        return call_tool(info, "search_parts", {"query": "filtro de óleo Bosch"}, finish_reason=reason)

    models_seen, _prompts_seen = install_function_agents(monkeypatch, respond)
    result = chat_service.interpret_tool(task("search", "Pesquise filtro de óleo Bosch."))

    assert models_seen == [PRIMARY, FALLBACK]
    assert result.name == "search_parts"
    assert result.fields == {"query": "filtro de óleo Bosch"}
    assert result.customer_id == CUSTOMER_ID


def test_provider_may_neither_see_nor_choose_an_owner(monkeypatch):
    def respond(_model, _messages, info):
        assert all("customer_id" not in str(tool.parameters_json_schema) for tool in info.output_tools)
        return call_tool(info, "get_customer_vehicles", {"customer_id": str(UUID(int=42))})

    models_seen, _ = install_function_agents(monkeypatch, respond)
    with pytest.raises(RuntimeError):
        chat_service.interpret_tool(task("garage", "O que tenho na garagem?"))
    assert models_seen == [PRIMARY, FALLBACK]


@pytest.mark.parametrize("text", ["meu email é teste@exemplo.invalid", "Meu telefone é 21 99999-1234",
                                  "Use o perfil " + str(CUSTOMER_ID)])
def test_contact_or_account_identifiers_stay_on_the_server(text):
    with pytest.raises(ValueError):
        task("garage", text)


def test_model_cannot_replace_backend_customer_id(monkeypatch):
    def respond(model, _messages, info):
        args = {"query": "filtro de óleo Bosch"}
        if model == PRIMARY:
            args["customer_id"] = str(MODEL_CHOSEN_ID)
        return call_tool(info, "search_parts", args)

    models_seen, _prompts_seen = install_function_agents(monkeypatch, respond)
    result = chat_service.interpret_tool(task("search", "Pesquise filtro de óleo Bosch."))

    assert models_seen in ([PRIMARY], [PRIMARY, FALLBACK])
    assert result.customer_id == CUSTOMER_ID
    assert result.fields == {"query": "filtro de óleo Bosch"}
    assert "customer_id" not in result.model_dump()


@pytest.mark.parametrize(
    ("scope", "name", "question", "invented", "grounded"),
    [
        ("alerts", "create_price_alert", "Avise quando o amortecedor Cofap custar 199,90 reais.",
         {"part": "amortecedor Cofap", "price": "299,90"},
         {"part": "amortecedor Cofap", "price": "199,90"}),
        ("garage", "add_vehicle", "Adicione o Volkswagen Gol 2001, motor 1.0 8V.",
         {"make": "Volkswagen", "model": "Gol", "year": "2002", "engine": "1.0 8V"},
         {"make": "Volkswagen", "model": "Gol", "year": "2001", "engine": "1.0 8V"}),
    ],
    ids=["invented-price", "invented-year"],
)
def test_invented_price_or_year_uses_fallback_and_returns_grounded_values(
    monkeypatch, scope, name, question, invented, grounded,
):
    def respond(model, _messages, info):
        return call_tool(info, name, invented if model == PRIMARY else grounded)

    models_seen, _prompts_seen = install_function_agents(monkeypatch, respond)
    result = chat_service.interpret_tool(task(scope, question))

    assert models_seen == [PRIMARY, FALLBACK]
    assert result.name == name
    assert result.fields == grounded
    assert result.customer_id == CUSTOMER_ID


def test_two_failed_model_attempts_raise_runtime_error(monkeypatch):
    def respond(_model, _messages, info):
        return call_tool(info, "search_parts", {"query": "filtro de óleo Bosch"}, finish_reason="length")

    models_seen, _prompts_seen = install_function_agents(monkeypatch, respond)
    with pytest.raises(RuntimeError):
        chat_service.interpret_tool(task("search", "Pesquise filtro de óleo Bosch."))

    assert models_seen == [PRIMARY, FALLBACK]
