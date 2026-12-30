# Use-case review

Which customer problem each lab answers, who asks for it, how well the lab
covers it, and what is still missing. The same data drives the "Use-case
review" section of `index.html` (`docs/use_cases.json`).

## Covered

| Use case | Who asks for it | Labs | Coverage |
|---|---|---|---|
| Agent memory and state that outlive the process | Teams building support, claims or dispute agents | 01, 05, 06, 07, 08, 11, 12 | Strong |
| Replayable, undoable agent actions | Operations and risk teams | 00, 03, 07, 10 | Strong |
| Lakehouse tables agents can query | Data platform teams on Iceberg, Trino, Spark or Dremio | 04, 04B, 13 | Partial: SQL catalog, not the AIStor Tables REST catalog |
| Event-driven agent pipelines | Document intake: claims, KYC onboarding, invoices | 16, 03 | Real notifications; durable targets described, not run |
| Compliance-grade audit trail | Banks, payments, healthcare | 17 | Strong |
| Many agents on one queue, no coordination database | Agent platform teams | 18, 04 | Strong |
| Least privilege and prompt-injection blast radius | Security teams, CISOs | 19, 05, 06, 02 | Strong; OpenID or LDAP identities not shown |
| RAG knowledge base with auditable citations | Support, legal, internal knowledge | 20 | Partial: hashing embeddings, brute-force search |
| Model and dataset registry | ML platform and MLOps teams | 21 | Partial: AIHub's Hugging Face API not shown |
| Sharing exact evidence with outside reviewers | Auditors, partners, regulators | 07B, 00 | Object level; table sharing not shown |
| One tool layer for any model | Teams choosing frameworks and models | 15, 14, 09, 10 | Good; AIStor's own MCP server not used |
| Cost and performance hygiene | FinOps and data platform teams | 13, 21, 08 | Partial: no warp or multi-node numbers |

## How each new lab maps to a conversation

- **Lab 16, event-driven agents.** "Our claims agent polls a bucket every
  minute." Show the event naming an exact version, and the claim object that
  makes a duplicate delivery harmless.
- **Lab 17, immutable audit trail.** "Compliance won't let an agent issue
  refunds." Show the server refusing deletes, the forged record breaking the
  chain, and compliance retention that even root can't shorten.
- **Lab 18, coordination.** "We added Redis just for locks." Show the lost
  update, then If-Match, then eight workers losing nothing.
- **Lab 19, least privilege.** "What if the model is tricked?" Show the
  15-minute key and four refusals from the server.
- **Lab 20, RAG.** "Which policy did the bot quote last month?" Show the
  versioned citation and the replayed index.
- **Lab 21, model registry.** "Is prod the model we tested?" Show the digest
  check refusing corrupted bytes and the one-step rollback.

## Not covered yet

- **Replication and disaster recovery.** Needs two deployments and is not in
  AIStor Free. Two community containers on one host could show bucket
  replication; this is the most-asked field topic still missing.
- **Encryption at rest with a KMS.** Needs KES or AIStor's key manager;
  AIStor Free refuses encryption calls.
- **Tiering and lifecycle transitions.** Paid on AIStor; Lab 03 only
  configures expiry.
- **AIStor Tables, Memory, PromptObject, AIHub.** AIStor-only. The Hello
  Tables lab covers Tables separately.
- **Scale-out and Kubernetes.** All labs are single node: prepare erasure
  coding, healing, the operator and warp as talking points.
- **Observability.** Prometheus metrics and audit webhooks run on community
  MinIO and would make a short next lab.
