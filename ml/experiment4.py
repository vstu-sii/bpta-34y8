"""Independent, isolated CPU rerun using the unchanged Quality HTTP driver."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/evals"))
import run
import score


def measure(weights, folder, focus, latency):
    with weights.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != run.SHA:
            raise ValueError("Unexpected weights")
    subprocess.run(
        [sys.executable, "tools/quality/evaluate.py", "validate"], cwd=ROOT, check=True
    )
    full = run.selection("full")
    rows = (
        [
            r
            for r in full
            if r["id"] in {"GD-022", "GD-024", "GD-025", "GD-033", "GD-041", "GD-043"}
            or r["id"].startswith("Q6-")
        ]
        if focus
        else full
    )
    folder.mkdir(exist_ok=False, parents=True)
    if latency:
        rows = [r for r in full if r["id"] == "GD-041" or r["id"].startswith("Q6-")]
    env = dict(
        os.environ,
        SERVICE_TOKEN=secrets.token_hex(32),
        GGUF_PATH=weights.resolve().as_posix(),
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
    )
    project = "ai4-" + secrets.token_hex(6)

    def compose(*args, **kwargs):
        subprocess.run(
            ["docker", "compose", "-p", project, "-f", "compose.yml", *args],
            cwd=ROOT,
            env=env,
            check=True,
            **kwargs,
        )

    def probe(name, cmd, inputs):
        with (folder / name).open("wb") as stream:
            compose(
                "exec",
                "-T",
                "-e",
                "PYTHONPATH=/app",
                "agent-local",
                "python",
                *cmd,
                input=inputs,
                stdout=stream,
            )

    try:
        compose(
            "up",
            "--build",
            "--wait",
            "--wait-timeout",
            "180",
            "--no-deps",
            "model",
            "agent-local",
        )
        compose("cp", str(run.HERE / "probe.py"), "agent-local:/tmp/probe.py")
        probe(
            "predictions.jsonl",
            ["/tmp/probe.py"],
            b"".join(json.dumps(r).encode() + b"\n" for r in rows),
        )
        probe(
            "cache.jsonl", ["-m", "ml.controls"], json.dumps(full[11]["input"]).encode()
        )
        with (folder / "calls.jsonl").open("wb") as stream:
            compose(
                "exec", "-T", "agent-local", "cat", "/jobs/metrics.jsonl", stdout=stream
            )
    finally:
        compose("down", "-v")
    a = {r["id"]: r for r in run.read(run.HERE / "baseline.jsonl")}
    b = run.read(folder / "predictions.jsonl")
    ab = {
        "A": score.summarize(rows, [a[r["id"]] for r in rows]),
        "B": score.summarize(rows, b),
    }
    if not focus and not latency:
        ab["review"] = score.rubric(rows[:40], b[:40])
    (folder / "comparison.json").write_text(
        json.dumps(ab, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(
        "automatic failures",
        ab["A"]["automatic_failures"],
        ab["B"]["automatic_failures"],
    )
    controls = run.read(folder / "cache.jsonl")
    if (
        len({c["answer"] for c in controls}) != 1
        or controls[1]["tokens"] != 0
        or controls[0]["tokens"] <= 0
    ):
        raise RuntimeError("Cache or question pair differs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--focus", action="store_true")
    parser.add_argument("--latency", action="store_true")
    args = parser.parse_args()
    measure(args.weights, args.output, args.focus, args.latency)
