"""The cleanup tool: picks only old lab buckets and empties versioned buckets.
It never calls main() here, so a live run can't remove anyone's real buckets."""
import time
from tools.cleanup_buckets import PATTERN, empty_and_delete, plan


def test_pattern_matches_lab_buckets_only():
    for name in ("agent-labs-1798310735", "agent-labs-1798310735-audit", "agent-labs-test-1798310735"):
        assert PATTERN.match(name), name
    for name in ("agent-labs", "agent-labs-prod", "my-agent-labs-1798310735", "agent-labs-1798310735-backup"):
        assert not PATTERN.match(name), name


def test_plan_keeps_the_newest_runs():
    runs = {100: ["agent-labs-100", "agent-labs-100-audit"], 300: ["agent-labs-300"], 200: ["agent-labs-200"]}
    assert plan(runs, 2) == ["agent-labs-100", "agent-labs-100-audit"]
    assert plan(runs, 0) == ["agent-labs-300", "agent-labs-200", "agent-labs-100", "agent-labs-100-audit"]
    assert plan(runs, 5) == []


def test_empties_every_version_and_marker_then_deletes(s3):
    name = f"cleanup-probe-{int(time.time() * 1000)}"       # never matches PATTERN
    s3.create_bucket(Bucket=name)
    s3.put_bucket_versioning(Bucket=name, VersioningConfiguration={"Status": "Enabled"})
    for i in range(3):
        s3.put_object(Bucket=name, Key="note.md", Body=f"v{i}".encode())
    s3.delete_object(Bucket=name, Key="note.md")            # leaves a delete marker
    ok, note = empty_and_delete(s3, name)
    assert ok, note
    assert name not in [b["Name"] for b in s3.list_buckets()["Buckets"]]
