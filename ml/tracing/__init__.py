"""Local-only telemetry. No request headers or credentials in observations."""

import json
import logging
import os
from functools import lru_cache
from pathlib import Path

from langfuse import Langfuse

from backend.observability import event as emit

STORE = Path(os.getenv("JOB_STORE", "/jobs"))


@lru_cache
def sdk():
    if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        return Langfuse(host="http://langfuse:3000", timeout=5)


def record(event, messages, output):
    emit(
        "llm",
        service="agent",
        **{
            k: event.get(k)
            for k in (
                "trace_id",
                "job_id",
                "attempt_id",
                "operation",
                "latency_ms",
                "prompt_tokens",
                "completion_tokens",
                "error",
            )
        },
    )
    try:
        with (STORE / "metrics.jsonl").open("a", encoding="utf8") as f:
            print(json.dumps(event, ensure_ascii=False), file=f)
        client = sdk()
        if client:
            from datetime import datetime

            trace = client.trace(
                id=event["trace_id"],
                name=event["operation"],
                input=messages,
                output=output,
                metadata=event,
            )
            trace.generation(
                name=event["operation"],
                model=event["model"],
                input=messages,
                output=output,
                start_time=datetime.fromisoformat(event["start"]),
                end_time=datetime.fromisoformat(event["end"]),
                level="ERROR" if event["error"] else "DEFAULT",
                usage={
                    "input": event["prompt_tokens"],
                    "output": event["completion_tokens"],
                }
                if event["prompt_tokens"] is not None
                else None,
            )
    except Exception:  # noqa: BLE001 - optional SDK must not retry inference
        logging.getLogger(__name__).warning("Local telemetry export failed")


def flush():
    if sdk.cache_info().currsize and sdk():
        sdk().flush()
