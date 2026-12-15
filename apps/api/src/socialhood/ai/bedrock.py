"""The Amazon Bedrock provider (TR-AI-02, TR-AI-03): boto3's ``bedrock-runtime`` client, called in
a thread under the caller's timeout. Text through the Converse API, embeddings with Titan Text
Embeddings v2 through ``invoke_model``.

- Credentials: boto3's default chain (the EC2 instance role in production, ``AWS_PROFILE`` or the
  usual AWS variables locally), region ``AWS_REGION``. One client per process, made on first use.
  botocore retries a throttled or failed call ("adaptive" mode: up to 6 attempts, slowing the
  client down after throttling); the job's retry policy does the rest.
- Options: ``system``, ``temperature`` and ``maxTokens`` go in every Converse request. Our turns
  are "user" and "model"; Converse wants "user" and "assistant", starting with a user turn and
  alternating, so consecutive turns of one role become one message with several text blocks.
- Structured output: these models have no strict JSON mode, so the JSON schema goes at the end of
  the system prompt and the answer is never trusted: code fences are stripped, the text from the
  first "{" to the last "}" is validated with the schema; on failure the call is repeated once with
  the invalid answer and the validation error appended, then ``AIError("invalid_output")``. Only
  ``text`` blocks are read (a reasoning model also returns ``reasoningContent``).
- Errors: a timeout is ``AIError("timeout", retryable=True)``; throttling and AWS-side failures
  are retryable ``provider_error``s, a rejected request is not; missing credentials, no access to
  the model or an unknown model is ``not_configured``; an answer stopped by a guardrail or content
  filter is ``blocked``.
- Embeddings: Titan v2 takes one text per call, so the calls run side by side, EMBED_CONCURRENCY
  at a time, in order. Titan has no query/document task; a chunk's "[{source title}] " prefix
  becomes "{title}: ". ``dimensions`` from ``AI_EMBED_DIM``, normalised by Titan and again here
  (TR-AI-08).
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    NoCredentialsError,
    ReadTimeoutError,
)
from pydantic import ValidationError

from socialhood.ai.provider import AIError, AIResult, EmbedKind, M, Turn
from socialhood.observability.logging import get_logger
from socialhood.settings import Settings

log = get_logger(__name__)

EMBED_CONCURRENCY = 8
EMBED_TIMEOUT_S = 30.0
READ_TIMEOUT_S = 90.0  # the longest caller timeout; each call has its own asyncio timeout too
RETRYABLE_CODES = frozenset(
    {
        "ThrottlingException",
        "ServiceUnavailableException",
        "InternalServerException",
        "ModelNotReadyException",
    }
)
TIMEOUT_CODES = frozenset({"ModelTimeoutException"})
NOT_CONFIGURED_CODES = frozenset(
    {"AccessDeniedException", "ResourceNotFoundException", "UnrecognizedClientException"}
)
BLOCKED_STOPS = frozenset({"guardrail_intervened", "content_filtered"})
TITLED_CHUNK = re.compile(r"\A\[([^\]\n]{1,200})\] (.*)\Z", re.DOTALL)
FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")
JSON_INSTRUCTION = (
    "\n\nAnswer with only one JSON object (no code fences, no other text) matching this JSON "
    "schema:\n"
)
RETRY_PROMPT = (
    "Your previous answer did not match the required JSON schema: {error}\n"
    "Answer again with only JSON that matches the schema."
)


def embed_text(text: str) -> str:
    match = TITLED_CHUNK.match(text)
    return f"{match.group(1)}: {match.group(2)}" if match else text


def l2_normalize(values: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values] if norm else values


def json_text(text: str) -> str:
    """The JSON object inside an answer: fences stripped, first "{" to last "}"."""
    text = FENCE.sub("", text.strip())
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text


def messages(turns: list[Turn]) -> list[dict[str, Any]]:
    """Converse messages: "model" is "assistant", same-role neighbours merged, user first."""
    out: list[dict[str, Any]] = []
    for turn in turns:
        role = "assistant" if turn.role == "model" else "user"
        block = {"text": turn.text or "(empty)"}
        if out and out[-1]["role"] == role:
            out[-1]["content"].append(block)
        else:
            out.append({"role": role, "content": [block]})
    if out and out[0]["role"] == "assistant":
        out.insert(0, {"role": "user", "content": [{"text": "(conversation start)"}]})
    return out


def _schema_error(error: ValidationError | ValueError) -> str:
    if isinstance(error, ValidationError):
        problems = [
            f"{'.'.join(str(p) for p in e['loc']) or 'answer'}: {e['msg']}"
            for e in error.errors()[:5]
        ]
        return "; ".join(problems)
    return str(error)[:300]


class BedrockProvider:
    def __init__(self, settings: Settings, *, client: Any = None) -> None:
        self.settings = settings
        self._client = client

    # ---- plumbing

    def _sdk(self) -> Any:
        if self._client is None:
            session = boto3.Session(
                profile_name=self.settings.aws_profile, region_name=self.settings.aws_region
            )
            self._client = session.client(
                "bedrock-runtime",
                # Adaptive: on throttling, botocore slows this client down and retries. New
                # accounts get low quotas (Titan embeddings: 60 requests a minute).
                config=Config(
                    read_timeout=READ_TIMEOUT_S, retries={"max_attempts": 6, "mode": "adaptive"}
                ),
            )
        return self._client

    async def _call(self, task: str, timeout_s: float, method: str, **kwargs: Any) -> Any:
        try:
            client = self._sdk()
            return await asyncio.wait_for(
                asyncio.to_thread(getattr(client, method), **kwargs), timeout=timeout_s
            )
        except TimeoutError as error:
            raise AIError(
                "timeout", f"{task}: no answer in {timeout_s} s", retryable=True
            ) from error
        except ClientError as error:
            raise _client_error(task, error) from error
        except (ReadTimeoutError, ConnectTimeoutError) as error:
            raise AIError("timeout", f"{task}: {type(error).__name__}", retryable=True) from error
        except NoCredentialsError as error:
            raise AIError("not_configured", f"{task}: no AWS credentials") from error
        except EndpointConnectionError as error:
            raise AIError("provider_error", f"{task}: {error}", retryable=True) from error
        except BotoCoreError as error:  # e.g. an unknown AWS_PROFILE
            raise AIError("not_configured", f"{task}: {type(error).__name__}") from error

    async def _converse(
        self,
        *,
        task: str,
        model: str,
        system: str,
        contents: list[Turn],
        max_output_tokens: int,
        temperature: float,
        timeout_s: float,
    ) -> tuple[str, int, int]:
        """The answer's text and its input and output tokens."""
        request: dict[str, Any] = {
            "modelId": model,
            "messages": messages(contents),
            "inferenceConfig": {"temperature": temperature, "maxTokens": max_output_tokens},
        }
        if system:
            request["system"] = [{"text": system}]
        response = await self._call(task, timeout_s, "converse", **request)
        stop = response.get("stopReason")
        if stop in BLOCKED_STOPS:
            raise AIError("blocked", f"{task}: answer blocked ({stop})")
        blocks = response.get("output", {}).get("message", {}).get("content", [])
        text = "".join(b["text"] for b in blocks if "text" in b)
        usage = response.get("usage", {})
        return text, int(usage.get("inputTokens", 0)), int(usage.get("outputTokens", 0))

    # ---- AIProvider

    async def generate_json(
        self,
        *,
        task: str,
        schema: type[M],
        system: str,
        contents: list[Turn],
        model: str,
        max_output_tokens: int,
        temperature: float,
        timeout_s: float,
    ) -> AIResult[M]:
        system = system + JSON_INSTRUCTION + json.dumps(schema.model_json_schema())
        started = time.monotonic()
        turns = list(contents)
        tokens_in = tokens_out = 0
        problem = ""
        for attempt in range(2):
            text, used_in, used_out = await self._converse(
                task=task,
                model=model,
                system=system,
                contents=turns,
                max_output_tokens=max_output_tokens,
                temperature=temperature,
                timeout_s=timeout_s,
            )
            tokens_in += used_in
            tokens_out += used_out
            try:
                value = schema.model_validate_json(json_text(text))
            except (ValidationError, ValueError) as error:
                problem = _schema_error(error)
                log.warning("ai_invalid_output", task=task, model=model, attempt=attempt + 1)
                turns = [
                    *turns,
                    Turn("model", text or "(empty)"),
                    Turn("user", RETRY_PROMPT.format(error=problem)),
                ]
                continue
            return AIResult(
                value=value,
                model=model,
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                latency_ms=_elapsed_ms(started),
            )
        raise AIError("invalid_output", f"{task}: {problem}")

    async def generate_text(
        self,
        *,
        task: str,
        system: str,
        contents: list[Turn],
        model: str,
        max_output_tokens: int,
        temperature: float,
        timeout_s: float,
    ) -> AIResult[str]:
        started = time.monotonic()
        text, tokens_in, tokens_out = await self._converse(
            task=task,
            model=model,
            system=system,
            contents=contents,
            max_output_tokens=max_output_tokens,
            temperature=temperature,
            timeout_s=timeout_s,
        )
        text = text.strip()
        if not text:
            raise AIError("invalid_output", f"{task}: empty answer")
        return AIResult(
            value=text,
            model=model,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            latency_ms=_elapsed_ms(started),
        )

    async def embed(self, texts: list[str], *, kind: EmbedKind) -> list[list[float]]:
        gate = asyncio.Semaphore(EMBED_CONCURRENCY)

        async def one(text: str) -> list[float]:
            async with gate:
                return await self._embed_one(text)

        return list(await asyncio.gather(*(one(t) for t in texts)))

    async def _embed_one(self, text: str) -> list[float]:
        dim = self.settings.ai_embed_dim
        body = json.dumps({"inputText": embed_text(text), "dimensions": dim, "normalize": True})
        response = await self._call(
            "embed",
            EMBED_TIMEOUT_S,
            "invoke_model",
            modelId=self.settings.ai_model_embed,
            body=body,
            contentType="application/json",
            accept="application/json",
        )
        values = json.loads(response["body"].read()).get("embedding") or []
        if len(values) != dim:
            raise AIError("invalid_output", f"embed: {len(values)} values, expected {dim}")
        return l2_normalize([float(v) for v in values])


def _client_error(task: str, error: ClientError) -> AIError:
    code = str(error.response.get("Error", {}).get("Code", ""))
    if code in TIMEOUT_CODES:
        return AIError("timeout", f"{task}: {code}", retryable=True)
    if code in NOT_CONFIGURED_CODES:
        return AIError("not_configured", f"{task}: {code}")
    return AIError("provider_error", f"{task}: {code}", retryable=code in RETRYABLE_CODES)


def _elapsed_ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)
