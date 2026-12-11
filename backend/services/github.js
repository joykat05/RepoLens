import axios from "axios";

const gh = axios.create({
  baseURL: "https://api.github.com",
  headers: {
    Accept: "application/vnd.github+json",
    ...(process.env.GITHUB_TOKEN && {
      Authorization: `Bearer ${process.env.GITHUB_TOKEN}`,
    }),
  },
});
gh.get("/user")
  .then(({ data }) => {
    console.log("GitHub authenticated:", data.login);
  })
  .catch((err) => {
    console.log("GitHub auth error:", err.response?.status);
    console.log("GitHub error:", err.response?.data?.message);
  });
export function parseGithubUrl(url) {
  const m = url.match(/github\.com\/([^/]+)\/([^/#?]+)/i);
  if (!m) return null;
  return { owner: m[1], repo: m[2].replace(/\.git$/, "") };
}

export async function getRepoInfo(owner, repo) {
  const { data } = await gh.get(`/repos/${owner}/${repo}`);
  return data;
}

// branch exist karti hai ya nahi (404 aaye to nahi hai)
export async function getBranch(owner, repo, branch) {
  const { data } = await gh.get(`/repos/${owner}/${repo}/branches/${branch}`);
  return data;
}

export async function getTree(owner, repo, branch) {
  const b = await getBranch(owner, repo, branch);
  const treeSha = b.commit.commit.tree.sha;
  const { data } = await gh.get(
    `/repos/${owner}/${repo}/git/trees/${treeSha}?recursive=1`
  );
  return data;
}

export async function getFile(owner, repo, path, branch) {
  const { data } = await gh.get(`/repos/${owner}/${repo}/contents/${path}`, {
    params: branch ? { ref: branch } : {},
  });
  return Buffer.from(data.content, "base64").toString("utf-8");
}