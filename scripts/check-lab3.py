"""Build a disposable, uniquely named browser/API test project."""

import argparse
import os
import socket
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--serve", action="store_true", help="Run until Enter is pressed"
    )
    args = parser.parse_args()
    run_id = uuid.uuid4().hex
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    env.update(
        BPTA_TEST_PORT=port, BPTA_TEST_RUN=run_id, BPTA_TEST_PASSWORD=uuid.uuid4().hex
    )
    project = "bpta-test-" + run_id
    cmd = [
        "docker",
        "compose",
        "-p",
        project,
        "--env-file",
        ".env.example",
        "-f",
        "backend/tests/compose.test.yml",
    ]

    def run(*args):
        subprocess.run(args, cwd=ROOT, env=env, check=True)

    def compose(*args):
        run(*cmd, *args)

    print("Test project", project, "port", port, flush=True)
    try:
        compose("up", "--build", "-d", "--wait", "--wait-timeout", "120")
        if args.serve:
            input(f"HTTP fixture at http://localhost:{port} — press Enter to stop. ")
            return
        compose("exec", "-T", "db", "createdb", "-U", "fixture", "bpta_test")
        compose("cp", "tests/critical", "app:/tmp/critical")
        compose(
            "exec",
            "-T",
            "-e",
            "TEST_DATABASE_URL=dbname=bpta_test",
            "app",
            "python",
            "-m",
            "pytest",
            "backend/tests",
            "/tmp/critical",
            "-q",
            "-p",
            "no:cacheprovider",
        )
        run("node", "backend/tests/browser.cjs", "cycle")
        run("node", "backend/tests/browser.cjs", "dispute")
        compose("stop")
        compose("up", "-d", "--wait", "--wait-timeout", "120")
        run("node", "backend/tests/browser.cjs", "resume")
    finally:
        compose("down", "--volumes")


if __name__ == "__main__":
    main()
