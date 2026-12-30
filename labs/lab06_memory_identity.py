"""Lab 06 -- Course videos 05-06 continued: identity, mount modes, closed writes.

Concepts: give each agent its own identity and least-privilege keys (shared
keys give every agent the widest reach any of them needs); set read-write or
read-only per area before the agent starts, and derive the policy from that
table so nobody hand-writes it; a refused write comes back as an OS-style
error that says where the agent may write; memory holds only what a tool
has closed -- a draft is not memory yet; recall skips drafts; promotion
moves a reviewer's work into lifetime memory through the owner.

Honest scope: AIStor's Put Agent Memory creates the identity and derives its
policy from the mounts, and refused writes surface as real OS errors (such
as EROFS). Here identity, modes and errors are emulated in code over S3
prefixes; the generated policies are standard IAM documents.
"""
import errno, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import BUCKET, Proof, ensure_bucket, head, list_keys, put_text, standalone
from labs.lab05_memory_workspace import MemoryWorkspace, allowed

META = {
    "id": "06", "slug": "lab06", "title": "Memory identity and modes",
    "file": "labs/lab06_memory_identity.py",
    "video": "Course videos 05-06", "deck": "Deck Module 5 (Memory: identity and mount modes)",
    "aistor": "AIStor Memory identities and mount modes (Put Agent Memory derives the policy from the "
              "mounts). Here: a mode table per identity, generated IAM policies, OS-style errors in code.",
    "concept": "Treat an agent like a human or app identity. Modes become policy, decided before the model "
               "runs. Only a closed note is memory; recall ignores drafts; a reviewer's work reaches lifetime "
               "memory only when the owner promotes it.",
    "steps": [
        "Draft a note in workspace/: it is not memory, and recall does not return it.",
        "Close it into lifetime/ with status, closer and run in metadata: now recall finds it.",
        "The reviewer tries to write lifetime/: refused with EROFS and where it may write.",
        "The reviewer writes its own workspace; the owner promotes that review into lifetime.",
        "Shared policy is read-only for both agents.",
        "Generate both identities' policies from the mode table; check the reviewer has no write on lifetime.",
        "Compare with one shared key: every agent would get the widest reach.",
    ],
    "scope": "Modes are enforced in the wrapper; on MinIO the generated policies enforce the same thing "
             "server-side once attached to each agent's own user or service account.",
    "say": "Modes are policy: who may write where is decided before the model runs, and each agent has "
           "its own keys so a tool bug can't widen its reach.",
    "break_it": [
        "Give the reviewer 'rw' on lifetime in MODES and re-run: the refusal and policy checks fail.",
        "Skip close_note and recall right after the draft: the recall check fails.",
    ],
    "customer": "Shared keys mean every agent can do what the most powerful one can. One identity per "
                "agent, with modes set up front, keeps reach small and auditable.",
}

# Mode table, per identity and area. The policy is derived from this.
MODES = {
    "investigator": {"workspace": "rw", "lifetime": "rw", "shared": "ro"},
    "reviewer":     {"workspace": "rw", "lifetime": "ro", "shared": "ro"},
}
AREAS = ("workspace", "lifetime", "shared")


class AgentMemory(MemoryWorkspace):
    """All agents mount the investigator's memory tree; modes decide writes."""

    def __init__(self, s3, identity, bucket=BUCKET, owner="investigator"):
        super().__init__(s3, owner, bucket=bucket, base="lab06", areas=AREAS)
        self.identity = identity

    def write(self, path, text, metadata=None):
        area = path.split("/")[0]
        mode = MODES[self.identity].get(area, "ro")
        if mode != "rw":
            writable = [a + "/" for a, m in MODES[self.identity].items() if m == "rw"]
            raise OSError(errno.EROFS, f"read-only area for {self.identity}: {area}/. "
                                       f"Next step: write to {', '.join(writable)} and ask the owner "
                                       f"to promote it.")
        meta = {"writer": self.identity, **(metadata or {})}
        return super().write(path, text, metadata=meta)


def close_note(mem, draft_path, lifetime_path, run_id):
    """Only a closed note becomes memory: draft -> lifetime, stamped closed."""
    return mem.write(lifetime_path, mem.read(draft_path),
                     metadata={"status": "closed", "closed-by": mem.identity, "run-id": run_id})


