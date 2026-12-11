import { Router } from "express";
import Repository from "../models/Repository.js";
import Chat from "../models/Chat.js";
import {
  parseGithubUrl,
  getRepoInfo,
  getBranch,
  getTree,
  getFile,
} from "../services/github.js";
import {
  ingestRepo,
  getRagStatus,
  askRag,
  ragErrorMessage,
} from "../services/rag.js";

const router = Router();

// Ray ke /ingest ko bhejo aur status set karo
async function startIngest(repo) {
  try {
    const r = await ingestRepo(repo);
    repo.status = r.status === "ready" ? "ready" : "indexing";
    repo.error = undefined;
  } catch (err) {
    repo.status = "failed";
    repo.error = ragErrorMessage(err);
  }
  await repo.save();
  return repo;
}

// indexing chal rahi ho to Ray ke /status se sync karo
async function syncStatus(repo) {
  if (repo.status !== "indexing") return repo;
  try {
    const s = await getRagStatus(repo);
    if (s.status) repo.status = s.status;
    repo.error = s.error || undefined;
    repo.files = s.files;
    repo.chunks = s.chunks;
    repo.commitId = s.commit_id;
    await repo.save();
  } catch (err) {
    // Ray ki service down hai to status jaisa tha waisa rehne do
  }
  return repo;
}

// repo add karo (optional "branch" field ke saath)
router.post("/", async (req, res) => {
  try {
    const parsed = parseGithubUrl(req.body.url || "");
    if (!parsed) return res.status(400).json({ error: "Invalid GitHub URL" });

    const requestedBranch = (req.body.branch || "").trim();
    const info = await getRepoInfo(parsed.owner, parsed.repo);
    const branch = requestedBranch || info.default_branch;

    // user ne branch di hai to check karo ki exist karti hai
    if (requestedBranch) {
      try {
        await getBranch(info.owner.login, info.name, branch);
      } catch (err) {
        if (err.response?.status === 404) {
          return res.status(404).json({ error: `Branch "${branch}" nahi mili` });
        }
        throw err;
      }
    }

    // duplicate check: same repo + same branch
    const sameBranch = [{ branch }];
    if (branch === info.default_branch) {
      sameBranch.push({ branch: { $exists: false } }); // purane records
    }
    let repo = await Repository.findOne({
      owner: info.owner.login,
      name: info.name,
      $or: sameBranch,
    });
    if (repo) {
      if (!repo.branch) {
        repo.branch = branch;
        await repo.save();
      }
      if (repo.status === "failed") repo = await startIngest(repo);
      return res.status(200).json(repo);
    }

    repo = await Repository.create({
      url: req.body.url,
      owner: info.owner.login,
      name: info.name,
      defaultBranch: info.default_branch,
      branch,
    });
    repo = await startIngest(repo);
    res.status(201).json(repo);
  } catch (err) {
    if (err.response?.status === 404) {
      return res
        .status(404)
        .json({ error: "Repository not found (galat URL ya private repo)" });
    }
    if (err.response?.status === 403) {
      return res.status(429).json({ error: "GitHub rate limit khatam ho gayi" });
    }
    res.status(err.response?.status || 500).json({ error: err.message });
  }
});

// repo details + status (frontend isko har 3-5 sec me poll karega)
router.get("/:id", async (req, res) => {
  try {
    let repo = await Repository.findById(req.params.id);
    if (!repo) return res.status(404).json({ error: "Not found" });
    repo = await syncStatus(repo);
    res.json(repo);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// refresh / re-sync
router.post("/:id/sync", async (req, res) => {
  try {
    let repo = await Repository.findById(req.params.id);
    if (!repo) return res.status(404).json({ error: "Not found" });
    repo = await startIngest(repo);
    res.json(repo);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// folder structure
router.get("/:id/tree", async (req, res) => {
  try {
    const repo = await Repository.findById(req.params.id);
    if (!repo) return res.status(404).json({ error: "Not found" });
    res.json(
      await getTree(repo.owner, repo.name, repo.branch || repo.defaultBranch)
    );
  } catch (err) {
    res.status(err.response?.status || 500).json({ error: err.message });
  }
});

// file content
router.get("/:id/files", async (req, res) => {
  try {
    const repo = await Repository.findById(req.params.id);
    if (!repo) return res.status(404).json({ error: "Not found" });
    const content = await getFile(
      repo.owner,
      repo.name,
      req.query.path,
      repo.branch || repo.defaultBranch
    );
    res.json({ path: req.query.path, content });
  } catch (err) {
    res.status(err.response?.status || 500).json({ error: err.message });
  }
});

// chat: sawaal bhejo
router.post("/:id/chat", async (req, res) => {
  try {
    const { question } = req.body;
    if (!question) return res.status(400).json({ error: "question is required" });

    let repo = await Repository.findById(req.params.id);
    if (!repo) return res.status(404).json({ error: "Not found" });

    repo = await syncStatus(repo);
    if (repo.status !== "ready") {
      return res.status(409).json({
        error:
          repo.status === "failed"
            ? `Indexing fail ho gayi: ${repo.error || "unknown error"}`
            : "Repository abhi indexing me hai, thodi der baad try karo",
        status: repo.status,
      });
    }

    const result = await askRag(repo, question);

    let chat = await Chat.findOne({ repositoryId: repo._id });
    if (!chat) chat = new Chat({ repositoryId: repo._id, messages: [] });

    chat.messages.push({ role: "user", content: question });
    chat.messages.push({
      role: "assistant",
      content: result.answer,
      sources: result.sources,
    });
    await chat.save();

    res.json({ answer: result.answer, sources: result.sources });
  } catch (err) {
    res.status(err.response?.status || 500).json({ error: ragErrorMessage(err) });
  }
});

// chat history
router.get("/:id/chat", async (req, res) => {
  const chat = await Chat.findOne({ repositoryId: req.params.id });
  res.json(chat ? chat.messages : []);
});

export default router;