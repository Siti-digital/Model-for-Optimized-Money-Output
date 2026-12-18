"""The model provider switch: Ollama (default) and an OpenAI-compatible API such as Amazon Bedrock.

No network: httpx is replaced by a stub that records each request and answers like the real server.
"""
import importlib
import json
import os
import unittest
from unittest import mock


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _load(env):
    with mock.patch.dict(os.environ, env, clear=False):
        import llm_provider
        return importlib.reload(llm_provider)


class OpenAICompatibleTest(unittest.TestCase):
    ENV = {"AI_PROVIDER": "openai", "LLM_BASE_URL": "https://bedrock-mantle.us-east-1.api.aws/v1/",
           "LLM_API_KEY": "test-key"}

    def setUp(self):
        self.p = _load(self.ENV)

    def tearDown(self):
        with mock.patch.dict(os.environ, {"AI_PROVIDER": "ollama"}):
            import llm_provider
            importlib.reload(llm_provider)

    def test_chat_sends_chat_completions_with_bearer_key_and_json_mode(self):
        seen = []

        def post(url, json=None, headers=None, timeout=None):
            seen.append((url, json, headers))
            return _Resp(200, {"choices": [{"message": {"content": '{"ok": 1}'}}]})

        with mock.patch("httpx.post", post):
            out = self.p.chat([{"role": "user", "content": "hi"}], "qwen.qwen3-coder-30b-a3b-instruct",
                              json_mode=True, max_tokens=50)
        self.assertEqual(out, '{"ok": 1}')
        url, body, headers = seen[0]
        self.assertEqual(url, "https://bedrock-mantle.us-east-1.api.aws/v1/chat/completions")
        self.assertEqual(headers, {"Authorization": "Bearer test-key"})
        self.assertEqual(body["model"], "qwen.qwen3-coder-30b-a3b-instruct")
        self.assertEqual(body["max_tokens"], 50)
        self.assertEqual(body["temperature"], 0.0)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertNotIn("options", body)

    def test_json_mode_is_dropped_when_the_model_rejects_it(self):
        bodies = []

        def post(url, json=None, headers=None, timeout=None):
            bodies.append(dict(json))
            if "response_format" in json:
                return _Resp(400, {"error": "response_format is not supported for this model"})
            return _Resp(200, {"choices": [{"message": {"content": "{}"}}]})

        with mock.patch("httpx.post", post):
            self.assertEqual(self.p.chat([], "m", json_mode=True), "{}")
        self.assertEqual(len(bodies), 2)
        self.assertNotIn("response_format", bodies[1])

    def test_errors_become_provider_errors(self):
        with mock.patch("httpx.post", lambda *a, **k: _Resp(402, {"error": "no credits"})):
            with self.assertRaises(self.p.ProviderError) as cm:
                self.p.chat([], "m")
        self.assertIn("402", str(cm.exception))

        def boom(*a, **k):
            raise ConnectionError("down")

        with mock.patch("httpx.post", boom):
            with self.assertRaises(self.p.ProviderError):
                self.p.chat([], "m")

    def test_list_models_reads_the_models_endpoint(self):
        def get(url, headers=None, timeout=None):
            self.assertEqual(url, "https://bedrock-mantle.us-east-1.api.aws/v1/models")
            return _Resp(200, {"data": [{"id": "qwen.qwen3-coder-30b-a3b-instruct"}, {"id": "openai.gpt-oss-120b"}]})

        with mock.patch("httpx.get", get):
            self.assertIn("qwen.qwen3-coder-30b-a3b-instruct", self.p.list_models())

    def test_missing_base_url_is_a_clear_error(self):
        p = _load({"AI_PROVIDER": "openai", "LLM_BASE_URL": ""})
        with self.assertRaises(p.ProviderError) as cm:
            p.chat([], "m")
        self.assertIn("LLM_BASE_URL", str(cm.exception))

    def test_agent_model_is_chat_openai(self):
        try:
            import langchain_openai  # noqa: F401
        except ImportError:
            self.skipTest("langchain-openai not installed")
        m = self.p.chat_model("qwen.qwen3-coder-30b-a3b-instruct", max_tokens=100, num_ctx=4096)
        self.assertEqual(type(m).__name__, "ChatOpenAI")
        self.assertEqual(m.model_name, "qwen.qwen3-coder-30b-a3b-instruct")
        self.assertEqual(m.temperature, 0)


class OllamaDefaultTest(unittest.TestCase):
    def test_default_is_ollama_native_api(self):
        p = _load({"AI_PROVIDER": "ollama", "OLLAMA_URL": "http://gpu:11434", "OLLAMA_API_KEY": "k"})
        seen = []

        def post(url, json=None, headers=None, timeout=None):
            seen.append((url, json, headers))
            return _Resp(200, {"message": {"content": "hello"}})

        with mock.patch("httpx.post", post):
            self.assertEqual(p.chat([], "qwen3-coder:30b", json_mode=True, num_ctx=8192), "hello")
        url, body, headers = seen[0]
        self.assertEqual(url, "http://gpu:11434/api/chat")
        self.assertEqual(body["format"], "json")
        self.assertEqual(body["options"]["num_ctx"], 8192)
        self.assertEqual(headers, {"Authorization": "Bearer k"})

    def test_bad_provider_name_fails_fast(self):
        with self.assertRaises(RuntimeError):
            _load({"AI_PROVIDER": "bedrock"})
        _load({"AI_PROVIDER": "ollama"})


if __name__ == "__main__":
    unittest.main()
