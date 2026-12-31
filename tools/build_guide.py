"""Build index.html (the lab guide) from each lab's META and a results file.

  python3 run_all.py --moto --json results.json
  python3 tools/build_guide.py results.json

The guide's "Expected proof" lines come from a real run, so the page and
the code can't drift apart.
"""
import html, importlib, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from run_all import LABS

E = html.escape
results = {}
if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
    data = json.load(open(sys.argv[1]))
    results = {r["id"]: r for r in data["labs"]}
    backend, total = data["backend"], data["checks_passed"]
else:
    backend, total = None, None
mods = [importlib.import_module(f"labs.{n}") for n in LABS]

CSS = """
body{font-family:Georgia,serif;margin:0;color:#1a2332;background:#f7f5ef}
header{background:#0e1e3a;color:#f5eeda;padding:2.2rem 1.2rem}
header h1{margin:0 0 .4rem;font-size:1.9rem} header p{margin:.2rem 0;color:#c9d4e8}
main{max-width:900px;margin:0 auto;padding:1.2rem}
section{background:#fff;border:1px solid #ddd5c2;border-left:5px solid #c9a227;border-radius:6px;padding:1.1rem 1.3rem;margin:1.1rem 0}
section.opt{border-left-style:dashed}
h2{color:#0e1e3a;margin:.1rem 0} h3{color:#8a6d1a;margin:1rem 0 .3rem;font-size:.95rem;text-transform:uppercase;letter-spacing:.05em}
.mod{color:#5a6a82} pre{background:#0e1e3a;color:#f5eeda;padding:.7rem .9rem;border-radius:5px;overflow-x:auto;white-space:pre-wrap}
code{font-family:ui-monospace,Menlo,monospace;font-size:.92em} blockquote{border-left:3px solid #c9a227;margin:.4rem 0;padding:.2rem .9rem;font-style:italic}
nav li span{color:#5a6a82;font-size:.85em} a{color:#0e4d8a}
table{border-collapse:collapse;width:100%;font-size:.9rem} th,td{border:1px solid #ddd5c2;padding:.35rem .5rem;text-align:left;vertical-align:top}
th{background:#f3eedf} .pass{color:#1d6b2f;font-weight:bold} .skip{color:#8a6d1a}
ul.checks{columns:2;font-size:.88rem;padding-left:1.1rem} ul.checks li{break-inside:avoid;margin-bottom:.15rem}
.tag{display:inline-block;border:1px dashed #8a6d1a;border-radius:4px;padding:0 .35rem;font-size:.8rem;color:#8a6d1a}
@media print{body{background:#fff}header{padding:1rem}section{break-inside:auto}section.lab,#map,#interview{break-before:page}h2,h3{break-after:avoid}pre,ol,ul,blockquote,tr{break-inside:avoid}}
"""


def li(items):
    return "".join(f"<li>{E(i)}</li>" for i in items)


out = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
       f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
       f"<title>MinIO Agentic Labs v3 - runnable proofs and use cases</title><style>{CSS}</style></head><body>"]
out.append("<header><h1>MinIO Agentic Labs v3</h1>"
           "<p>Runnable proofs for every module of the AIStor agentic course, plus six use-case labs on the "
           "MinIO features customers buy: notifications, Object Lock, conditional writes, STS, RAG and a model "
           "registry. Community MinIO (pgsty/minio) with boto3 and minio-py; real Apache Iceberg in Lab 04B.</p>"
           "<p>One scenario throughout: an investigator agent working payment-dispute case CASE-1042, reviewed by a "
           "second agent.</p></header><main>")

real = bool(results) and backend == "minio"
proof = (f"<p>Verified against <b>{'a real MinIO server' if real else E(str(backend))}</b>: <b>{total} checks passed across "
         f"{sum(1 for r in results.values() if r['status'] == 'passed')} labs</b>"
         + ("" if real else ". This run used a stand-in; run against MinIO for the real proof") + ".</p>"
         if results else "")
