import axios from "axios";

const isMock = () => process.env.RAG_MOCK !== "false";

const rag = () =>
  axios.create({ baseURL: process.env.RAG_SERVICE_URL, timeout: 90000 });

export function ragErrorMessage(err) {
  return err.response?.data?.error || err.message;
}

export async function ingestRepo(repo) {
  if (isMock()) return { status: "ready" };
  const { data } = await rag().post("/ingest", {
    repo_id: String(repo._id),
    url: repo.url,
    owner: repo.owner,
    name: repo.name,
    branch: repo.defaultBranch,
        branch: repo.branch || repo.defaultBranch,
  });
  return data; // { repo_id, status: "indexing" }
}

export async function getRagStatus(repo) {
  if (isMock()) return { status: "ready" };
  const { data } = await rag().get(`/status/${repo._id}`);
  return data; // { status, error, files, chunks, commit_id }
}

export async function askRag(repo, question) {
  if (isMock()) {
    return {
      answer: `Mock answer for: "${question}"`,
      sources: [{ path: "README.md", lines: "1-5" }],
    };
  }
  const { data } = await rag().post("/query", {
    repo_id: String(repo._id),
    question,
  });
  return data; // { answer, sources }
}