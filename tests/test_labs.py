"""Every lab, end to end: each must pass all of its checks.

Default backend is moto's S3 server (a stand-in, not MinIO). Set LABS_LIVE=1
to run the same tests against the MinIO at MINIO_ENDPOINT; CI does both.
"""
import importlib
import pytest

from run_all import LABS

MODULES = [importlib.import_module(f"labs.{name}") for name in LABS]


@pytest.mark.parametrize("lab", MODULES, ids=[m.META["id"] + "-" + m.__name__.split(".")[-1] for m in MODULES])
def test_lab(lab, s3, bucket):
    if getattr(lab, "available", lambda: True)() is False:
        pytest.skip("optional: pip install -r requirements-extras.txt")
    result = lab.run(s3, bucket=bucket)
    assert result["passed"] == result["total"] > 0


def test_every_lab_has_complete_meta():
    need = {"id", "slug", "title", "file", "video", "deck", "aistor", "concept", "steps",
            "scope", "say", "break_it", "customer"}
    ids = [m.META["id"] for m in MODULES]
    assert len(ids) == len(set(ids)), "duplicate lab ids"
    for m in MODULES:
        assert need <= set(m.META), (m.__name__, need - set(m.META))
        assert len(m.META["steps"]) >= 4 and len(m.META["break_it"]) >= 1


def test_runner_guard_lists_every_lab_file():
    import glob, os
    files = {os.path.basename(f)[:-3] for f in glob.glob("labs/lab*.py") + glob.glob("labs/capstone*.py")}
    assert files == set(LABS), files ^ set(LABS)