out.append(f"""<section><h2>Start here</h2>
<h3>Honest scope, first</h3>
<p>These labs prove the <b>patterns</b> from the course on <b>community MinIO</b> through plain S3 APIs. They do not use
or claim AIStor proprietary features (Memory mounts and vault, the AIStor Tables built-in catalog, Object Lambda,
OpenSharing). Each lab names the AIStor feature it stands in for. The model is a deterministic stub: no LLM, no API key,
reproducible numbers.</p>
<h3>Run everything</h3>
<pre>cp .env.example .env              # set your own password
docker compose up -d              # community MinIO, loopback only (127.0.0.1:9000)
python3 -m venv .venv &amp;&amp; . .venv/bin/activate
pip install -r requirements-extras.txt   # or requirements.txt for the core labs only
python3 run_all.py --json         # all labs, fresh bucket, results.json, exit code 1 on any failure</pre>
<p>No MinIO handy? The same code runs against a local S3 stand-in:</p>
<pre>python3 run_all.py --moto         # moto's S3 server on a free loopback port
python3 run_all.py --moto --only 03,04b
python3 -m pytest tests -q        # every lab end to end, plus unit tests of the guards
LABS_LIVE=1 python3 -m pytest tests -q   # the same tests against your MinIO</pre>
{proof}
<h3>What changed in v3</h3>
<ul><li>One repo again: the deeper v2 labs and the GitHub labs 00, 13, 14 and 15 are merged; every earlier claim is still checked.</li>
<li>Six use-case labs (16-21) use MinIO features a customer pays for: bucket notifications, Object Lock, conditional writes, STS, a RAG index and a model registry.</li>
<li>Fixed: presigned links were signed with the legacy SigV2 scheme, so the tamper and expiry checks never ran; Lab 13 now counts real requests; Lab 15 negotiates the MCP version and passes an interop check with the official MCP SDK.</li>
<li>AIStor Free is handled: a paid-tier refusal (XMinioPaidTierLicenseRequired) is reported as a named skip, never a crash.</li>
<li>CI runs the tests on moto and the full suite on a real MinIO container on every push.</li></ul>
<h3>Contents</h3><nav><ol>""")
for m in mods:
    out.append(f"<li><a href='#{m.META['slug']}'>Lab {E(m.META['id'])} - {E(m.META['title'])}</a> "
               f"<span>{E(m.META['video'])}{' · optional' if m.META.get('optional') else ''}</span></li>")
out.append("<li><a href='#map'>Lab to course to AIStor map</a></li><li><a href='#usecases'>Use-case review</a></li><li><a href='#policies'>Agent identities on real MinIO</a></li>"
           "<li><a href='#hetzner-github'>Running it on a server</a></li><li><a href='#interview'>Interview lines</a></li></ol></nav></section>")

for m in mods:
    M = m.META
    r = results.get(M["id"], {})
    checks = r.get("checks", [])
    skipped = r.get("skipped", [])
    status = (f"<span class='pass'>{r['passed']}/{r['total']} checks passed</span>"
              if r.get("status") == "passed" else E(r.get("status", "not run yet")))
    out.append(f"<section id='{M['slug']}' class='lab{' opt' if M.get('optional') else ''}'>"
               f"<h2>Lab {E(M['id'])} - {E(M['title'])}</h2>"
               f"<p class='mod'>{E(M['video'])} · {E(M['deck'])} · <code>{E(M['file'])}</code>"
               f"{' · <span class=tag>Optional</span>' if M.get('optional') else ''}</p>"
               f"<h3>Concept</h3><p>{E(M['concept'])}</p>"
               f"<h3>AIStor feature it stands in for</h3><p>{E(M['aistor'])}</p>"
               f"<h3>Step by step</h3><ol>{li(M['steps'])}</ol>"
               f"<h3>Run it</h3><pre>python3 {E(M['file'])}   # MinIO\n"
               f"python3 {E(M['file'])} --moto   # S3 stand-in</pre>"
               f"<h3>Expected proof</h3><p>{status}</p>")
    if checks:
        out.append("<ul class='checks'>" + "".join(f"<li>{E(c['name'])}</li>" for c in checks) + "</ul>")
    if skipped:
        out.append("<p class='skip'>Skipped on this backend: " +
                   "; ".join(E(s['name']) for s in skipped) + f". {E(skipped[0]['reason'])}.</p>")
    if r.get("facts"):
        out.append("<p>Measured: " + "; ".join(f"{E(k.replace('_', ' '))} = {E(str(v))}" for k, v in r["facts"].items()) + "</p>")
    out.append(f"<h3>Break it on purpose</h3><ul>{li(M['break_it'])}</ul>"
               f"<h3>Honest scope</h3><p>{E(M['scope'])}</p>"
               f"<h3>Explain it to a customer</h3><p>{E(M['customer'])}</p>"
               f"<h3>Say it</h3><blockquote>{E(M['say'])}</blockquote></section>")

out.append("<section id='map'><h2>Lab to course to AIStor map</h2><table><tr><th>Lab</th><th>Course video</th>"
           "<th>Deck module</th><th>AIStor feature it stands in for</th></tr>")
for m in mods:
    M = m.META
    out.append(f"<tr><td><a href='#{M['slug']}'>{E(M['id'])}</a> {E(M['title'])}</td><td>{E(M['video'])}</td>"
               f"<td>{E(M['deck'])}</td><td>{E(M['aistor'])}</td></tr>")
out.append("</table></section>")

