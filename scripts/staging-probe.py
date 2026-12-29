"""Exercise an EMPTY staging instance only. Leaves the test deck for inspection."""

import time
import uuid
from pathlib import Path

import requests

base = "http://localhost:18080"
client = requests.Session()
client.trust_env = False
client.headers["Origin"] = base


def state():
    res = client.get(base + "/api/state", timeout=8)
    res.raise_for_status()
    return res.json()


if state().get("document"):
    raise SystemExit("Use an isolated, empty staging project")
files = {
    k: (k + ".txt", Path(f"backend/tests/{k}.txt").read_bytes())
    for k in ("notes", "questions")
}
response = client.post(base + "/api/materials", files=files, timeout=10)
response.raise_for_status()
doc = state()["document"]


def action(name, expected=200, **fields):
    response = client.post(
        base + "/api/action",
        json=dict(action=name, document=doc, **fields),
        headers={"Idempotency-Key": str(uuid.uuid4())},
        timeout=190,
    )
    if response.status_code != expected:
        raise RuntimeError(name, response.status_code)
    print(name, expected, flush=True)


action("cloud", 403)
action("generate")
for _ in range(120):
    s = state()
    if s["job"]["status"] not in ("queued", "running"):
        break
    time.sleep(2)
print("generation", s["job"]["status"], len(s["pending"]), flush=True)
if not s["pending"]:
    raise SystemExit("No draft")
card = s["pending"][0]["id"]
action("accept", card=card)
action("start")
action(
    "answer",
    card=card,
    answer=Path("backend/tests/notes.txt").read_text("utf8").strip(),
)
a = state()["session"]["attempt"]
if not a["evaluation"]:
    raise SystemExit("No model evaluation")
action(
    "next",
    card=card,
    attempt=a["id"],
    **({"grade": "correct"} if a["mandatory"] else {}),
)
print("north_star", state()["progress"]["north_star"])
