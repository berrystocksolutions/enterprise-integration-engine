import json

import httpx
import pytest
from local_inference_demo import run_demo, run_openai_compatible_demo
from pydantic import ValidationError


def test_synthetic_diagnostics_are_sent_only_to_local_ollama() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11434/api/generate"
        body = json.loads(request.content)
        assert body["model"] == "smollm2:135m"
        assert body["stream"] is False
        assert body["keep_alive"] == 0
        assert "demo/example-service" in body["prompt"]
        return httpx.Response(
            200, json={"model": "smollm2:135m", "response": "Synthetic result.", "done": True}
        )

    assert run_demo(httpx.MockTransport(handle)) == "Synthetic result."


@pytest.mark.parametrize(
    "payload",
    [
        {"model": "other", "response": "text", "done": True},
        {"model": "smollm2:135m", "response": "", "done": True},
        {"model": "smollm2:135m", "response": "text", "done": False},
    ],
)
def test_invalid_or_incomplete_responses_fail(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        run_demo(httpx.MockTransport(lambda request: httpx.Response(200, json=payload)))


def test_http_error_is_not_treated_as_success() -> None:
    with pytest.raises(httpx.HTTPStatusError):
        run_demo(httpx.MockTransport(lambda request: httpx.Response(503)))


def test_openai_compatible_chat_completions_contract() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11434/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer ollama"
        body = json.loads(request.content)
        assert body["model"] == "smollm2:135m"
        assert body["stream"] is False
        assert body["messages"][0]["role"] == "user"
        assert "demo/example-service" in body["messages"][0]["content"]
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-synthetic",
                "object": "chat.completion",
                "model": "smollm2:135m",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Synthetic result."},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    assert run_openai_compatible_demo(httpx.MockTransport(handle)) == "Synthetic result."
