import axios from "axios";

export async function askRag(repo, question) {
  // Jab tak Ray ki service ready nahi, mock reply
  if (process.env.RAG_MOCK !== "false") {
    return {
      answer: `Mock answer for: "${question}"`,
      sources: [{ path: "README.md", lines: "1-5" }],
    };
  }

  const { data } = await axios.post(`${process.env.RAG_SERVICE_URL}/query`, {
    repo_id: repo._id.toString(),
    question,
  });
  return data; // { answer, sources }
}