uc_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "use_cases.json")
if os.path.exists(uc_path):
    uc = json.load(open(uc_path))
    out.append("<section id='usecases'><h2>Use-case review</h2><p>Which customer problem each lab answers, and what "
               "is still missing. Full write-up in <code>docs/USE-CASES.md</code>.</p><table><tr><th>Use case</th>"
               "<th>Who asks for it</th><th>Labs</th><th>Coverage</th></tr>")
    for u in uc["covered"]:
        out.append(f"<tr><td>{E(u['use_case'])}</td><td>{E(u['who'])}</td><td>{E(', '.join(u['labs']))}</td>"
                   f"<td>{E(u['coverage'])}</td></tr>")
    out.append("</table><h3>Not covered yet</h3><ul>" +
               "".join(f"<li><b>{E(g['use_case'])}:</b> {E(g['why'])}</li>" for g in uc["gaps"]) + "</ul></section>")

out.append("""<section id='policies'><h2>Agent identities on real MinIO</h2>
<p class='mod'>Labs 05 and 06 · <code>tools/make_policies.py</code></p>
<h3>Concept</h3><p>Labs 05 and 06 check policies with a small evaluator, and Lab 19 now sends the same policies to MinIO's STS
so the server enforces them. For long-lived users instead of 15-minute session keys, create one user per agent with the
policy generated from the lab's mode table.</p>
<h3>Step by step</h3><ol>
<li>Run the labs once and note the bucket name printed at the end.</li>
<li><code>python3 tools/make_policies.py &lt;bucket&gt;</code> writes <code>policies/investigator.json</code> and <code>policies/reviewer.json</code> and prints the <code>mc</code> commands.</li>
<li>Read both files, then run the printed <code>mc admin user add</code>, <code>policy create</code> and <code>policy attach</code> commands yourself, with your own long secrets.</li>
<li>Try a PUT to <code>lab06/memory/investigator/lifetime/</code> with the reviewer's keys: MinIO answers AccessDenied.</li></ol>
<h3>Honest scope</h3><p>Nothing is applied for you. <code>mc</code> needs an alias for your MinIO set up with the root credentials from <code>.env</code>.</p></section>""")

out.append("""<section id='hetzner-github'><h2>Running it on a server, step by step</h2>
<p class='mod'>Full copy-paste version in <code>HETZNER-GITHUB.md</code>; one-command setup in <code>scripts/setup-hetzner.sh</code></p>
<h3>Concept</h3><p>MinIO runs on a Linux server, <code>YOUR-SERVER</code>, loopback-only, and you log in as an ordinary user.
Code lives in GitHub; the MinIO password stays in a server-only <code>.env</code> that git ignores.</p>
<h3>Step by step</h3><ol>
<li>Server, as your own user in the <code>docker</code> group (not root): <code>ssh YOUR-USER@YOUR-SERVER</code>, then <code>git clone https://github.com/gjoby/minio-agentic-labs.git</code>.</li>
<li>Server: <code>cd minio-agentic-labs</code>; the setup script writes <code>.env</code> with a random password if there isn't one, or copy your own and <code>chmod 600 .env</code>.</li>
<li>Server: <code>bash scripts/setup-hetzner.sh</code> starts MinIO, builds the venv and runs every lab; or do it by hand with <code>pip install -r requirements-extras.txt</code> and <code>python3 run_all.py --json</code>.</li>
<li>Server: <code>bash scripts/setup-hetzner.sh --test</code> adds the live pytest run; <code>tools/cleanup_buckets.py</code> removes old runs.</li>
<li>Optional console: <code>ssh -L 9001:127.0.0.1:9001 YOUR-USER@YOUR-SERVER</code> from your laptop. Never open 9000 or 9001 publicly.</li>
<li>GitHub: every push runs the suite on a real MinIO container in CI.</li></ol>
<h3>Honest scope</h3><p>Instructions only: nothing here was run on your server for you.</p></section>""")

out.append("<section id='interview'><h2>Interview lines, one per lab</h2><table><tr><th>Lab</th><th>Say it</th></tr>")
for m in mods:
    out.append(f"<tr><td>{E(m.META['id'])}</td><td>{E(m.META['say'])}</td></tr>")
out.append("</table></section>")
out.append("""<section><h2>What to do next</h2><p>Swap one pattern at a time for the product or production equivalent and
re-run, keeping each lab's checks as the contract: the SQL catalog in Lab 04B for the AIStor Tables REST catalog (see the
Hello Tables lab), the hashing embedding in Lab 20 for a real embedding model, the stub model in Lab 14 for a real model
behind the Lab 15 tools, and ListenBucketNotification in Lab 16 for a durable webhook or Kafka target with a queue directory.</p></section></main></body></html>""")

with open("index.html", "w") as f:
    f.write("\n".join(out))
print(f"index.html written: {len(mods)} labs")
