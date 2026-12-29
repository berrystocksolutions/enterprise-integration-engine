"""Send only synthetic diagnostics to a fixed local Ollama endpoint."""

from typing import Literal

import httpx
from pydantic import BaseModel, Field

MODEL = "smollm2:135m"
ENDPOINT = "http://127.0.0.1:11434/api/generate"
OPENAI_COMPATIBLE_ENDPOINT = "http://127.0.0.1:11434/v1/chat/completions"


class GenerateResponse(BaseModel):
    model: Literal["smollm2:135m"]
    response: str = Field(min_length=1)
    done: Literal[True]


class OpenAiCompatibleResponse(BaseModel):
    model: Literal["smollm2:135m"]
    choices: list[dict[str, object]] = Field(min_length=1)


def _synthetic_prompt() -> str:
    diagnostics = {
        "provider": "demo",
        "resource": "demo/example-service",
        "in_sync": True,
    }
    return (
        "In one short sentence, describe this synthetic diagnostic result. "
        f"Do not suggest changes: {diagnostics}"
    )


def run_demo(transport: httpx.BaseTransport | None = None) -> str:
    prompt = _synthetic_prompt()
    with httpx.Client(transport=transport, timeout=60, trust_env=False) as client:
        response = client.post(
            ENDPOINT,
            json={
                "model": MODEL,
                "prompt": prompt,
                "stream": False,
                "keep_alive": 0,
                "options": {"num_predict": 64, "temperature": 0},
            },
        )
        response.raise_for_status()
        return GenerateResponse.model_validate(response.json()).response


def run_openai_compatible_demo(transport: httpx.BaseTransport | None = None) -> str:
    with httpx.Client(transport=transport, timeout=60, trust_env=False) as client:
        response = client.post(
            OPENAI_COMPATIBLE_ENDPOINT,
            headers={"Authorization": "Bearer ollama"},
            json={
                "model": MODEL,
                "messages": [{"role": "user", "content": _synthetic_prompt()}],
                "max_tokens": 64,
                "temperature": 0,
                "stream": False,
            },
        )
        response.raise_for_status()
        payload = OpenAiCompatibleResponse.model_validate(response.json())
        choice = payload.choices[0]
        message = choice.get("message")
        if not isinstance(message, dict):
            raise ValueError("OpenAI-compatible response missing message")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("OpenAI-compatible response missing message content")
        return content.strip()


if __name__ == "__main__":
    print("Untrusted local-model output:", run_demo())
    print(
        "Untrusted OpenAI-compatible output:",
        run_openai_compatible_demo(),
    )
