import subprocess
import unittest
from unittest.mock import Mock, call, patch

from run import pull_model


def failure(message):
    return subprocess.CalledProcessError(
        1, ["docker", "compose", "pull"], output=message
    )


@patch("run.sys.stderr")
@patch("run.time.sleep")
class PullTests(unittest.TestCase):
    def test_cached_or_successful(self, sleep, stderr):
        compose = Mock()
        pull_model(compose)
        compose.assert_called_once()
        self.assertEqual(
            compose.call_args.args, ("pull", "--policy", "missing", "model")
        )
        sleep.assert_not_called()

    def test_recovers_after_registry_reset(self, sleep, stderr):
        compose = Mock(
            side_effect=[
                failure("failed to copy: read tcp: read: connection reset by peer"),
                None,
            ]
        )
        pull_model(compose)
        sleep.assert_called_once_with(5)
        self.assertEqual(compose.call_count, 2)

    def test_exhausted(self, sleep, stderr):
        compose = Mock(side_effect=failure("TLS handshake timeout"))
        with self.assertRaises(subprocess.CalledProcessError):
            pull_model(compose)
        self.assertEqual(compose.call_count, 4)
        self.assertEqual(sleep.call_args_list, [call(5), call(10), call(20)])

    def test_permanent_failure(self, sleep, stderr):
        compose = Mock(side_effect=failure("unauthorized: access denied"))
        with self.assertRaises(subprocess.CalledProcessError):
            pull_model(compose)
        compose.assert_called_once()
        sleep.assert_not_called()
