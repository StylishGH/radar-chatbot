import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pydantic import ValidationError

from radar_worker import chat_service


class FakeAgent:
    calls = []

    def __init__(self, model, **kwargs):
        self.model = model
        self.calls.append((model, kwargs))

    def run_sync(self, question, *, usage_limits):
        if self.model == "primary-model":
            raise RuntimeError("synthetic primary failure")
        return SimpleNamespace(output=chat_service.CatalogIntent(query="filtro Mahle Gol"))


class ConversationTests(unittest.TestCase):
    def test_accepts_dialogue_and_catalog_handoff(self):
        dialogue = chat_service.Conversation(
            mode="chat", topic="help", text=" Posso ajudar a achar ofertas de peças pro seu carro. ",
        )
        self.assertEqual(dialogue.text, "Posso ajudar a achar ofertas de peças pro seu carro.")
        catalog = chat_service.Conversation(mode="catalog", topic="search", text="")
        self.assertEqual(catalog.model_dump(), {"mode": "catalog", "topic": "search", "text": ""})

    def test_catalog_route_drops_any_text_the_model_added(self):
        routed = chat_service.Conversation(mode="catalog", topic="search", text="Temos por R$ 20 em estoque!")
        self.assertEqual(routed.text, "")

    def test_rejects_non_dialogue_output(self):
        for mode, topic, text in (
            ("chat", "search", "Posso ajudar com peças."),
            ("chat", "help", "  "),
            ("catalog", "help", ""),
            ("chat", "help", "É só usar print('oi')."),
            ("chat", "help", "Defina total = soma."),
            ("chat", "help", "Essa pastilha dá certo."),
            ("chat", "help", "Funciona no Gol."),
        ):
            with self.subTest(mode=mode, topic=topic, text=text), self.assertRaises(ValidationError):
                chat_service.Conversation(mode=mode, topic=topic, text=text)

    def test_converse_validates_openrouter_reply_before_returning_it(self):
        reply = {"mode": "chat", "topic": "help", "text": "from pathlib import Path"}
        with patch.dict(os.environ, {"RADAR_DIALOG_MODEL": "openrouter:synthetic"}), \
             patch.object(chat_service, "Agent") as agent, \
             patch.object(chat_service, "record_usage") as record_usage:
            agent.return_value.run_sync.return_value = SimpleNamespace(output=reply)
            with self.assertRaisesRegex(RuntimeError, "conversation unavailable"):
                chat_service.converse("Me ensina Python?", "new")
        self.assertTrue(record_usage.call_args.kwargs["failed"])

    def test_converse_validates_ollama_reply_before_returning_it(self):
        reply = {"mode": "catalog", "topic": "search", "text": ""}
        with patch.dict(os.environ, {
            "RADAR_DIALOG_MODEL": "ollama:synthetic",
            "RADAR_OLLAMA_URL": "http://ollama.invalid",
        }), patch.object(chat_service.httpx, "post") as post, \
             patch.object(chat_service, "record_usage") as record_usage:
            post.return_value.json.return_value = {
                "done": True,
                "done_reason": "stop",
                "message": {"content": json.dumps(reply)},
            }
            result = chat_service.converse("Oi, tem alguma pastilha para o meu carro?", "welcome")
        self.assertEqual(result.model_dump(), reply)
        self.assertFalse(record_usage.call_args.kwargs["failed"])

    def test_targeted_purposes_use_their_task_without_conversation_topic(self):
        reply = {"mode": "chat", "topic": "help", "text": "Boa tarde! Qual é o ano do Gol?"}
        with patch.dict(os.environ, {"RADAR_DIALOG_MODEL": "openrouter:synthetic"}), \
             patch.object(chat_service, "Agent") as agent, \
             patch.object(chat_service, "record_usage"):
            agent.return_value.run_sync.return_value = SimpleNamespace(output=reply)
            for purpose, task in (
                ("year", "o ano do veículo"),
                ("engine", "qual é o motor do veículo"),
                ("boundary", "encontrar autopeças"),
                ("overview", "pelo veículo ou pela peça"),
            ):
                with self.subTest(purpose=purpose):
                    result = chat_service.converse("Boa tarde | Gol", "welcome", purpose)
                    instructions = agent.call_args.kwargs["instructions"]
                    self.assertEqual(agent.call_args.kwargs["retries"], 1)
                    self.assertEqual(agent.return_value.run_sync.call_args.kwargs["usage_limits"].request_limit, 2)
                    self.assertIn(task, instructions)
                    self.assertNotIn("Tema da interação anterior", instructions)
                    if purpose in ("year", "engine"):
                        self.assertEqual(json.loads(agent.return_value.run_sync.call_args.args[0]),
                                         {"modelo_do_veiculo": "Gol", "cumprimento": "Boa tarde"})
                    self.assertEqual(result.model_dump(), reply)

    def test_targeted_purpose_rejects_unrelated_or_digit_bearing_output(self):
        with patch.dict(os.environ, {"RADAR_DIALOG_MODEL": "openrouter:synthetic"}), \
             patch.object(chat_service, "Agent") as agent, \
             patch.object(chat_service, "record_usage"):
            for reply in (
                {"mode": "catalog", "topic": "search", "text": ""},
                {"mode": "chat", "topic": "smalltalk", "text": "Tudo certo por aqui!"},
                {"mode": "chat", "topic": "help", "text": "Qual é o motor do Peugeot 208?"},
            ):
                with self.subTest(reply=reply), self.assertRaisesRegex(RuntimeError, "conversation unavailable"):
                    agent.return_value.run_sync.return_value = SimpleNamespace(output=reply)
                    chat_service.converse("Peugeot 208", "new", "engine")

    def test_http_accepts_optional_purpose_and_rejects_others(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), chat_service.Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            env = {
                "RADAR_CHAT_SERVICE_TOKEN": "t" * 40,
                "RADAR_DIALOG_MODEL": "openrouter:synthetic",
            }
            reply = {"mode": "chat", "topic": "help", "text": "Qual é o ano do Gol?"}
            with patch.dict(os.environ, env), patch.object(chat_service, "Agent") as agent, \
                 patch.object(chat_service, "record_usage"):
                agent.return_value.run_sync.return_value = SimpleNamespace(output=reply)
                for field, expected_status in (
                    ({}, 200),
                    ({"purpose": "year"}, 200),
                    ({"purpose": "unknown"}, 400),
                    ({"purpose": None}, 400),
                ):
                    with self.subTest(field=field):
                        agent.reset_mock()
                        request = Request(
                            f"http://127.0.0.1:{server.server_port}/conversation",
                            data=json.dumps({"question": "Gol", **field}).encode(),
                            headers={"Content-Type": "application/json", "Authorization": "Bearer " + "t" * 40},
                            method="POST",
                        )
                        if expected_status == 200:
                            with urlopen(request, timeout=2) as response:
                                self.assertEqual(response.status, expected_status)
                                self.assertEqual(json.load(response), reply)
                            instructions = agent.call_args.kwargs["instructions"]
                            self.assertEqual("o ano do veículo" in instructions, field.get("purpose") == "year")
                        else:
                            with self.assertRaises(HTTPError) as caught:
                                urlopen(request, timeout=2)
                            self.assertEqual(caught.exception.code, expected_status)
                            agent.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=2)


