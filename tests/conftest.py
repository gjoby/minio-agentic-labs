"""Test fixtures.

Default: one moto S3 server for the session (an S3 API stand-in on a free
loopback port, not MinIO). Set LABS_LIVE=1 to run the same tests against
the MinIO at MINIO_ENDPOINT instead -- that is the real-server proof.
"""
import os, sys, time
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402


@pytest.fixture(scope="session")
def s3():
    server = None
    if os.environ.get("LABS_LIVE") != "1":
        server = common.start_moto_server()
    else:
        common.wait_for_endpoint()
    yield common.client_from_env()
    if server is not None:
        server.stop()


@pytest.fixture(scope="session")
def bucket(s3):
    name = f"agent-labs-test-{int(time.time())}"
    common.ensure_bucket(s3, name)
    return name
