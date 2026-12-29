"""Install an immutable Compose bundle or restore the last healthy release."""

import argparse
import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", choices=["staging", "production"])
    parser.add_argument("revision", help="Git SHA or rollback")
    args = parser.parse_args()
    stage = args.environment == "staging"
    root = Path(os.environ.get("BPTA_HOME", "/srv/bpta")).resolve() / args.environment
    env = root / "runtime.env"
    if not env.is_file():
        raise SystemExit(f"Missing {env}")
    state = root / "state.json"
    history = json.loads(state.read_text()) if state.exists() else {}
    old = history.get("current")
    rev = history.get("previous") if args.revision == "rollback" else args.revision
    if not rev or not re.fullmatch("[0-9a-f]{40}", rev):
        raise SystemExit("Expected a commit SHA or a previous release")
    bundle = root / rev
    if not bundle.exists():
        if args.revision == "rollback":
            raise SystemExit("Missing rollback bundle")
        temp = root / (rev + ".pending")
        temp.mkdir()
        for file in ("compose.yml", "compose.production.yml", "compose.staging.yml"):
            shutil.copyfile(file, temp / file)
        shutil.copytree("frontend/app", temp / "frontend/app")
        shutil.copyfile("frontend/Caddyfile", temp / "frontend/Caddyfile")
        shutil.copytree("monitoring", temp / "monitoring")
        temp.rename(bundle)

    def start(sha):
        cmd = [
            "docker",
            "compose",
            "-p",
            os.getenv("BPTA_PROJECT_PREFIX", "bpta") + "-" + args.environment,
            "--env-file",
            str(env),
            "-f",
            "compose.yml",
            "-f",
            "compose.production.yml",
        ]
        if stage:
            cmd += ["-f", "compose.staging.yml"]

        def compose(*parts):
            subprocess.run(
                [*cmd, *parts],
                cwd=root / sha,
                env=dict(os.environ, RELEASE=sha),
                check=True,
            )

        compose("config", "-q")
        compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "300")
        port = 18080 if stage else 8080
        with urllib.request.urlopen(
            f"http://localhost:{port}/api/state", timeout=10
        ) as response:
            if "mode" not in json.load(response):
                raise RuntimeError("Unexpected state")
        compose(
            "exec",
            "-T",
            "app",
            "python",
            "-c",
            "import httpx,time; ok=any(httpx.get('http://loki:3100/ready',timeout=5).is_success or time.sleep(2) for _ in range(25)); raise SystemExit(int(not ok))",
        )

    try:
        # Loki can still be joining its ring after other health checks pass.
        start(rev)
    except (subprocess.CalledProcessError, OSError, ValueError, RuntimeError):
        if old and old != rev:
            start(old)
        raise
    if rev != old:
        tmp = state.with_suffix(".tmp")
        tmp.write_text(json.dumps({"current": rev, "previous": old}))
        tmp.replace(state)
    print("Healthy", args.environment, rev)


if __name__ == "__main__":
    main()