class ChatServiceTests(unittest.TestCase):
    def test_supabase_header_for_secret_keys_and_legacy_service_jwts(self):
        for key in ("sb_secret_synthetic", "eyJ.synthetic.jwt"):
            with self.subTest(key_type=key.split("_")[0]), patch.dict(os.environ, {
                "SUPABASE_URL": "https://supabase.invalid",
                "SUPABASE_SERVICE_ROLE_KEY": key,
            }), patch.object(chat_service.httpx, "post") as post:
                chat_service.record_usage("model", "model", 0, None)
                headers = post.call_args.kwargs["headers"]
                self.assertEqual(headers["apikey"], key)
                if key.startswith("sb_secret_"):
                    self.assertNotIn("Authorization", headers)
                else:
                    self.assertEqual(headers["Authorization"], "Bearer " + key)

    def test_usage_records_known_fallback_cost_and_only_telemetry(self):
        primary = "openrouter:primary-model"
        fallback = "openrouter:fallback-model"
        result = SimpleNamespace(
            usage=SimpleNamespace(input_tokens=13, output_tokens=7),
            response=SimpleNamespace(provider_details={"cost": "0.00125"}),
        )
        captured = {}

        def capture(url, **kwargs):
            captured.update(url=url, **kwargs)

        with patch.dict(os.environ, {
            "SUPABASE_URL": "https://supabase.invalid/",
            "SUPABASE_SERVICE_ROLE_KEY": "synthetic-service-key",
        }), patch.object(chat_service.httpx, "post", side_effect=capture), \
             patch.object(chat_service, "monotonic", return_value=100.25):
            chat_service.record_usage(primary, fallback, 100.0, result)

        payload = captured["json"]
        self.assertEqual(captured["url"], "https://supabase.invalid/rest/v1/ai_usage_logs")
        self.assertEqual(payload["status"], "fallback")
        self.assertEqual(payload["requested_model"], primary)
        self.assertEqual(payload["model"], fallback)
        self.assertEqual(payload["provider"], "openrouter")
        self.assertEqual(payload["prompt_tokens"], 13)
        self.assertEqual(payload["completion_tokens"], 7)
        self.assertEqual(payload["total_tokens"], 20)
        self.assertEqual(payload["cost_usd"], 0.00125)
        self.assertTrue(payload["cost_reported"])
        self.assertEqual(payload["latency_ms"], 250)
        self.assertEqual(set(payload), {
            "source", "provider", "model", "requested_model", "prompt_tokens",
            "completion_tokens", "total_tokens", "cost_usd", "cost_reported",
            "latency_ms", "status",
        })
        self.assertEqual(captured["headers"]["apikey"], "synthetic-service-key")
        serialized = json.dumps(payload)
        self.assertNotIn("tem filtro", serialized)
        self.assertNotIn("question", serialized)
        self.assertNotIn("synthetic-service-key", serialized)

    def test_usage_marks_unknown_cost_without_failing_and_does_not_log_prompt(self):
        result = SimpleNamespace(
            usage=SimpleNamespace(input_tokens=2, output_tokens=3),
            response=SimpleNamespace(provider_details={"cost": "unknown"}),
        )
        captured = {}
        with patch.dict(os.environ, {
            "SUPABASE_URL": "http://supabase.invalid",
            "SUPABASE_SERVICE_ROLE_KEY": "synthetic-only",
        }), patch.object(chat_service.httpx, "post", side_effect=lambda url, **kwargs: captured.update(kwargs)):
            chat_service.record_usage("primary", "primary", 1.0, result)

        self.assertEqual(captured["json"]["cost_usd"], 0)
        self.assertFalse(captured["json"]["cost_reported"])
        self.assertEqual(captured["json"]["status"], "ok")
        self.assertEqual(captured["json"]["total_tokens"], 5)
        self.assertNotIn("text", json.dumps(captured["json"]).lower())

    def test_usage_logs_error_without_request_text_or_provider_result(self):
        captured = {}
        with patch.dict(os.environ, {
            "SUPABASE_URL": "http://supabase.invalid",
            "SUPABASE_SERVICE_ROLE_KEY": "synthetic-only",
        }), patch.object(chat_service.httpx, "post", side_effect=lambda url, **kwargs: captured.update(kwargs)):
            chat_service.record_usage("primary", "fallback", 5.0, None)

        payload = captured["json"]
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["provider"], "fallback")
        self.assertEqual(payload["prompt_tokens"], 0)
        self.assertEqual(payload["completion_tokens"], 0)
        self.assertEqual(payload["cost_usd"], 0)
        self.assertFalse(payload["cost_reported"])
        self.assertEqual(set(payload), {
            "source", "provider", "model", "requested_model", "prompt_tokens",
            "completion_tokens", "total_tokens", "cost_usd", "cost_reported",
            "latency_ms", "status",
        })

    def test_primary_failure_uses_fallback_and_returns_validated_output(self):
        FakeAgent.calls = []
        with patch.dict(os.environ, {
            "RADAR_CHAT_MODEL": "primary-model",
            "RADAR_CHAT_FALLBACK_MODEL": "fallback-model",
        }), patch.object(chat_service, "Agent", FakeAgent), \
             patch.object(chat_service, "record_usage"):
            result = chat_service.interpret("tem filtro Mahle pro Gol?")
        self.assertEqual(result.query, "filtro Mahle Gol")
        self.assertEqual([call[0] for call in FakeAgent.calls], ["primary-model", "fallback-model"])
        self.assertEqual(FakeAgent.calls[0][1]["retries"], 0)

    def test_all_models_fail_returns_controlled_error(self):
        class FailedAgent(FakeAgent):
            def run_sync(self, question, *, usage_limits):
                raise RuntimeError("synthetic provider failure")

        with patch.dict(os.environ, {
            "RADAR_CHAT_MODEL": "primary-model",
            "RADAR_CHAT_FALLBACK_MODEL": "fallback-model",
        }), patch.object(chat_service, "Agent", FailedAgent), \
             patch.object(chat_service, "record_usage"):
            with self.assertRaisesRegex(RuntimeError, "No valid interpretation"):
                chat_service.interpret("tem filtro?")

    def test_http_rejects_unauthorized_request_before_model_call(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), chat_service.Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            with patch.dict(os.environ, {"RADAR_CHAT_SERVICE_TOKEN": "x" * 40}),                  patch.object(chat_service, "interpret") as model:
                request = Request(
                    f"http://127.0.0.1:{server.server_port}/interpret",
                    data=json.dumps({"question": "filtro Mahle"}).encode(),
                    headers={"Content-Type": "application/json", "Authorization": "Bearer wrong"},
                    method="POST",
                )
                with self.assertRaises(HTTPError) as caught:
                    urlopen(request, timeout=2)
                self.assertEqual(caught.exception.code, 401)
                model.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=2)

    def test_authorized_http_returns_structured_output(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), chat_service.Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            with patch.dict(os.environ, {"RADAR_CHAT_SERVICE_TOKEN": "x" * 40}),                  patch.object(chat_service, "interpret",
                              return_value=chat_service.CatalogIntent(query="filtro Mahle")):
                request = Request(
                    f"http://127.0.0.1:{server.server_port}/interpret",
                    data=json.dumps({"question": "tem filtro Mahle?"}).encode(),
                    headers={"Content-Type": "application/json", "Authorization": "Bearer " + "x" * 40},
                    method="POST",
                )
                with urlopen(request, timeout=2) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.load(response), {"query": "filtro Mahle"})
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
