import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import yaml
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from ml import tracing

CONTRACT = yaml.safe_load(Path("api/openapi.yaml").read_text(encoding="utf8"))
MODEL = "Qwen3-4B-Instruct-2507"
URL = "http://model:8080"
SLOT = asyncio.Semaphore(1)


class Unavailable(Exception):
    pass


class Invalid(Exception):
    pass


def validate(kind, data):
    Draft202012Validator(
        {"components": CONTRACT["components"], "$ref": "#/components/schemas/" + kind},
        format_checker=FormatChecker(),
    ).validate(data)
    return data


def obj(**props):
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def body(prompt, data, schema):
    return {
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "result", "strict": True, "schema": schema},
        },
    }


async def ready():
    async with httpx.AsyncClient(base_url=URL, trust_env=False, timeout=3) as client:
        return (await client.get("/health")).is_success and MODEL in (
            await client.get("/v1/models")
        ).text


class Run:
    def __init__(self, request_id=None, **meta):
        self.id = request_id or str(uuid4())
        self.meta = meta
        self.start = time.monotonic()
        self.tokens = [0, 0]
        self.events = []

    def usage(self):
        return {
            "prompt_tokens": self.tokens[0],
            "completion_tokens": self.tokens[1],
            "total_tokens": sum(self.tokens),
            "latency_ms": round((time.monotonic() - self.start) * 1000),
        }

    async def call(self, op, b, check=lambda v: v, tries=2):
        async with (
            SLOT,
            httpx.AsyncClient(base_url=URL, trust_env=False, timeout=100) as client,
        ):

            async def post(path, data):
                response = await client.post(path, json=data)
                response.raise_for_status()
                return response.json()

            try:
                prompt = (await post("/apply-template", {"messages": b["messages"]}))[
                    "prompt"
                ]
                size = len(
                    (
                        await post(
                            "/tokenize", {"content": prompt, "parse_special": True}
                        )
                    )["tokens"]
                )
            except (httpx.HTTPError, ValueError, KeyError) as e:
                raise Unavailable from e
            budget = min(1400, 8192 - size - 64)
            if budget < 256:
                raise Invalid("context")
            modal = b["response_format"]["json_schema"]["name"] == "modality"
            if modal:
                budget = 48
            for attempt in range(tries):
                event = dict(
                    self.meta,
                    request_id=self.id,
                    trace_id=uuid4().hex,
                    operation=op,
                    model=MODEL,
                    prompt_version="modality-v2"
                    if modal
                    else op + "-glossary-v2"
                    if self.meta.get("glossary")
                    else "cards-lab4-v2"
                    if b["response_format"]["json_schema"]["name"] == "cards_v2"
                    else op
                    + (
                        "-v4"
                        if b["response_format"]["json_schema"]["name"] == "indexed_card"
                        else "-v3"
                    ),
                    retry=attempt,
                    start=datetime.now(UTC).isoformat(),
                    prompt_tokens=None,
                    completion_tokens=None,
                    error="",
                )
                start = time.monotonic()
                output = None
                try:
                    res = await post(
                        "/v1/chat/completions",
                        dict(b, model=MODEL, temperature=0, seed=42, max_tokens=budget),
                    )
                    output = res["choices"][0]["message"]["content"]
                    for n, key in enumerate(("prompt_tokens", "completion_tokens")):
                        event[key] = res["usage"][key]
                        self.tokens[n] += event[key]
                    if res["choices"][0]["finish_reason"] != "stop":
                        raise Invalid("truncated")
                    # The stop token is excluded by llama.cpp for the flat enum object.
                    if modal and not output.rstrip().endswith("}"):
                        output += "}"
                    value = json.loads(output)
                    if "\\u0000" in json.dumps(value):
                        raise Invalid()
                    Draft202012Validator(
                        b["response_format"]["json_schema"]["schema"]
                    ).validate(value)
                    return check(value)
                except asyncio.CancelledError:
                    event["error"] = "Cancelled"
                    raise
                except (
                    httpx.HTTPError,
                    ValueError,
                    ValidationError,
                    Invalid,
                    KeyError,
                    IndexError,
                    TypeError,
                ) as e:
                    event["error"] = type(e).__name__
                    if isinstance(e, httpx.ReadTimeout) or (
                        isinstance(e, httpx.HTTPStatusError)
                        and e.response.status_code < 500
                        and e.response.status_code != 429
                    ):
                        raise Unavailable from e
                    if attempt + 1 == tries:
                        raise (
                            Unavailable()
                            if isinstance(e, httpx.HTTPError)
                            else Invalid()
                        ) from e
                finally:
                    event.update(
                        latency_ms=round((time.monotonic() - start) * 1000),
                        end=datetime.now(UTC).isoformat(),
                    )
                    self.events.append(event)
                    tracing.record(event, b["messages"], output)
                await asyncio.sleep(0.5)
