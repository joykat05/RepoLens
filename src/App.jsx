import { useNavigate } from "react-router-dom";
import { useState } from "react";

const features = [
  {
    number: "01",
    icon: "⌘",
    title: "Architecture Intelligence",
    description:
      "Explore your repository structure, modules, dependencies and understand how everything connects.",
    tag: "STRUCTURE ANALYSIS",
  },
  {
    number: "02",
    icon: "✳",
    title: "Ask Your Codebase",
    description:
      "Ask questions in natural language and get contextual explanations from your codebase.",
    tag: "RAG-POWERED SEARCH",
  },
  {
    number: "03",
    icon: "⌁",
    title: "Impact Explorer",
    description:
      "Understand which files, functions and modules could be affected by a code change.",
    tag: "CHANGE INTELLIGENCE",
  },
  {
    number: "04",
    icon: "◈",
    title: "Code Health Insights",
    description:
      "Explore code complexity, documentation gaps and potential vulnerabilities.",
    tag: "CODE QUALITY",
  },
];

function App() {
  const [repoUrl, setRepoUrl] = useState("");
const [message, setMessage] = useState("");
const [isLoading, setIsLoading] = useState(false);
const [repoId, setRepoId] = useState("");
const [repoTree, setRepoTree] = useState([]);
const [selectedFile, setSelectedFile] = useState("");
const [fileContent, setFileContent] = useState("");
const [isRepoReady, setIsRepoReady] = useState(false);
const navigate = useNavigate();
 
const handleAnalyze = async (e) => {
  e.preventDefault();

  if (!repoUrl.trim()) {
    setMessage("Please enter a GitHub repository URL.");
    return;
  }

  if (!/^https:\/\/github\.com\/[^/]+\/[^/]+\/?$/.test(repoUrl.trim())) {
    setMessage("Please enter a valid public GitHub repository URL.");
    return;
  }

  setIsLoading(true);
setIsRepoReady(false);
setMessage("");

  try {
    const API_URL = import.meta.env.VITE_API_URL;

    if (!API_URL) {
      throw new Error("Backend URL is not configured. Check your .env file.");
    }

    const response = await fetch(`${API_URL}/api/repositories`, {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    url: repoUrl.trim(),
  }),
});

    const data = await response.json();

    if (!response.ok) {
      throw new Error(data.error || "Repository submission failed.");
    }

    if (!data._id) {
      throw new Error("Backend did not return a repository ID.");
    }
setRepoId(data._id);

let currentStatus = data.status;
setMessage(`Repository submitted! Status: ${currentStatus}`);

for (let attempt = 0; attempt < 60; attempt++) {
  if (currentStatus === "ready" || currentStatus === "failed") {
    break;
  }

  await new Promise((resolve) => setTimeout(resolve, 4000));

  const statusResponse = await fetch(
    `${API_URL}/api/repositories/${data._id}`
  );

  if (!statusResponse.ok) {
    throw new Error("Unable to check repository status.");
  }

  const statusData = await statusResponse.json();
  currentStatus = statusData.status;

  setMessage(`Repository indexing status: ${currentStatus}`);
}

if (currentStatus === "ready") {
  setMessage("Repository is ready! Loading repository files...");

  const treeResponse = await fetch(
    `${API_URL}/api/repositories/${data._id}/tree`
  );

  if (!treeResponse.ok) {
    throw new Error("Unable to load repository files.");
  }

  const treeData = await treeResponse.json();

  setRepoTree(treeData.tree || []);
setIsRepoReady(true);

// Save repository details for the Assistant page
sessionStorage.setItem("repolens_repo_id", data._id);
sessionStorage.setItem("repolens_repo_url", repoUrl.trim());

// Open AI Assistant automatically
navigate("/assistant");
} else if (currentStatus === "failed") {
  setMessage("Repository indexing failed. Please try again.");
} else {
  setMessage("Repository is still processing. Please check again later.");
}
  } catch (error) {
    setMessage(error.message || "Something went wrong.");
  } finally {
    setIsLoading(false);
  }
};