def recall(mem, word):
    """Recall reads lifetime/ only, and only closed notes."""
    hits = []
    for rel in mem.list():
        if not rel.startswith("lifetime/"):
            continue
        meta = head(mem.s3, mem.root + rel, bucket=mem.bucket)["Metadata"]
        if meta.get("status") == "closed" and word.lower() in mem.read(rel).lower():
            hits.append(rel)
    return hits


def policy_for(identity, bucket, root):
    stmts = []
    for area, mode in MODES[identity].items():
        acts = ["s3:GetObject", "s3:GetObjectVersion"] + (
            ["s3:PutObject", "s3:DeleteObject"] if mode == "rw" else [])
        stmts.append({"Effect": "Allow", "Action": acts,
                      "Resource": [f"arn:aws:s3:::{bucket}/{root}{area}/*"]})
    return {"Version": "2012-10-17", "Statement": stmts}


def run(s3, bucket=BUCKET):
    p = Proof("Lab 06 memory identity and modes")
    ensure_bucket(s3, bucket)
    inv = AgentMemory(s3, "investigator", bucket=bucket)
    rev = AgentMemory(s3, "reviewer", bucket=bucket)

    p.step("only closed notes are memory")
    inv.write("workspace/draft.md", "Retry double-capture: verify capture count.")
    p.check("draft is not memory yet", "lifetime/retry-pattern.md" not in inv.list())
    p.check("recall does not return a draft", recall(inv, "capture count") == [])
    close_note(inv, "workspace/draft.md", "lifetime/retry-pattern.md", "run-001")
    meta = head(s3, inv.root + "lifetime/retry-pattern.md", bucket=bucket)["Metadata"]
    p.check("closed note carries status, closer and run",
            meta.get("status") == "closed" and meta.get("closed-by") == "investigator"
            and meta.get("run-id") == "run-001", str(meta))
    p.check("recall finds the closed note", recall(inv, "capture count") == ["lifetime/retry-pattern.md"])

    p.step("modes are policy")
    try:
        rev.write("lifetime/retry-pattern.md", "reviewer overwrite attempt")
        p.check("reviewer lifetime write refused", False)
    except OSError as e:
        p.check("reviewer write to lifetime/ fails as EROFS and names where it may write",
                e.errno == errno.EROFS and "workspace/" in e.strerror, e.strerror[:80])
    rev.write("workspace/review.md", "Agree with investigator note; adds: check refund window.")
    p.check("reviewer can still write its own workspace", "Agree" in rev.read("workspace/review.md"))
    close_note(inv, "workspace/review.md", "lifetime/review-notes.md", "run-001")
    pm = head(s3, inv.root + "lifetime/review-notes.md", bucket=bucket)["Metadata"]
    p.check("the owner promotes the review into lifetime memory",
            pm.get("closed-by") == "investigator" and "refund window" in inv.read("lifetime/review-notes.md"))
    put_text(s3, inv.root + "shared/policy.md", "Refunds need capture-count evidence.", bucket=bucket)
    for agent in (inv, rev):
        try:
            agent.write("shared/policy.md", "changed by agent")
            p.check(f"shared policy write refused for {agent.identity}", False)
        except OSError:
            pass
    p.check("shared policy is read-only for both agents",
            "capture-count" in inv.read("shared/policy.md"))

    p.step("policies derived from the mode table")
    inv_pol = policy_for("investigator", bucket, inv.root)
    rev_pol = policy_for("reviewer", bucket, inv.root)
    life = inv.root + "lifetime/x.md"
    p.check("investigator policy allows writing lifetime/", allowed(inv_pol, "s3:PutObject", bucket, key=life))
    p.check("reviewer policy reads lifetime/ but cannot write it",
            allowed(rev_pol, "s3:GetObject", bucket, key=life) and
            not allowed(rev_pol, "s3:PutObject", bucket, key=life))
    shared = {"Version": "2012-10-17", "Statement":
              [s for pol in (inv_pol, rev_pol) for s in pol["Statement"]]}
    p.check("one shared key would let the reviewer write lifetime/ too",
            allowed(shared, "s3:PutObject", bucket, key=life))
    writers = {head(s3, k, bucket=bucket)["Metadata"].get("writer")
               for k in list_keys(s3, inv.root, bucket=bucket)}
    p.check("every write records which identity made it", {"investigator", "reviewer"} <= writers,
            str(sorted(w for w in writers if w)))
    return p.summary()


if __name__ == "__main__":
    standalone(run)
