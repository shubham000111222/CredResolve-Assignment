"""Exercise the real OpenAI-compatible provider path against a local stub server.

No API key exists in this environment, so the hosted models cannot be called. What *can* be
verified is everything between the app and the wire: the base-URL override, the bearer
token, request shape, tool-call parsing, retry/backoff behaviour, failure logging and the
`llm_calls` bookkeeping. A local HTTP server stands in for the provider.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

RESPONSE_TEXT = "The 450X is ₹1,40,000 ex-showroom."


class StubProvider:
    """Tiny OpenAI-compatible server with switchable behaviour."""

    def __init__(self) -> None:
        self.mode = "text"
        self.requests: list[dict] = []
        self.auth_headers: list[str | None] = []
        self.payload_builder = None  # optional: (request_body) -> response payload
        self.scripted: list[str] = []  # optional queue of assistant contents
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server API
                length = int(self.headers.get("content-length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                outer.requests.append(body)
                outer.auth_headers.append(self.headers.get("authorization"))

                if outer.mode == "error":
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b'{"error": {"message": "stub failure"}}')
                    return

                if outer.mode == "tools":
                    message = {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "get_product",
                                    "arguments": '{"product_id": "ather-450x"}',
                                },
                            }
                        ],
                    }
                else:
                    message = {"role": "assistant", "content": RESPONSE_TEXT}

                if outer.scripted and outer.mode == "text":
                    content = (
                        outer.scripted.pop(0) if len(outer.scripted) > 1 else outer.scripted[0]
                    )
                    raw = json.dumps(
                        {
                            "id": "chatcmpl-stub",
                            "object": "chat.completion",
                            "created": 0,
                            "model": body.get("model", "stub"),
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {"role": "assistant", "content": content},
                                    "finish_reason": "stop",
                                }
                            ],
                            "usage": {
                                "prompt_tokens": 400,
                                "completion_tokens": 80,
                                "total_tokens": 480,
                            },
                        }
                    ).encode()
                    self.send_response(200)
                    self.send_header("content-type", "application/json")
                    self.send_header("content-length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                builder = getattr(outer, "payload_builder", None)
                payload = (
                    builder(body)
                    if builder
                    else {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion",
                        "created": 0,
                        "model": body.get("model", "stub"),
                        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                        "usage": {
                            "prompt_tokens": 120,
                            "completion_tokens": 24,
                            "total_tokens": 144,
                        },
                    }
                )
                raw = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args: object) -> None:  # keep test output clean
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self) -> StubProvider:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture()
def stub(monkeypatch):
    from app.agent import llm as llm_module
    from app.settings import get_settings

    with StubProvider() as server:
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("OPENAI_BASE_URL", server.base_url)
        monkeypatch.setenv("GEMINI_API_KEY", "")
        get_settings.cache_clear()

        real_models_config = llm_module.models_config
        monkeypatch.setattr(
            llm_module,
            "models_config",
            lambda: {
                **real_models_config(),
                "timeouts": {"request_seconds": 5, "max_retries": 1, "retry_backoff_seconds": 0},
            },
        )
        yield server
    get_settings.cache_clear()


def test_text_completion_uses_the_configured_base_url_and_token(stub, db):
    from app.agent.llm import LLMClient
    from app.db.models import LLMCall

    result = LLMClient(trace_id="trace-stub").complete(
        [{"role": "user", "content": "Price of 450X?"}], purpose="chat"
    )

    assert result.content == RESPONSE_TEXT
    assert result.provider == "openai"
    assert result.in_tokens == 120 and result.out_tokens == 24
    assert stub.auth_headers[0] == "Bearer test-key"
    assert stub.requests[0]["model"] == "gpt-4o-mini"

    rows = db.query(LLMCall).filter_by(trace_id="trace-stub").all()
    assert len(rows) == 1
    assert rows[0].success is True
    assert rows[0].cost_usd > 0  # priced from config/models.yaml, not zero


def test_tool_calls_are_parsed_into_requests(stub):
    from app.agent.llm import LLMClient

    stub.mode = "tools"
    result = LLMClient(trace_id="trace-tools").complete(
        [{"role": "user", "content": "What's the price?"}],
        purpose="chat",
        tools=[{"name": "get_product", "description": "lookup", "parameters": {"type": "object"}}],
    )

    assert result.tool_calls[0].name == "get_product"
    assert result.tool_calls[0].arguments == {"product_id": "ather-450x"}
    assert stub.requests[0]["tool_choice"] == "auto"


def test_provider_errors_are_retried_then_raised_and_logged(stub, db):
    from app.agent.llm import LLMClient, LLMUnavailable
    from app.db.models import LLMCall

    stub.mode = "error"
    with pytest.raises(LLMUnavailable):
        LLMClient(trace_id="trace-fail").complete(
            [{"role": "user", "content": "hello"}], purpose="chat"
        )

    # One initial attempt plus one retry, each logged as a failure.
    assert len(stub.requests) == 2
    rows = db.query(LLMCall).filter_by(trace_id="trace-fail").all()
    assert len(rows) == 2
    assert all(row.success is False for row in rows)
    assert "500" in (rows[0].error or "") or "Server" in (rows[0].error or "")


def test_structured_output_rejects_non_json(stub):
    from app.agent.llm import LLMClient, StructuredOutputError

    stub.mode = "text"
    with pytest.raises(StructuredOutputError):
        LLMClient(trace_id="trace-json").complete_json(
            [{"role": "user", "content": "return json"}], purpose="analysis"
        )
