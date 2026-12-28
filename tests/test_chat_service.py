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

from radar_worker import chat_service, dialogue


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

    def converse(self, choice, question="Oi", purpose="dialogue"):
        with patch.dict(os.environ, {"RADAR_DIALOG_MODEL": "openrouter:synthetic"}), \
             patch.object(chat_service, "Agent") as agent, \
             patch.object(chat_service, "record_usage") as record_usage:
            agent.return_value.run_sync.return_value = SimpleNamespace(output=choice)
            try:
                return chat_service.converse(question, "new", purpose), agent, record_usage
            except RuntimeError as error:
                return error, agent, record_usage

    def test_unknown_intent_is_a_controlled_error(self):
        result, _, record_usage = self.converse({"intent": "sell", "text": "Compre já"})
        self.assertEqual(str(result), "conversation unavailable")
        self.assertTrue(record_usage.call_args.kwargs["failed"])

    def test_model_text_never_reaches_the_customer_outside_social_intents(self):
        for intent in ("how_to_search", "about", "store", "repair", "out_of_scope", "unclear"):
            with self.subTest(intent=intent):
                result, _, _ = self.converse({"intent": intent, "text": "Pode rodar um pouco, sem problema"})
                self.assertEqual(result.text, dialogue.REPLIES[intent])
                self.assertEqual((result.mode, result.topic), ("chat", "help"))

    def test_catalog_intent_drops_the_text(self):
        result, _, _ = self.converse({"intent": "catalog", "text": "Temos em estoque"})
        self.assertEqual(result.model_dump(), {"mode": "catalog", "topic": "search", "text": ""})

    def test_social_text_is_kept_when_harmless_and_replaced_when_not(self):
        kept, _, _ = self.converse({"intent": "smalltalk", "text": "Que dia puxado, hein?"})
        self.assertEqual((kept.topic, kept.text), ("smalltalk", "Que dia puxado, hein?"))
        replaced, _, _ = self.converse({"intent": "greeting", "text": "Oi! Essa peça serve no seu Gol."}, "opa, bom dia")
        self.assertEqual((replaced.topic, replaced.text), ("welcome", "Bom dia! Como posso ajudar?"))

    def test_ollama_reply_follows_the_same_path(self):
        with patch.dict(os.environ, {
            "RADAR_DIALOG_MODEL": "ollama:synthetic",
            "RADAR_OLLAMA_URL": "http://ollama.invalid",
        }), patch.object(chat_service.httpx, "post") as post, \
             patch.object(chat_service, "record_usage") as record_usage:
            post.return_value.json.return_value = {
                "done": True, "done_reason": "stop",
                "message": {"content": json.dumps({"intent": "repair", "text": "Pode rodar"})},
            }
            result = chat_service.converse("Posso rodar assim?", "welcome")
        self.assertEqual(result.text, dialogue.REPLIES["repair"])
        self.assertFalse(record_usage.call_args.kwargs["failed"])

    def test_every_fixed_reply_respects_the_public_contract(self):
        for text in (*dialogue.REPLIES.values(), dialogue.fixed_reply("Boa tarde | Gol", "year")):
            with self.subTest(text=text):
                chat_service.Conversation(mode="chat", topic="help", text=text)

    def test_targeted_purposes_never_call_a_model(self):
        for question, purpose, expected in (
            ("Gol", "year", "Qual é o ano do seu Gol?"),
            ("boa tarde | Gol", "engine", "Boa tarde! Qual é o motor do seu Gol?"),
            ("qualquer texto", "boundary", dialogue.BOUNDARY),
            ("qualquer texto", "overview", dialogue.ABOUT),
        ):
            with self.subTest(purpose=purpose):
                result, agent, _ = self.converse(None, question, purpose)
                self.assertEqual(result.text, expected)
                agent.assert_not_called()

    def test_digit_bearing_model_name_is_still_refused(self):
        result, _, _ = self.converse(None, "Peugeot 208", "engine")
        self.assertIsInstance(result, RuntimeError)

    def test_http_accepts_optional_purpose_and_rejects_others(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), chat_service.Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            env = {
                "RADAR_CHAT_SERVICE_TOKEN": "t" * 40,
                "RADAR_DIALOG_MODEL": "openrouter:synthetic",
            }
            choice = {"intent": "greeting", "text": "Oi! Tudo bem?"}
            social = {"mode": "chat", "topic": "welcome", "text": "Oi! Tudo bem?"}
            year = {"mode": "chat", "topic": "help", "text": "Qual é o ano do seu Gol?"}
            with patch.dict(os.environ, env), patch.object(chat_service, "Agent") as agent, \
                 patch.object(chat_service, "record_usage"):
                agent.return_value.run_sync.return_value = SimpleNamespace(output=choice)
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
                                self.assertEqual(json.load(response), year if field else social)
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
