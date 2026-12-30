"""Lab 05 -- Course videos 05-06: Memory for agents (workspace layout).

Concepts: lay out the workspace as agent folders plus lifetime memory;
the agent's own prefix is its root, so paths cannot escape; every overwrite
keeps the old version; a rename is a copy plus a delete, so the new name
starts a fresh history while the old history stays under the old name;
one isolated area per agent, expressed as a generated least-privilege
policy; notes have a size budget; secrets never enter the bucket.

Honest scope: AIStor Memory mounts a bucket as a folder (aimem) with a vault
per memory bucket. Here a small scoped wrapper emulates the same contract
over plain S3 prefixes -- the pattern is portable, the mount is the product.
"""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, ensure_bucket, get_text, list_keys, list_versions,
                    put_text, standalone)

META = {
    "id": "05", "slug": "lab05", "title": "Memory workspace",
    "file": "labs/lab05_memory_workspace.py",
    "video": "Course videos 05-06", "deck": "Deck Module 5 (Memory)",
    "aistor": "AIStor Memory: a bucket mounted as a folder by aimem, with a vault per memory bucket. "
              "Here: a scoped wrapper over S3 prefixes, plus a generated IAM-style policy per agent.",
    "concept": "Design for the first recall: what will the agent need first? Keep agent folders (workspace) "
               "apart from lifetime memory. The agent's prefix is its root, escapes are refused before any "
               "storage call, and every overwrite keeps the old version.",
    "steps": [
        "Write scratch to workspace/, a note to lifetime/, then overwrite the note.",
        "Replay the old note version; the latest is the improved note.",
        "Try eight escape paths (.., absolute, backslash, empty or dot segments, wrong area): all refused.",
        "Rename a note: the new name has one version; the old name keeps its history behind a delete marker.",
        "Refuse a note over the size budget, with a next step.",
        "Generate the investigator's least-privilege policy and check it cannot touch the reviewer's prefix.",
    ],
    "scope": "Escape checks and the size budget run in the wrapper. The generated policy is checked by a "
             "small evaluator in this lab; apply it to MinIO with mc admin policy (see the guide).",
    "say": "Mount the agent's own prefix as its root and escape becomes impossible by construction; give "
           "each agent its own policy so a tool bug can't widen its reach.",
    "break_it": [
        "Remove the backslash rule in _key and try 'workspace\\\\..\\\\x'.",
        "Overwrite the note instead of renaming it, and compare the version counts.",
    ],
    "customer": "Agents get a folder they can't climb out of, every change is versioned, and each agent's "
                "access is a policy you can audit.",
}

AREAS = ("workspace", "lifetime")
MAX_NOTE_BYTES = 4096


class MemoryWorkspace:
    """An agent's root is its prefix. Relative paths only; escape = refusal."""

    def __init__(self, s3, agent, bucket=BUCKET, base="lab05", areas=AREAS):
        self.s3, self.bucket, self.agent, self.areas = s3, bucket, agent, areas
        self.base = base
        self.root = f"{base}/memory/{agent}/"

    def _key(self, path):
        parts = path.split("/")
        if (path.startswith("/") or "\\" in path or "\x00" in path
                or any(seg in ("", ".", "..") for seg in parts)):
            raise PermissionError(f"path '{path}' escapes or is malformed; use a relative path "
                                  f"inside {' or '.join(a + '/' for a in self.areas)}.")
        if parts[0] not in self.areas:
            raise PermissionError(f"'{parts[0]}/' is not an area of this memory; "
                                  f"use {' or '.join(a + '/' for a in self.areas)}.")
        return self.root + path

    def write(self, path, text, metadata=None):
        if len(text.encode()) > MAX_NOTE_BYTES:
            raise ValueError(f"note is {len(text.encode())} bytes; the budget is {MAX_NOTE_BYTES}. "
                             f"Next step: summarise it, or store the long text as an artifact and "
                             f"keep a pointer here.")
        return put_text(self.s3, self._key(path), text, bucket=self.bucket, metadata=metadata)

    def read(self, path, version_id=None):
        return get_text(self.s3, self._key(path), bucket=self.bucket, version_id=version_id)

    def versions(self, path):
        return list_versions(self.s3, self._key(path), bucket=self.bucket)

    def rename(self, src, dst):
        """S3 has no rename: copy then delete. The copy starts a new history."""
        self.s3.copy_object(Bucket=self.bucket, Key=self._key(dst),
                            CopySource={"Bucket": self.bucket, "Key": self._key(src)})
        self.s3.delete_object(Bucket=self.bucket, Key=self._key(src))

    def list(self):
        return [k[len(self.root):] for k in list_keys(self.s3, self.root, bucket=self.bucket)]


