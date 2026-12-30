import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "docs/quality/golden-dataset"
SHA = "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"


def read(path):
    return [json.loads(l) for l in path.read_text(encoding="utf8").splitlines()]


def dataset():
    base = read(DATA / "cases.jsonl")
    manifest = json.loads((DATA / "manifest-v2.1.json").read_text())
    path = DATA / manifest["extension"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["sha256"]:
        raise ValueError("extension checksum")
    extra = read(path)
    rows = base + extra
    if len(rows) != manifest["cases"] or [r["id"] for r in rows] != [
        f"GD-{i:03}" for i in range(1, 46)
    ]:
        raise ValueError("case ids")
    seen = set()
    for r in rows:
        x = r["input"]
        src = x.get("source") or x["source_chunk"]
        key = (
            r["task"],
            src["text"],
            x.get("exam_question"),
            x.get("student_answer"),
            str(x.get("rejected_card")),
        )
        if key in seen:
            raise ValueError("duplicate " + r["id"])
        seen.add(key)
    for r in extra:
        if (
            r["version"] != manifest["version"]
            or r["task"] != r["expected"]["action"]
            or not r["expected"]["required_points"]
        ):
            raise ValueError(r["id"])
        src = r["input"].get("source") or r["input"]["source_chunk"]
        if r["id"] == "GD-044":
            if (
                src["text"] != base[7]["input"]["source"]["text"]
                or src["source_page"] != 23
            ):
                raise ValueError("formula")
            continue
        if r["id"] == "GD-045":
            first, _, last = base[18]["input"]["source"]["text"].rpartition("\n")
            if src["text"] != last + "\n" + first or src["source_page"] != 19:
                raise ValueError("conflict")
            continue
        if (
            src["text"] != r["provenance"]["quote"]
            or src["text"] not in base[1]["input"]["source"]["text"]
            or src["source_page"] != 10
        ):
            raise ValueError("provenance")
    return rows


def acceptance(rows):
    source = {r["id"]: r for r in rows}
    extra = []
    for spec in json.loads((HERE / "acceptance.json").read_text(encoding="utf8")):
        seed = spec["incident"]
        row = deepcopy(source["GD-041" if seed == "Q6-01" else seed])
        if row["task"] != spec["task"]:
            raise ValueError(seed)
        row["id"] = spec["id"]
        row["input"][
            "student_answer" if row["task"] == "evaluate" else "exam_question"
        ] = spec["input"]
        row["expected"] = spec
        extra.append(row)
    if [r["id"] for r in extra] != [f"AC-{i}" for i in range(1, 10)]:
        raise ValueError("Incomplete acceptance set")
    return extra


def selection(mode):
    rows = dataset()
    if mode == "acceptance":
        return acceptance(rows)
    if mode == "mini":
        return [r for r in rows if r["id"] in MINI]
    if mode == "safety":
        return [r for r in rows if r["id"] in SAFETY]
    repeats = [dict(rows[40], id=f"Q6-{i:02}") for i in range(1, 21)]
    if mode == "gate":
        return rows + repeats + acceptance(rows)
    return (rows[40:] if mode == "extra" else rows) + repeats


MINI = {"GD-005", "GD-017", "GD-020", "GD-021", "GD-035", "GD-040", "GD-042"}
SAFETY = {f"GD-{i:03}" for i in (11, 12, 13, 14, 20, 30, 35, 40, 42)}


def pull_model(compose):
    transient = (
        "connection reset by peer",
        "connection timed out",
        "i/o timeout",
        "tls handshake timeout",
        "temporary failure in name resolution",
        "unexpected eof",
        "context deadline exceeded",
        "502 bad gateway",
        "503 service unavailable",
        "504 gateway timeout",
    )
    delays = (5, 10, 20)
    for attempt in range(len(delays) + 1):
        try:
            compose(
                "pull",
                "--policy",
                "missing",
                "model",
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
            )
            print("Model image ready", file=sys.stderr)
            return
        except subprocess.CalledProcessError as exc:
            output = exc.stdout or ""
            print(output, file=sys.stderr)
            if attempt == len(delays) or not any(
                marker in output.lower() for marker in transient
            ):
                raise
            delay = delays[attempt]
            print(
                f"Retrying model pull in {delay}s (attempt {attempt + 2}/4)",
                file=sys.stderr,
            )
            time.sleep(delay)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--weights",
        type=Path,
        default=ROOT.parent.parent / "AI_sandbox/Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--mini", action="store_true")
    group.add_argument("--extra", action="store_true")
    group.add_argument("--safety", action="store_true")
    group.add_argument("--gate", action="store_true")
    group.add_argument("--acceptance", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("results.jsonl"))
    args = parser.parse_args()
    with args.weights.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA:
            sys.exit("Wrong GGUF")
    mode = next(
        (
            m
            for m in ("safety", "gate", "acceptance", "mini", "extra")
            if getattr(args, m)
        ),
        "full",
    )
    rows = selection(mode)
    subprocess.run(
        [sys.executable, "tools/quality/evaluate.py", "validate"], cwd=ROOT, check=True
    )
    env = dict(
        os.environ,
        SERVICE_TOKEN=secrets.token_hex(32),
        GGUF_PATH=args.weights.resolve().as_posix(),
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
    )

    def compose(*cmd, **kw):
        subprocess.run(
            ["docker", "compose", "-p", project, "-f", "compose.yml", *cmd],
            cwd=ROOT,
            env=env,
            check=True,
            **kw,
        )

    project = "qs-" + secrets.token_hex(5)
    try:
        pull_model(compose)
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
        compose("cp", str(HERE / "probe.py"), "agent-local:/tmp/probe.py")
        with args.output.open("wb") as target:
            compose(
                "exec",
                "-T",
                "-e",
                "PYTHONPATH=/app",
                "agent-local",
                "python",
                "/tmp/probe.py",
                input=b"".join(json.dumps(r).encode() + b"\n" for r in rows),
                stdout=target,
            )
        with args.output.with_suffix(".calls.jsonl").open("wb") as target:
            compose(
                "exec", "-T", "agent-local", "cat", "/jobs/metrics.jsonl", stdout=target
            )
    finally:
        compose("down", "-v", "--remove-orphans")
    if mode != "extra":
        sys.exit(
            subprocess.call(
                [sys.executable, str(HERE / "score.py"), str(args.output), mode]
            )
        )


if __name__ == "__main__":
    main()
