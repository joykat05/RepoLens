# RepoLens RAG – setup & testing guide

Commands are shown for **Windows (PowerShell)** and **macOS/Linux**. Use **Python 3.11** (the tested version, see TEAMMATES.md Step 0).
Do Part A first (2 minutes, no downloads), then B (real UniXcoder + ChromaDB), C (real LLM),
D (run it as the service your teammate's backend calls).

---

## Part A – run it with the dummy components

**1. Unzip and open a terminal in the folder**
```
cd repolens-rag
```

**2. Create a virtual environment and install the requirements**

A virtual environment ("venv") is a private folder of Python packages for this project, so
nothing clashes with other projects. Run these commands **one at a time**, in the terminal
that is open inside the `repolens-rag` folder.

*Windows (PowerShell)*

1. Create it (do this only once):
   ```
   python -m venv venv
   ```
   Nothing is printed; a new `venv` folder appears.
2. Activate it (do this every time you open a new terminal):
   ```
   venv\Scripts\Activate.ps1
   ```
   Success: your prompt now starts with `(venv)`.
   **If you get a red error saying "running scripts is disabled"**, run this once, then
   repeat the activate command:
   ```
   Set-ExecutionPolicy -Scope Process Bypass
   ```
   (It only affects this one terminal window and is safe.)
3. Install the packages:
   ```
   pip install -r requirements.txt
   ```
   Wait for it to finish (about a minute); the last line says `Successfully installed ...`.

*macOS / Linux*
```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```
Success: your prompt starts with `(venv)`.

If you close the terminal later, open it again in the same folder and only repeat the
**activate** command (step 2) - no need to create or install again.

**3. Run the tests – expect `61 passed`**
```
python -m pytest
```

**4. Index the sample repo and ask a question**
```
python -m repolens_rag index sample_repo/tinyshop
python -m repolens_rag ask tinyshop "How are passwords hashed?"
```
You should see an answer citing `hash_password` in `auth.py`.

**5. Measure retrieval (Recall@5 / MRR)**
```
python -m repolens_rag eval tinyshop sample_repo/tinyshop_questions.json
```

---

## Part B – real UniXcoder + real ChromaDB

**6. Install the real libraries** (inside the activated venv)
```
pip install chromadb
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install transformers
```
`torch` is ~200 MB (CPU build). With an NVIDIA GPU you can install the normal CUDA build instead.

**7. Create your `.env` file** – all settings live here, so you never set variables by hand.

| Windows | macOS / Linux |
|---|---|
| `copy .env.example .env` | `cp .env.example .env` |

Open `.env` in any editor. For now just change one line, so the LLM stays dummy until Part C:
```
REPOLENS_LLM=dummy
```
Leave `REPOLENS_EMBEDDER=unixcoder` and `REPOLENS_VECTOR_STORE=chroma` as they are.
(`.env` is read from the folder you start Python in, so always run commands from `repolens-rag`.)

**8. Check that the real embeddings work – the key test**
```
python -m repolens_rag doctor
```
First run downloads `microsoft/unixcoder-base` (~500 MB, once; needs internet). Expected:
```
semantic check: 4/4
vector store 'chroma': OK
```
The test queries share **no words** with the code ("arrange numbers from smallest to largest"
must find a bubble-sort function), so 4/4 proves the embeddings are semantic. The dummy
embedder scores 1/4 – that is normal.

**9. Re-index with the real embedder** (delete the old dummy index first – vector sizes differ)

| Windows | macOS / Linux |
|---|---|
| `Remove-Item -Recurse -Force .repolens_data` | `rm -rf .repolens_data` |

```
python -m repolens_rag index sample_repo/tinyshop
python -m repolens_rag retrieve tinyshop "protect a secret with a one-way digest"
python -m repolens_rag eval tinyshop sample_repo/tinyshop_questions.json
```
The `retrieve` should put `hash_password` first. The `eval` table is now your **real**
dense / BM25 / hybrid result (use a bigger repo + your own 10-20 questions for the report).

---

## Part C – real LLM

The module talks to any OpenAI-compatible chat API. Two free-tier-friendly options
(limits and model names change – check the provider's page if something is rejected):

**Option 1 – Groq.** Create an account at console.groq.com, open *API Keys*, create a key.
**Option 2 – Google Gemini.** Create a key in Google AI Studio (aistudio.google.com).

Edit `.env`: set `REPOLENS_LLM=openai_compatible`, and fill the block for your provider
(both blocks are already in `.env.example`; keep only one active):
```
REPOLENS_LLM=openai_compatible
REPOLENS_LLM_BASE_URL=https://api.groq.com/openai/v1
REPOLENS_LLM_MODEL=openai/gpt-oss-120b
REPOLENS_LLM_API_KEY=<your key>
```
The models available differ per account, so after saving `.env` run the test below and, if it says
your model is not in the list, copy a chat model name from that list (not `whisper`, `orpheus` or
`prompt-guard` - those are not chat models).

Gemini instead: base URL `https://generativelanguage.googleapis.com/v1beta/openai`, model
`gemini-3.8-flash` (the name used in Google's docs when I checked).

**Test the LLM settings first** (before using `ask`):
```
python -m repolens_rag llm-test
```
It prints the settings it read (the key is never shown, only its length), asks the provider which
models your key can use, and sends a one-word test message. You want to see `LLM RESULT: WORKS`.
If something is wrong it prints the provider's own error text and what to fix, for example
`FAIL your model 'xyz' is NOT in the list - copy one of the names above into REPOLENS_LLM_MODEL`.

Then try a real question: `python -m repolens_rag ask tinyshop "How are passwords hashed?"` - you
should get a written answer with `[1]`, `[2]` citations instead of the bullet list.
Never commit `.env` (it is already in `.gitignore`).

---

## Part D – run it as the service your teammate's backend calls

**10. Start the service** (leave this terminal open; the first start loads UniXcoder, ~10-30 s)
```
python -m repolens_rag serve
```
It listens on **http://localhost:8000**. Open http://localhost:8000/docs for a clickable test page.

**11. Test it like the backend will** – in a second terminal (activate the venv there too):
```
python examples/try_service.py pallets click main "How does click parse options?"
```
It calls `/ingest`, polls `/status` until `ready`, then calls `/query` and prints the answer and
sources. Run it a second time: indexing finishes almost instantly (only changed files are re-indexed).

**12. Connect to the backend.** In the backend's `.env`:
```
RAG_MOCK=false
RAG_SERVICE_URL=http://localhost:8000
```
and `examples/express_client.js` shows the three calls (`ingestRepo`, `getStatus`, `askRag`).
Set the backend's HTTP timeout for `/query` to **at least 60 seconds** (real LLMs are slow).

### API contract (agreed with the backend)

| Call | Request | Response |
|---|---|---|
| `POST /ingest` | `{repo_id, url, owner, name, branch}` | `202 {repo_id, status:"indexing"}` (returns at once; work runs in background) |
| `GET /status/{repo_id}` | – | `{repo_id, status:"indexing"|"ready"|"failed", error, files, chunks, commit_id, truncated}` |
| `POST /query` | `{repo_id, question}` | `{answer, sources:[{path, lines:"10-25", ...}]}` |
| `DELETE /repos/{repo_id}` | – | `{deleted}` |
| any error | – | `{"error":"message"}` with HTTP 400 bad input · 404 unknown repo · 409 still indexing / failed · 502 LLM down · 500 internal |

Notes:
* **How code is fetched:** `/ingest` uses the **GitHub REST API**: it reads the repo's default branch and
  latest commit SHA, then downloads the whole repo as one tarball (so Git does not need to be
  installed). If the commit has not changed since the last `/ingest`, nothing is downloaded.
  GitHub allows only **60 API requests/hour without a token** (an ingest uses about 3), so put a
  `GITHUB_TOKEN` in `.env` (raises the limit to 5000/hour, required for private repos).
  `REPOLENS_FETCH=git` switches to the git CLI instead.
* `path` in `sources` is relative to the repo root - the same string the GitHub API uses for
  `/files?path=`. `repo_id` is the ChromaDB collection name, so repos never mix.
* Calling `/ingest` again for the same `repo_id` re-syncs and re-indexes only what changed.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `UniXcoder needs pip install torch transformers` | Redo step 6 inside the activated venv |
| `doctor` says `semantic check: 1/4` | `.env` not read: run from the `repolens-rag` folder and check `REPOLENS_EMBEDDER=unixcoder` |
| Model download fails / hangs | Check internet/VPN; set `HF_HOME` to a folder with free space |
| Chroma error about embedding dimension | Old index exists – do step 9 (delete `.repolens_data`) |
| Process stops with no error, or PowerShell shows exit code `-1073741819` (ChromaDB crash on Windows) | Cause not identified; on one Windows setup it was fixed by **deleting the `venv` folder, creating a fresh one and reinstalling everything** (`pip install -r requirements.txt`, then `chromadb`, `torch`, `transformers`). Verify with `python -m repolens_rag doctor`. Until it works, use `REPOLENS_VECTOR_STORE=memory` |
| `/status` shows `failed`: "repository or branch not found, or it is private" | Wrong owner/name/branch, or private repo – add `GITHUB_TOKEN` to `.env` |
| `/status` shows `failed`: "rate limit exceeded" | Add `GITHUB_TOKEN` to `.env` (60 requests/hour without one) |
| `/status` shows `failed`: "could not reach the GitHub API" | No internet / firewall blocks api.github.com |
| `/query` returns 409 | Repo still `indexing`, or `failed` – check `/status/{repo_id}` |
| `/query` returns 502 or `ask` shows `LLM provider returned HTTP 404` | Model name wrong/retired for your key – run `python -m repolens_rag llm-test`, copy a model name from its list into `REPOLENS_LLM_MODEL` in `.env` (no quotes, no spaces) |
| `LLM provider returned HTTP 401` | API key wrong or has spaces/quotes – paste it again in `.env` |
| `LLM provider returned HTTP 429` | Free-tier rate limit reached – wait a minute and retry |
| `files` = 500 and `truncated: true` | Prototype cap of 500 files; raise `max_files` in `config.py` |
| Very slow indexing | Normal on CPU with UniXcoder - run `python -m repolens_rag bench`, then see Part E |

---

## Part E – how slow is UniXcoder, and the cloud option

**Measure it on your own computer** (takes ~1 minute, uses whatever `.env` is configured):
```
python -m repolens_rag bench
```
It times real code chunks and prints the projected time to index a small / medium / large repo.
(My own estimate for a medium repo such as `pallets/click`, 157 files and ~2000 chunks, was roughly
**7-20 minutes on a laptop CPU**; treat that as a rough guide, `bench` gives the real number.)
Only the *first* index is slow: re-syncs re-embed just the changed files, and answering a question
embeds a single short query (well under a second).

**If your laptop is too slow, run UniXcoder on another machine** and let the RAG service call it.
This is the "shared cloud-hosted embedding service" from the synopsis. On the machine that will host
the model (a cloud VM, a teammate's PC, a GPU box):
```
pip install -r requirements.txt
pip install torch transformers
EMBED_API_KEY=<make-up-a-secret> python -m repolens_rag.embedding_server
```
(Windows PowerShell: set `$env:EMBED_API_KEY="..."` first.) It listens on port 8100 and downloads the
model once. Then on the machine running the RAG service, in `.env`:
```
REPOLENS_EMBEDDER=remote
REPOLENS_EMBED_URL=http://<that-machine>:8100
REPOLENS_EMBED_API_KEY=<same secret>
```
Check with `python -m repolens_rag bench`. Vectors from the remote service are identical to local
UniXcoder, so the two modes are interchangeable. Always set an API key if the server is reachable
from the internet.

Where to host it: any always-on machine with ~2 GB free RAM works; a GPU makes it far faster.
Options: a small cloud VM (AWS/GCP/Azure/DigitalOcean), a serverless-GPU platform (Modal, Replicate,
RunPod - pay per use), or Hugging Face Inference Endpoints (paid). Hugging Face's docs currently say
new compute Spaces need a paid plan, so do not plan on free Spaces. Free Google Colab/Kaggle GPUs can
serve a demo through a tunnel but sessions expire, so they are not suitable for a running project.

---

## Part F – put the project on your own feature branch (exact steps, Windows PowerShell)

Replace `<team-repo-url>` / `<team-repo>` with the real names, and `main` with the team's default
branch if it is different. Use the clean `repolens-rag.zip` as the source - NOT your working folder
(which contains `venv`, `.venv`, `.env` with your key, and index data).

1. **Unzip** `repolens-rag.zip` somewhere, e.g. `C:\temp\repolens-clean`.
2. **Get the team repo** (skip the clone if you already have it):
   ```
   git clone <team-repo-url>
   cd <team-repo>
   git checkout main
   git pull
   ```
3. **Create your branch:**
   ```
   git checkout -b feature/rag
   ```
4. **Copy the project into a `rag-service` folder** next to `backend`:
   ```
   robocopy "C:\temp\repolens-clean\repolens-rag" rag-service /E
   robocopy "C:\repolens-rag (1)\repolens-rag" rag-service /E
   ```
   (robocopy exit codes 0-7 mean success - that is not an error.)
5. **Check what will be uploaded:**
   ```
   git status
   ```
   You must NOT see `.env`, `venv`, `.venv` or `.repolens_data`. You should see `rag-service/...`
   files like `repolens_rag/`, `SETUP.md`, `TEAMMATES.md`, `.env.example`, `requirements.txt`.
6. **Commit and push:**
   ```
   git add rag-service
   git commit -m "Add RAG service: hybrid retrieval, ingest, status, query"
   git push -u origin feature/rag
   ```
   (First time using git on this PC? Run `git config --global user.name "Your Name"` and
   `git config --global user.email "you@example.com"` first.)
7. **Check on GitHub:** open the repo in the browser, switch to branch `feature/rag`, open
   `rag-service/` and confirm there is **no `.env` file**. Then click *Compare & pull request*.

If a key or token ever gets committed, revoke it immediately (deleting it in a later commit does
not remove it from history).

After this, a teammate gets it with `git checkout feature/rag` (or after the PR is merged, from
`main`) and follows `rag-service/TEAMMATES.md`.
