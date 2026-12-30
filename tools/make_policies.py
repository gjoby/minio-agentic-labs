"""Write least-privilege IAM policy files for the lab agents (Labs 05-06),
then print the mc commands that create one MinIO user per agent with them.

  python3 tools/make_policies.py agent-labs-1798160000

Nothing is applied for you: read the files, then run the printed commands
yourself on the server. mc must already have an alias (here: local) for
your MinIO, set up with your root credentials from .env.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from labs.lab06_memory_identity import MODES, policy_for

bucket = sys.argv[1] if len(sys.argv) > 1 else "agent-labs"
root = "lab06/memory/investigator/"
os.makedirs("policies", exist_ok=True)
for identity in MODES:
    path = f"policies/{identity}.json"
    pol = policy_for(identity, bucket, root)
    pol["Statement"].append({"Effect": "Allow", "Action": ["s3:ListBucket", "s3:ListBucketVersions"],
                             "Resource": [f"arn:aws:s3:::{bucket}"],
                             "Condition": {"StringLike": {"s3:prefix": [f"{root}*"]}}})
    with open(path, "w") as f:
        json.dump(pol, f, indent=2)
    print(f"wrote {path}")
print("\n# Create one user per agent (choose your own long secrets; never commit them):")
for identity in MODES:
    print(f"mc admin user add local {identity}-agent '<long-random-secret>'")
    print(f"mc admin policy create local {identity}-mem policies/{identity}.json")
    print(f"mc admin policy attach local {identity}-mem --user {identity}-agent")
print("\n# Check what each agent may do:")
print("mc admin user info local reviewer-agent")
