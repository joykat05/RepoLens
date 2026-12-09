# RepoLens RAG service – team guide (simple version)

The RAG service is a small server on **http://localhost:8000**. The backend calls it from
`services/rag.js → askRag()`. Follow ONE path below.

---

## Step 0 – Use Python 3.11  (important)

The project was built and tested on **Python 3.11**. On one Windows laptop, Python 3.12 crashed
ChromaDB silently; a clean Python 3.11 setup worked. We could not prove the Python version alone
was the cause, but using 3.11 everywhere removes the risk.

Check yours:
```
python --version
```
If it does not say `3.11.x`, install it first:
- **Easiest if you use Anaconda:**
  ```
  conda create -n repolens python=3.11 -y
  conda activate repolens
  ```
  (then you do NOT need a venv - skip the venv step below)
- **Or** install Python 3.11 from python.org and create the venv with it (Windows):
  ```
  py -3.11 -m venv venv
  ```

---

## Path A – Quick start (2 minutes, no big downloads) – best for backend / frontend work

Answers are a simple bullet list of the most relevant files (dummy LLM) but the **request/response
format is exactly the real one**, so you can build the whole flow.

1. Open a terminal in the `rag-service` folder.
2. Create + activate a venv (skip if you made a conda env above):

   | Windows PowerShell | macOS / Linux |
   |---|---|
   | `py -3.11 -m venv venv` | `python3.11 -m venv venv` |
   | `venv\Scripts\Activate.ps1` | `source venv/bin/activate` |

   You should now see `(venv)` at the start of the line. (PowerShell says "scripts is disabled"?
   Run `Set-ExecutionPolicy -Scope Process Bypass` and activate again.)
3. Install: `pip install -r requirements.txt`
4. Start the service: `python -m repolens_rag serve`  (leave this window open)
5. In the **backend** `.env` set `RAG_MOCK=false` and `RAG_SERVICE_URL=http://localhost:8000`, restart the backend.
6. Test with a real repo, in a **second** terminal (activate the same venv/conda env there too):
   ```
   python examples/try_service.py pallets itsdangerous main "How does signing work?"

   this is one is big and i was not able to do in my laptop case of less cpu and memory can try if u think ur laptop can:-
   python examples/try_service.py pallets click main "How does click parse options?"
   ```

## Path B – Real answers (real embeddings + real LLM)

Do Path A steps 1-3, then:

1. `pip install chromadb transformers`
2. `pip install torch --index-url https://download.pytorch.org/whl/cpu`
3. Copy `.env.example` to `.env` (`copy .env.example .env`) and paste **your own** free Groq key
   (see `SETUP.md` Part C). Never commit `.env`.
4. `python -m repolens_rag llm-test` → must end with `LLM RESULT: WORKS`
   (model "not in the list"? copy a chat model name from the list into `REPOLENS_LLM_MODEL`).
5. `python -m repolens_rag doctor` → must end with `ALL CHECKS PASSED`
   (first run downloads the ~500 MB model once; it also prints your Python/package versions).
6. `python -m repolens_rag serve`, then Path A steps 5-6.

The first ingest of a real repo takes a few minutes on CPU; later syncs only re-process changed files.

## Path C – one shared service

One person runs Path B; everyone else sets `RAG_SERVICE_URL=http://<that-pc>:8000`. Nobody else needs
torch or the model. (Same Wi-Fi/network, or a tunnel. Do not expose it publicly.)

---

## Contract (what the backend calls)

| Call | Send | Get back |
|---|---|---|
| `POST /ingest` | `{repo_id, url, owner, name, branch}` | `202 {repo_id, status:"indexing"}` |
| `GET /status/{repo_id}` | – | `{status:"indexing"\|"ready"\|"failed", error, files, chunks, commit_id, truncated}` |
| `POST /query` | `{repo_id, question}` | `{answer, sources:[{path, lines:"10-25", start_line, end_line, name}]}` |
| `DELETE /repos/{repo_id}` | – | `{deleted}` |

Errors are always `{"error":"message"}`: **400** bad input · **404** not ingested · **409** still
indexing (or failed - message says why) · **502** LLM provider failed (message has the reason) · **500** internal.

Backend tips:
- Call `/ingest` right after saving the repo, then check `/status/{id}` every 3-5 s until `ready`. Show "indexing…" meanwhile.
- Send `repo_id` as the MongoDB `_id` **string** (it is also the index name, so repos never mix).
- Give `/query` a timeout of **60 s or more**.
- Calling `/ingest` again for the same repo pulls the newest commit and re-indexes only what changed.
- Max ~500 indexable files per repo (`truncated: true` = it was cut).

## GitHub token

The service downloads repos with the GitHub API. Without a token GitHub allows only **60 requests/hour**
(one ingest ≈ 3). Add `GITHUB_TOKEN=...` to the RAG service's `.env` (GitHub → Settings → Developer
settings → Personal access tokens; no extra permissions needed for public repos). Never commit it.

## If something breaks

First run `python -m repolens_rag doctor` and read the first lines: they show your Python and package
versions. Send those lines when asking for help.

| Problem | Fix |
|---|---|
| Connection refused from backend | RAG service not running, or wrong `RAG_SERVICE_URL` |
| `/query` → 409 "still being indexed" | Wait, check `/status/{id}` |
| `/status` → failed "not found or private" | Wrong owner/name/branch, or private repo without `GITHUB_TOKEN` |
| `/status` → failed "rate limit" | Add `GITHUB_TOKEN` |
| `/query` → 502 "HTTP 404" model not found | `python -m repolens_rag llm-test`, fix `REPOLENS_LLM_MODEL` |
| `/query` → 502 "HTTP 401" | LLM key wrong in `.env` |
| Program stops silently, exit code `-1073741819` (ChromaDB, Windows) | Use Python 3.11 (Step 0), delete the old `venv` folder, create a fresh one, reinstall everything. Until it works set `REPOLENS_VECTOR_STORE=memory` in `.env` |
| Anything else | See `SETUP.md` |