const handleFileClick = async (filePath) => {
  try {
    const API_URL = import.meta.env.VITE_API_URL;

    setSelectedFile(filePath);
    setFileContent("");

    const response = await fetch(
      `${API_URL}/api/repositories/${repoId}/files?path=${encodeURIComponent(filePath)}`
    );

    const data = await response.json();

    if (!response.ok) {
      throw new Error(data.error || "Unable to load file content.");
    }

    setFileContent(data.content || "This file is empty.");
  } catch (error) {
    setFileContent(error.message || "Failed to load file.");
  }
};

  return (
    <div className="min-h-screen overflow-hidden bg-[#08090e] text-white">
      {/* NAVBAR */}
      <nav className="relative z-20 border-b border-white/[0.07]">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-5">
          <a href="#" className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-blue-600 text-xl font-black shadow-lg shadow-violet-500/20">
              R
            </div>
            <span className="text-xl font-bold tracking-tight">
              Repo<span className="text-violet-400">Lens</span>
            </span>
          </a>

          <div className="hidden items-center gap-9 text-sm text-gray-400 md:flex">
            <a href="#features" className="transition hover:text-white">
              Features
            </a>
            <a href="#how-it-works" className="transition hover:text-white">
              How it works
            </a>
            <a href="https://github.com" target="_blank" rel="noreferrer"
              className="transition hover:text-white">
              GitHub ↗
            </a>
          </div>

          
<div className="flex items-center gap-3">
  {isRepoReady && (
  <a
    href="/assistant"
    className="rounded-lg bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-sm font-medium transition hover:opacity-90"
  >
    AI Assistant ↗
  </a>
)}

  <a
    href="#analyze"
    className="rounded-lg border border-white/15 px-5 py-2.5 text-sm font-medium transition hover:border-violet-400 hover:bg-violet-500/10"
  >
    Get Started <span className="ml-1">↗</span>
  </a>
</div>

        </div>
      </nav>

      {/* HERO */}
      <main>
        <section className="relative px-6 pb-24 pt-24 md:pb-32 md:pt-32">
          <div className="pointer-events-none absolute left-1/2 top-0 h-[550px] w-[850px] -translate-x-1/2 rounded-full bg-violet-600/[0.12] blur-[150px]" />

          <div className="relative mx-auto max-w-5xl text-center">
            <div className="mb-8 inline-flex items-center gap-2 rounded-full border border-violet-400/20 bg-violet-400/[0.07] px-4 py-2 text-xs font-medium tracking-wide text-violet-300">
              <span className="h-2 w-2 animate-pulse rounded-full bg-violet-400" />
              INTELLIGENCE FOR YOUR CODEBASE
              <span className="text-violet-400">✦</span>
            </div>

            <h1 className="text-5xl font-bold leading-[1.12] tracking-tight sm:text-6xl md:text-7xl">
              Your Codebase.
              <br />
              <span className="bg-gradient-to-r from-violet-400 via-indigo-400 to-blue-400 bg-clip-text text-transparent">
                Finally Understood.
              </span>
            </h1>

            <p className="mx-auto mt-7 max-w-2xl text-base leading-8 text-gray-400 md:text-lg">
              Stop digging through thousands of files. RepoLens uses
              AI-powered repository intelligence to explain architecture,
              answer code questions and uncover hidden connections.
            </p>

            {/* REPOSITORY INPUT */}
            <div id="analyze" className="mx-auto mt-12 max-w-2xl">
              <form
                onSubmit={handleAnalyze}
                className="flex flex-col gap-3 rounded-2xl border border-white/10 bg-[#11131c] p-3 shadow-2xl shadow-violet-950/30 sm:flex-row"
              >
                <div className="flex min-w-0 flex-1 items-center gap-3 px-3">
                  <span className="text-xl text-gray-500">⌘</span>
                  <input
                    type="url"
                    value={repoUrl}
                    onChange={(e) => {
                      setRepoUrl(e.target.value);
                      setMessage("");
                    }}
                    placeholder="https://github.com/username/repository"
                    className="w-full bg-transparent py-3 text-sm text-white outline-none placeholder:text-gray-600"
                    aria-label="GitHub repository URL"
                  />
                </div>

                <button
  type="submit"
  disabled={isLoading}
  className="rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-7 py-4 text-sm font-semibold shadow-lg shadow-violet-600/20 transition hover:scale-[1.02] hover:from-violet-500 hover:to-blue-500 disabled:cursor-not-allowed disabled:opacity-60"
>
  {isLoading ? "Analyzing..." : "Analyze Repository"}
  <span className="ml-2">→</span>
</button>
              </form>

              {message && (
                <p className="mt-4 text-sm text-violet-300" role="status">
                  {message}
                </p>
              )}

              <p className="mt-4 text-xs text-gray-600">
                <span className="mr-2">✦</span>
                Built for developers, researchers and engineering teams.
              </p>
                        </div>

            
            {/* REPOSITORY FILE EXPLORER */}
            {repoTree.length > 0 && (
              <div className="mx-auto mt-12 max-w-4xl rounded-2xl border border-white/10 bg-[#10121a] p-6 text-left">
                <div className="mb-5 flex items-center justify-between">
                  <h2 className="text-xl font-semibold">
                    Repository Files
                  </h2>
                  <span className="text-xs text-violet-400">
                    {repoTree.length} items
                  </span>
                </div>

                <div className="space-y-2">
                  {repoTree.map((item) => (
                    <div
                      key={item.path}
                      onClick={() => {
                      if (item.type === "blob") {
                        handleFileClick(item.path);
                      }
                    }}
                      className={`flex items-center gap-3 rounded-lg border border-white/[0.06] bg-white/[0.02] px-4 py-3 ${
                        item.type === "blob"
                          ? "cursor-pointer transition hover:border-violet-400/40 hover:bg-violet-500/10"
                          : ""
                      }`}
                    >
                      <span className="text-violet-400">
                        {item.type === "tree" ? "📁" : "📄"}
                      </span>
                      <span className="text-sm text-gray-300">
                        {item.path}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

{/* FILE CONTENT VIEWER */}
{selectedFile && (
  <div className="mx-auto mt-6 max-w-4xl overflow-hidden rounded-2xl border border-violet-400/20 bg-[#10121a] text-left">
    <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
      <h3 className="text-sm font-semibold text-violet-300">
        {selectedFile}
      </h3>
      <span className="text-xs text-gray-500">
        FILE CONTENT
      </span>
    </div>

    <pre className="max-h-[500px] overflow-auto p-5 text-sm leading-7 text-gray-300">
      <code>
        {fileContent || "Loading file content..."}
      </code>
    </pre>
  </div>
)}


            {/* DASHBOARD PREVIEW */}
            <div className="mx-auto mt-24 max-w-4xl text-left">
              <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#10121a] shadow-2xl shadow-violet-950/20">
                <div className="flex items-center justify-between border-b border-white/[0.07] px-5 py-4">
                  <div className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full bg-red-400" />
                    <span className="h-2.5 w-2.5 rounded-full bg-yellow-400" />
                    <span className="h-2.5 w-2.5 rounded-full bg-green-400" />
                  </div>
                  <span className="text-xs text-gray-500">
                    REPOLENS / REPOSITORY OVERVIEW
                  </span>
                  <span className="text-xs text-violet-400">PREVIEW</span>
                </div>

                <div className="grid gap-6 p-6 md:grid-cols-[1fr_1fr] md:p-9">
                  <div>
                    <p className="text-xs tracking-widest text-gray-500">
                      REPOSITORY INSIGHTS
                    </p>
                    <h3 className="mt-3 text-2xl font-semibold">
                      Understand the bigger picture.
                    </h3>
                    <p className="mt-3 text-sm leading-7 text-gray-500">
                      A unified view of your codebase, designed to make
                      complex projects easier to explore.
                    </p>

                    <div className="mt-7 space-y-4">
                      {[
                        ["Architecture", "Explore modules"],
                        ["Code Intelligence", "Understand functions"],
                        ["Semantic Search", "Find relevant code"],
                      ].map(([name, detail]) => (
                        <div
                          key={name}
                          className="flex items-center justify-between rounded-lg border border-white/[0.06] bg-white/[0.02] p-3"
                        >
                          <span className="text-sm text-gray-300">{name}</span>
                          <span className="text-xs text-violet-400">
                            {detail} ↗
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="flex flex-col justify-center rounded-xl border border-violet-400/10 bg-gradient-to-br from-violet-500/[0.08] to-blue-500/[0.04] p-6">
                    <div className="mb-5 flex items-center justify-between">
                      <span className="text-sm font-medium text-gray-300">
                        AI Code Assistant
                      </span>
                      <span className="rounded-full bg-green-400/10 px-3 py-1 text-xs text-green-400">
                        CONCEPT
                      </span>
                    </div>

                    <div className="rounded-lg border border-white/10 bg-[#0b0d14] p-4">
                      <p className="text-xs text-gray-500">YOUR QUESTION</p>
                      <p className="mt-2 text-sm text-gray-300">
                        How does authentication work in this project?
                      </p>
                    </div>

                    <div className="mt-4 rounded-lg border border-violet-400/10 bg-violet-500/[0.06] p-4">
                      <div className="flex items-center gap-2 text-xs text-violet-300">
                        <span>✦</span> REPOLENS AI
                      </div>
                      <p className="mt-3 text-sm leading-6 text-gray-400">
                        Get contextual answers with relevant code references,
                        file relationships and explanations.
                      </p>
                    </div>
                  </div>
                </div>
              </div>

              <p className="mt-4 text-center text-xs text-gray-600">
                Product interface concept · Illustrative preview
              </p>
            </div>
          </div>
        </section>

        {/* FEATURES */}
        <section id="features" className="border-t border-white/[0.06] bg-[#0b0c13] px-6 py-24">
          <div className="mx-auto max-w-7xl">
            <div className="max-w-2xl">
              <p className="text-xs font-semibold tracking-[0.25em] text-violet-400">
                WHAT MAKES REPOLENS DIFFERENT
              </p>
              <h2 className="mt-5 text-3xl font-bold tracking-tight md:text-5xl">
                More than a code search tool.
                <span className="text-gray-500"> A smarter way to understand software.</span>
              </h2>
              <p className="mt-5 leading-7 text-gray-500">
                From understanding unfamiliar repositories to exploring
                complex code relationships, everything starts with clarity.
              </p>
            </div>

            <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
              {features.map((feature) => (
                <div
                  key={feature.number}
                  className="group rounded-2xl border border-white/[0.07] bg-[#10121a] p-7 transition duration-300 hover:-translate-y-1 hover:border-violet-400/40 hover:bg-[#141522]"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-3xl text-violet-400">
                      {feature.icon}
                    </span>
                    <span className="text-xs text-gray-600">
                      {feature.number}
                    </span>
                  </div>

                  <p className="mt-9 text-[10px] font-semibold tracking-widest text-violet-400">
                    {feature.tag}
                  </p>
                  <h3 className="mt-3 text-lg font-semibold">
                    {feature.title}
                  </h3>
                  <p className="mt-3 text-sm leading-7 text-gray-500">
                    {feature.description}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* HOW IT WORKS */}
        <section id="how-it-works" className="px-6 py-24">
          <div className="mx-auto max-w-7xl">
            <div className="text-center">
              <p className="text-xs font-semibold tracking-[0.25em] text-violet-400">
                SIMPLE WORKFLOW
              </p>
              <h2 className="mt-5 text-3xl font-bold md:text-4xl">
                From repository to understanding.
              </h2>
            </div>

            <div className="mt-16 grid gap-10 md:grid-cols-3">
              {[
                ["01", "Connect", "Paste your GitHub repository URL."],
                ["02", "Analyze", "Explore code structure and relationships using AI."],
                ["03", "Understand", "Ask questions and discover insights from your code."],
              ].map(([number, title, description]) => (
                <div key={number} className="relative text-center">
                  <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-violet-400/20 bg-violet-500/10 text-lg font-bold text-violet-300">
                    {number}
                  </div>
                  <h3 className="mt-6 text-xl font-semibold">{title}</h3>
                  <p className="mx-auto mt-3 max-w-xs text-sm leading-7 text-gray-500">
                    {description}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>
      </main>

      {/* FOOTER */}
      <footer className="border-t border-white/[0.07] px-6 py-8">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-4 text-sm text-gray-500 md:flex-row">
          <p>
            <span className="font-semibold text-white">RepoLens</span>
            <span className="mx-2">·</span>
            See beyond the code.
          </p>
          <p>Built for developers, by developers. © 2026 RepoLens</p>
        </div>
      </footer>
    </div>
  );
}

export default App;
