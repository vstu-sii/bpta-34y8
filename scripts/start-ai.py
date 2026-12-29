"""Initialize isolated local settings once, verify the existing GGUF, then start Compose."""

import hashlib
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env.ai-local"
DEFAULT = ROOT.parent / "AI_sandbox" / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
HASH = "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"


def init():
    if ENV.exists():
        return
    values = {
        k: secrets.token_hex(32)
        for k in (
            "SERVICE_TOKEN",
            "TRACE_PASSWORD",
            "POSTGRES_PASSWORD",
            "SALT",
            "NEXTAUTH_SECRET",
        )
    }
    values.update(
        TRACE_EMAIL="operator@example.org",
        TRACE_LOGIN="Bpta!9" + secrets.token_hex(24),
        LANGFUSE_PUBLIC_KEY="pk-lf-" + secrets.token_hex(24),
        LANGFUSE_SECRET_KEY="sk-lf-" + secrets.token_hex(32),
    )
    with ENV.open("x", encoding="utf8") as f:
        ENV.chmod(0o600)
        for k, v in values.items():
            print(k + "=" + v, file=f)


def main():
    if sys.argv[1:] not in ([], ["stop"]):
        raise SystemExit("Usage: python scripts/start-ai.py [stop]")
    cmd = [
        "docker",
        "compose",
        "-p",
        "bpta-ai-local",
        "--env-file",
        ENV,
        "-f",
        "compose.yml",
    ]
    if sys.argv[1:]:
        subprocess.run([*cmd, "stop"], cwd=ROOT, check=True)
        return
    init()
    config = dict(
        line.split("=", 1)
        for line in ENV.read_text(encoding="utf8").splitlines()
        if "=" in line and not line.startswith("#")
    )
    path = ROOT / os.getenv("GGUF_PATH", config.get("GGUF_PATH", str(DEFAULT)))
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != HASH:
            raise SystemExit("Unexpected GGUF digest")
    subprocess.run(
        [*cmd, "up", "--build", "-d", "--wait", "--wait-timeout", "240"],
        cwd=ROOT,
        check=True,
    )
    for k, default in [("WEB_PORT", "8080"), ("TRACE_PORT", "3030")]:
        print("http://localhost:" + os.getenv(k, config.get(k, default)))


if __name__ == "__main__":
    main()
