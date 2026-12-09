// How the Node/Express backend (services/rag.js) talks to the RAG service. Node 18+ (global fetch).
// Start the RAG service first:  python -m repolens_rag serve      (http://localhost:8000)
const RAG = process.env.RAG_SERVICE_URL || "http://localhost:8000";

async function call(method, path, body) {
  const r = await fetch(`${RAG}${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json();
  if (!r.ok) {
    const err = new Error(data.error || `RAG service error ${r.status}`); // every error is {"error": "..."}
    err.status = r.status;
    throw err;
  }
  return data;
}

// Call right after the repo is saved in MongoDB. Returns immediately: { repo_id, status: "indexing" }
exports.ingestRepo = (repoId, { url, owner, name, branch }) =>
  call("POST", "/ingest", { repo_id: String(repoId), url, owner, name, branch });

// { repo_id, status: "indexing" | "ready" | "failed", error, files, chunks, commit_id }
exports.getStatus = (repoId) => call("GET", `/status/${repoId}`);

// askRag(): { answer, sources: [{ path, lines }] }
// Errors: 404 not ingested, 409 still indexing / failed, 502 LLM provider down.
// Use a generous timeout (>= 60 s) - a real LLM can take a while.
exports.askRag = (repoId, question) => call("POST", "/query", { repo_id: String(repoId), question });

if (require.main === module) {
  (async () => {
    const id = "demo-click";
    console.log(await exports.ingestRepo(id, { url: "https://github.com/pallets/click", owner: "pallets", name: "click", branch: "main" }));
    let st;
    do { await new Promise((r) => setTimeout(r, 3000)); st = await exports.getStatus(id); console.log(st.status); }
    while (st.status === "indexing");
    if (st.status !== "ready") throw new Error(st.error);
    const ans = await exports.askRag(id, "How does click parse command line options?");
    console.log(ans.answer, ans.sources);
  })().catch((e) => { console.error(e.message); process.exit(1); });
}
