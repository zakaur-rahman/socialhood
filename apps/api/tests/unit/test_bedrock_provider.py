"""The Bedrock provider (TR-AI-02, TR-AI-03) against a stubbed bedrock-runtime client, no network.

Every Converse call carries the system prompt, temperature and maxTokens; our "model" turns become
"assistant" and same-role turns merge. Structured output: the schema in the system prompt, JSON
found inside fences or text, one retry with the error, then invalid_output. AWS errors map to
AIError codes; filtered answers are blocked. Titan embeddings: one call per text, side by side,
in order, normalised.
"""

from __future__ import annotations

import io
import json
import math
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import pytest
from botocore.exceptions import ClientError, NoCredentialsError
from pydantic import BaseModel

from socialhood.ai.bedrock import BedrockProvider, embed_text, json_text, messages
from socialhood.ai.provider import AIError, Turn
from socialhood.settings import AppEnv, Settings

MODEL = "moonshotai.kimi-k2.5"


class Verdict(BaseModel):
    label: Literal["yes", "no"]
    score: float


def response(
    text: str,
    *,
    tokens_in: int = 50,
    tokens_out: int = 7,
    stop: str = "end_turn",
    reasoning: bool = False,
) -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"text": text}]
    if reasoning:
        content.insert(0, {"reasoningContent": {"reasoningText": {"text": "thinking..."}}})
    return {
        "output": {"message": {"role": "assistant", "content": content}},
        "stopReason": stop,
        "usage": {"inputTokens": tokens_in, "outputTokens": tokens_out},
    }


def client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "no"}}, "Converse")


@dataclass
class FakeClient:
    """``bedrock-runtime``: records every call and answers from a queue (the last one repeats)."""

    answers: list[Any] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    embed_calls: list[dict[str, Any]] = field(default_factory=list)
    dim: int = 1024

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, BaseException):
            raise answer
        if callable(answer):
            result: dict[str, Any] = answer()
            return result
        assert isinstance(answer, dict)
        return answer

    def invoke_model(self, **kwargs: Any) -> dict[str, Any]:
        self.embed_calls.append(kwargs)
        text = json.loads(kwargs["body"])["inputText"]
        # Later texts answer sooner, so order is only kept if the provider keeps it.
        time.sleep(0.001 * (10 - len(self.embed_calls) % 10))
        first = float(len(text))
        vector = [first, 4.0] + [0.0] * (self.dim - 2)
        return {"body": io.BytesIO(json.dumps({"embedding": vector}).encode())}


def provider(*answers: Any, dim: int = 1024, **settings: Any) -> tuple[BedrockProvider, FakeClient]:
    client = FakeClient(answers=list(answers), dim=dim)
    config = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env=AppEnv.TEST,
        **settings,
    )
    return BedrockProvider(config, client=client), client


async def json_call(p: BedrockProvider, **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "task": "analysis",
        "schema": Verdict,
        "system": "You classify.",
        "contents": [Turn("user", "Is it free?"), Turn("model", "Yes."), Turn("user", "Sure?")],
        "model": MODEL,
        "max_output_tokens": 400,
        "temperature": 0.0,
        "timeout_s": 8,
    }
    return await p.generate_json(**{**values, **overrides})


async def test_valid_json_and_every_option_in_the_request() -> None:
    p, client = provider(response('{"label": "yes", "score": 0.9}', reasoning=True))

    result = await json_call(p)

    assert result.value == Verdict(label="yes", score=0.9)
    [call] = client.calls
    assert set(call) == {"modelId", "messages", "system", "inferenceConfig"}
    assert call["modelId"] == MODEL
    assert call["inferenceConfig"] == {"temperature": 0.0, "maxTokens": 400}
    [system] = call["system"]
    assert system["text"].startswith("You classify.\n\nAnswer with only one JSON object")
    assert json.dumps(Verdict.model_json_schema()) in system["text"]
    assert [(m["role"], m["content"][0]["text"]) for m in call["messages"]] == [
        ("user", "Is it free?"),
        ("assistant", "Yes."),
        ("user", "Sure?"),
    ]
    assert (result.input_tokens, result.output_tokens) == (50, 7)
    assert result.model == MODEL


@pytest.mark.parametrize(
    "text",
    [
        '```json\n{"label": "no", "score": 0.2}\n```',
        'Here you go: {"label": "no", "score": 0.2} Hope it helps.',
        'Sure.\n```\n{"label": "no", "score": 0.2}\n```\nDone.',
    ],
)
async def test_json_inside_fences_or_text(text: str) -> None:
    p, _ = provider(response(text))

    result = await json_call(p)

    assert result.value == Verdict(label="no", score=0.2)


def test_json_text() -> None:
    assert json_text('```json\n{"a": {"b": 1}}\n```') == '{"a": {"b": 1}}'
    assert json_text("no json here") == "no json here"


async def test_invalid_output_is_retried_once_with_the_error() -> None:
    p, client = provider(
        response('{"label": "maybe", "score": 0.5}', tokens_in=40, tokens_out=5),
        response('{"label": "no", "score": 0.1}', tokens_in=60, tokens_out=6),
    )

    result = await json_call(p)

    assert result.value.label == "no"
    _, second = client.calls
    retry = [(m["role"], m["content"][0]["text"]) for m in second["messages"]][3:]
    assert retry[0] == ("assistant", '{"label": "maybe", "score": 0.5}')
    assert retry[1][0] == "user"
    assert "label" in retry[1][1]
    assert "did not match" in retry[1][1]
    assert (result.input_tokens, result.output_tokens) == (100, 11)


