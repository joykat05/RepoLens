"""Try the running service exactly the way the backend will: ingest -> poll status -> query.

    python examples/try_service.py pallets click main "How does click parse options?"
    python examples/try_service.py <owner> <name> [branch] ["question"]

Start the service first in another terminal:  python -m repolens_rag serve
Works the same on Windows, macOS and Linux (no curl quoting headaches).
"""
import sys
import time

import httpx

BASE = "http://localhost:8000"
owner, name = sys.argv[1], sys.argv[2]
branch = sys.argv[3] if len(sys.argv) > 3 else None
question = sys.argv[4] if len(sys.argv) > 4 else "Give me an overview of how this repository is organised."
repo_id = f"try-{owner}-{name}"

c = httpx.Client(base_url=BASE, timeout=120)
print("health:", c.get("/health").json())

r = c.post("/ingest", json={"repo_id": repo_id, "url": f"https://github.com/{owner}/{name}",
                            "owner": owner, "name": name, "branch": branch})
print("ingest:", r.status_code, r.json())

t0 = time.time()
while True:
    st = c.get(f"/status/{repo_id}").json()
    print(f"  status after {time.time() - t0:5.1f}s: {st['status']}")
    if st["status"] != "indexing":
        break
    time.sleep(3)
print("final status:", st)
if st["status"] != "ready":
    sys.exit(1)

r = c.post("/query", json={"repo_id": repo_id, "question": question})
print("\nquery:", r.status_code)
body = r.json()
if r.status_code != 200:
    print(body)
    sys.exit(1)
print(body["answer"])
print("\nsources:")
for s in body["sources"]:
    print(f"  {s['path']}  lines {s['lines']}")
print("timings (ms):", body["timings_ms"])