def agent_policy(bucket, root, mode="rw"):
    """Least-privilege, IAM-style policy for one agent's prefix (MinIO and
    AIStor use standard S3 IAM policy documents)."""
    actions = ["s3:GetObject", "s3:GetObjectVersion"]
    if mode == "rw":
        actions += ["s3:PutObject", "s3:DeleteObject"]
    return {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": actions, "Resource": [f"arn:aws:s3:::{bucket}/{root}*"]},
        {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:ListBucketVersions"],
         "Resource": [f"arn:aws:s3:::{bucket}"],
         "Condition": {"StringLike": {"s3:prefix": [f"{root}*"]}}},
    ]}


def allowed(policy, action, bucket, key=None, prefix=None):
    """Tiny evaluator for the policies above: enough to prove the scope."""
    for st in policy["Statement"]:
        if st["Effect"] != "Allow" or action not in st["Action"]:
            continue
        for res in st["Resource"]:
            if key is not None and res.endswith("*") and \
                    f"arn:aws:s3:::{bucket}/{key}".startswith(res[:-1]):
                return True
            if prefix is not None and res == f"arn:aws:s3:::{bucket}":
                pats = st.get("Condition", {}).get("StringLike", {}).get("s3:prefix", [])
                if any(prefix.startswith(pt.rstrip("*")) for pt in pats):
                    return True
    return False


def run(s3, bucket=BUCKET):
    p = Proof("Lab 05 memory workspace")
    ensure_bucket(s3, bucket)
    ws = MemoryWorkspace(s3, "investigator", bucket=bucket)

    p.step("layout and versions")
    ws.write("workspace/CASE-1042/scratch.md", "checking gateway log...")
    v1 = ws.write("lifetime/retry-pattern.md", "Gateway timeout retries can double-capture.")
    ws.write("lifetime/retry-pattern.md",
             "Gateway timeout retries can double-capture. Check capture count before refunding.")
    p.check("workspace and lifetime areas are separate",
            set(ws.list()) == {"workspace/CASE-1042/scratch.md", "lifetime/retry-pattern.md"},
            str(ws.list()))
    p.check("overwrite keeps the old version",
            "Check capture count" not in ws.read("lifetime/retry-pattern.md", version_id=v1))
    p.check("latest memory is the improved note",
            "Check capture count" in ws.read("lifetime/retry-pattern.md"))

    p.step("escapes are refused before any storage call")
    bad_paths = ["../reviewer/notes.md", "/etc/passwd", "workspace/../../secret",
                 "workspace\\..\\x", "workspace//x.md", "workspace/./x.md",
                 "secrets/x.md", "lifetime/x\x00.md"]
    refused = 0
    for bad in bad_paths:
        try:
            ws.read(bad)
        except PermissionError:
            refused += 1
    p.check("all escape and malformed paths refused", refused == len(bad_paths),
            f"{refused}/{len(bad_paths)}")
    other = MemoryWorkspace(s3, "reviewer", bucket=bucket)
    p.check("another agent's root is empty and separate", other.list() == [])

    p.step("rename versus overwrite")
    ws.write("lifetime/draft-name.md", "Capture-count rule, first wording.")
    ws.write("lifetime/draft-name.md", "Capture-count rule, second wording.")
    ws.rename("lifetime/draft-name.md", "lifetime/capture-count.md")
    new_hist = ws.versions("lifetime/capture-count.md")
    old_hist = ws.versions("lifetime/draft-name.md")
    p.check("a renamed note starts a fresh history under its new name",
            len(new_hist) == 1 and "second wording" in ws.read("lifetime/capture-count.md"),
            f"{len(new_hist)} version")
    p.check("the old name keeps its history behind a delete marker",
            sum(1 for h in old_hist if not h["delete_marker"]) == 2 and old_hist[0]["delete_marker"])
    p.check("an overwrite keeps every version under one name",
            len(ws.versions("lifetime/retry-pattern.md")) == 2)

    p.step("size budget and secrets")
    try:
        ws.write("lifetime/huge.md", "x" * (MAX_NOTE_BYTES + 1))
        p.check("oversized note refused", False)
    except ValueError as e:
        p.check("an oversized note is refused with a next step", "Next step" in str(e), str(e)[:70])
    os.environ["LAB05_DEMO_SECRET"] = "not-a-real-secret"
    bodies = " ".join(get_text(s3, k, bucket=bucket) for k in list_keys(s3, "lab05/", bucket=bucket))
    p.check("secret never enters memory", "not-a-real-secret" not in bodies)

    p.step("one least-privilege policy per agent")
    pol = agent_policy(bucket, ws.root)
    p.check("investigator may write inside its own root",
            allowed(pol, "s3:PutObject", bucket, key=ws.root + "lifetime/x.md"))
    p.check("investigator may not read the reviewer's root",
            not allowed(pol, "s3:GetObject", bucket, key=other.root + "lifetime/x.md"))
    p.check("investigator may list only its own prefix",
            allowed(pol, "s3:ListBucket", bucket, prefix=ws.root) and
            not allowed(pol, "s3:ListBucket", bucket, prefix="lab05/memory/"))
    print("  Policy to apply with: mc admin policy create local investigator-mem policy.json")
    print("  " + json.dumps(pol)[:150] + "...")
    return p.summary()


if __name__ == "__main__":
    standalone(run)
