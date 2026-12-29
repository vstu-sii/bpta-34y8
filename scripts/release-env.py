"""Write fresh local credentials once. Never print them."""

import os
import secrets
import sys
from pathlib import Path

values = {
    name: secrets.token_hex(32)
    for name in (
        "SERVICE_TOKEN",
        "TRACE_PASSWORD",
        "POSTGRES_PASSWORD",
        "NEXTAUTH_SECRET",
        "SALT",
        "GRAFANA_PASSWORD",
    )
}
values.update(
    TRACE_EMAIL="operator@example.org",
    TRACE_LOGIN="Bpta!9" + secrets.token_hex(24),
    LANGFUSE_PUBLIC_KEY="pk-lf-" + secrets.token_hex(24),
    LANGFUSE_SECRET_KEY="sk-lf-" + secrets.token_hex(32),
)
model = Path(sys.argv[2]).resolve(strict=True)
if not model.is_file() or model.suffix != ".gguf":
    raise ValueError("Expected a GGUF file")
values["GGUF_PATH"] = model.as_posix()
with os.fdopen(
    os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
    "w",
    encoding="utf8",
) as f:
    for key, value in values.items():
        print(f"{key}={value}", file=f)