async def test_output_invalid_twice_fails_the_call() -> None:
    p, client = provider(response("not json"))

    with pytest.raises(AIError) as raised:
        await json_call(p)

    assert raised.value.code == "invalid_output"
    assert not raised.value.retryable
    assert len(client.calls) == 2


async def test_text_calls_strip_and_refuse_empty_answers() -> None:
    p, client = provider(response("  Our prices start at 499.  "), response("   "))
    values: dict[str, Any] = {
        "task": "summary",
        "system": "You summarise.",
        "contents": [Turn("user", "hi")],
        "model": MODEL,
        "max_output_tokens": 300,
        "temperature": 0.4,
        "timeout_s": 12,
    }

    result = await p.generate_text(**values)
    assert result.value == "Our prices start at 499."
    assert client.calls[0]["system"] == [{"text": "You summarise."}]
    assert client.calls[0]["inferenceConfig"] == {"temperature": 0.4, "maxTokens": 300}

    with pytest.raises(AIError) as raised:
        await p.generate_text(**values)
    assert raised.value.code == "invalid_output"


async def test_a_slow_answer_is_a_retryable_timeout() -> None:
    def slow() -> dict[str, Any]:
        time.sleep(0.5)
        return response("{}")

    p, _ = provider(slow)

    with pytest.raises(AIError) as raised:
        await json_call(p, timeout_s=0.05)

    assert (raised.value.code, raised.value.retryable) == ("timeout", True)


@pytest.mark.parametrize(
    ("error", "code", "retryable"),
    [
        (client_error("ThrottlingException"), "provider_error", True),
        (client_error("ServiceUnavailableException"), "provider_error", True),
        (client_error("InternalServerException"), "provider_error", True),
        (client_error("ModelTimeoutException"), "timeout", True),
        (client_error("ValidationException"), "provider_error", False),
        (client_error("AccessDeniedException"), "not_configured", False),
        (client_error("ResourceNotFoundException"), "not_configured", False),
        (NoCredentialsError(), "not_configured", False),
    ],
)
async def test_aws_errors(error: BaseException, code: str, retryable: bool) -> None:
    p, _ = provider(error)

    with pytest.raises(AIError) as raised:
        await json_call(p)

    assert (raised.value.code, raised.value.retryable) == (code, retryable)


@pytest.mark.parametrize("stop", ["content_filtered", "guardrail_intervened"])
async def test_filtered_answers_are_blocked(stop: str) -> None:
    p, _ = provider(response("", stop=stop))

    with pytest.raises(AIError) as raised:
        await json_call(p)

    assert raised.value.code == "blocked"


def test_roles_are_mapped_and_merged() -> None:
    turns = [
        Turn("model", "Hello, how can I help?"),
        Turn("user", "Price?"),
        Turn("user", "And shipping?"),
        Turn("model", "499."),
        Turn("model", "Free shipping."),
        Turn("user", "Thanks"),
    ]

    out = messages(turns)

    assert [m["role"] for m in out] == ["user", "assistant", "user", "assistant", "user"]
    assert out[1]["content"] == [{"text": "Hello, how can I help?"}]
    assert out[2]["content"] == [{"text": "Price?"}, {"text": "And shipping?"}]
    assert out[3]["content"] == [{"text": "499."}, {"text": "Free shipping."}]


def test_chunk_titles_become_plain_text() -> None:
    assert embed_text("[Shipping] Q: Dubai?\nA: Yes.") == "Shipping: Q: Dubai?\nA: Yes."
    assert embed_text("do you ship?") == "do you ship?"


async def test_embeddings_are_normalised_and_keep_their_order() -> None:
    p, client = provider(response("{}"))
    texts = ["x" * (i + 1) for i in range(20)]

    vectors = await p.embed(texts, kind="document")

    assert len(client.embed_calls) == 20
    body = json.loads(client.embed_calls[0]["body"])
    assert body["dimensions"] == 1024
    assert body["normalize"] is True
    assert client.embed_calls[0]["modelId"] == "amazon.titan-embed-text-v2:0"
    assert all(len(v) == 1024 for v in vectors)
    assert all(math.isclose(math.sqrt(sum(x * x for x in v)), 1.0) for v in vectors)
    # The first value is the text's length before normalising: order kept across calls.
    for i, vector in enumerate(vectors):
        length = i + 1
        assert vector[0] == pytest.approx(length / math.hypot(length, 4.0))


async def test_embeddings_of_the_wrong_size_are_refused() -> None:
    p, _ = provider(response("{}"), dim=512)

    with pytest.raises(AIError) as raised:
        await p.embed(["how much?"], kind="query")

    assert raised.value.code == "invalid_output"


async def test_embed_calls_run_side_by_side_but_bounded() -> None:
    running = peak = 0
    p, client = provider(response("{}"))
    original = client.invoke_model

    def counted(**kwargs: Any) -> dict[str, Any]:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        time.sleep(0.01)
        try:
            return original(**kwargs)
        finally:
            running -= 1

    client.invoke_model = counted  # type: ignore[method-assign]
    await p.embed([f"text {i}" for i in range(30)], kind="query")

    assert 1 < peak <= 8
