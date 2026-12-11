import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";

function Assistant() {
  const navigate = useNavigate();

  const savedRepoId = sessionStorage.getItem("repolens_repo_id");
  const savedRepoUrl = sessionStorage.getItem("repolens_repo_url");

  const [repoFiles, setRepoFiles] = useState([]);
  const [filesLoading, setFilesLoading] = useState(true);
  const [filesError, setFilesError] = useState("");

  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [chatLoading, setChatLoading] = useState(false);
const [chatError, setChatError] = useState("");

  const [selectedFile, setSelectedFile] = useState("");
  const [fileContent, setFileContent] = useState("");
  const [fileLoading, setFileLoading] = useState(false);
  const [fileError, setFileError] = useState("");

  useEffect(() => {
    if (!savedRepoId) return;

    const fetchRepositoryFiles = async () => {
      try {
        const response = await fetch(
          `${import.meta.env.VITE_API_URL}/api/repositories/${savedRepoId}/tree`
        );

        if (!response.ok) {
          throw new Error("Unable to load repository files.");
        }

        const data = await response.json();
        setRepoFiles(data.tree || []);
      } catch (error) {
        setFilesError(error.message);
      } finally {
        setFilesLoading(false);
      }
    };

    fetchRepositoryFiles();
  }, [savedRepoId]);

  useEffect(() => {
    if (!savedRepoId) {
      navigate("/", { replace: true });
    }
  }, [savedRepoId, navigate]);

  const handleFileClick = async (filePath) => {
    try {
      setSelectedFile(filePath);
      setFileLoading(true);
      setFileError("");
      setFileContent("");

      const response = await fetch(
        `${import.meta.env.VITE_API_URL}/api/repositories/${savedRepoId}/files?path=${encodeURIComponent(filePath)}`
      );

      if (!response.ok) {
        throw new Error("Unable to load file content.");
      }

      const data = await response.json();
      setFileContent(data.content || "");
    } catch (error) {
      setFileError(error.message);
    } finally {
      setFileLoading(false);
    }
  };

 
const handleSend = async () => {
  const trimmedQuestion = question.trim();

  if (!trimmedQuestion || chatLoading) return;

  setMessages((prev) => [
    ...prev,
    { role: "user", content: trimmedQuestion },
  ]);

  setQuestion("");
  setChatLoading(true);
  setChatError("");

  try {
    const response = await fetch(
      `${import.meta.env.VITE_API_URL}/api/repositories/${savedRepoId}/chat`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          question: trimmedQuestion,
        }),
      }
    );

    const data = await response.json();

    if (!response.ok) {
      throw new Error(
        data.message || data.error || "Unable to get AI response."
      );
    }

    setMessages((prev) => [
      ...prev,
      {
        role: "assistant",
        content: data.answer || "No answer received from AI.",
      },
    ]);
  } catch (error) {
    setChatError(error.message);
  } finally {
    setChatLoading(false);
  }
};


  return (
    <div className="min-h-screen bg-[#08090e] text-white">

      {/* NAVBAR */}
      <nav className="border-b border-white/10 px-8 py-5">
        <h1 className="text-xl font-bold">
          Repo<span className="text-violet-400">Lens</span>
          <span className="ml-3 text-sm font-normal text-gray-400">
            AI Assistant
          </span>
        </h1>
      </nav>

      <main className="mx-auto max-w-4xl px-6 py-16">

        {/* REPOSITORY READY MESSAGE */}
        <div className="mb-8 rounded-xl border border-green-400/20 bg-green-400/10 px-5 py-4">
          <p className="text-sm font-semibold text-green-300">
            Repository is ready!
          </p>

          <p className="mt-1 text-sm text-gray-300">
            You can now explore your codebase and ask questions using RepoLens AI Assistant.
          </p>

          <p className="mt-2 break-all text-xs text-gray-500">
            {savedRepoUrl}
          </p>
        </div>

        {/* REPOSITORY FILE EXPLORER */}
        <div className="mt-10 rounded-2xl border border-white/10 bg-[#11131c] p-6">

          <div className="mb-6 flex items-center justify-between">
            <div>
              <h2 className="text-xl font-bold">
                <span className="mr-2">📂</span>
                Explore Your Repository
              </h2>

              <p className="mt-1 text-sm text-gray-400">
                Browse your project files and folders.
              </p>
            </div>

            <span className="rounded-lg bg-violet-500/10 px-3 py-2 text-xs text-violet-300">
              {repoFiles.length} Items
            </span>
          </div>

          {filesLoading ? (
            <p className="py-8 text-center text-sm text-gray-400">
              Loading repository files...
            </p>
          ) : filesError ? (
            <p className="py-8 text-center text-sm text-red-400">
              {filesError}
            </p>
          ) : repoFiles.length === 0 ? (
            <p className="py-8 text-center text-sm text-gray-400">
              No repository files found.
            </p>
          ) : (
            <div className="max-h-80 space-y-2 overflow-y-auto">
              {repoFiles.map((file) => {
                const isFolder = file.type === "tree";
                const fileName = file.path.split("/").pop();

                return (
                  <div
                    key={file.path}
                    onClick={() => {
                      if (!isFolder) {
                        handleFileClick(file.path);
                      }
                    }}
                    className={`flex items-center gap-3 rounded-xl border px-4 py-3 transition ${
                      isFolder
                        ? "border-white/5"
                        : "cursor-pointer border-white/5 hover:border-violet-400/30 hover:bg-violet-500/5"
                    } ${
                      selectedFile === file.path
                        ? "border-violet-400/50 bg-violet-500/10"
                        : ""
                    }`}
                  >
                    <span className="text-xl">
                      {isFolder ? "📁" : "📄"}
                    </span>

                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-gray-200">
                        {fileName}
                      </p>

                      <p className="truncate text-xs text-gray-500">
                        {file.path}
                      </p>
                    </div>

                    <span className="ml-auto text-xs text-gray-500">
                      {isFolder ? "Folder" : "File"}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* SELECTED FILE CODE PREVIEW */}
        {selectedFile && (
          <div className="mt-8 overflow-hidden rounded-2xl border border-white/10 bg-[#11131c]">

            <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
              <div className="flex items-center gap-3">
                <span className="text-xl">📄</span>

                <div>
                  <p className="text-sm font-semibold text-white">
                    {selectedFile.split("/").pop()}
                  </p>

                  <p className="text-xs text-gray-500">
                    {selectedFile}
                  </p>
                </div>
              </div>

              <span className="rounded-lg bg-violet-500/10 px-3 py-1 text-xs text-violet-300">
                Code Preview
              </span>
            </div>

            <div className="max-h-[450px] overflow-auto p-5">
              {fileLoading ? (
                <p className="text-sm text-gray-400">
                  Loading file content...
                </p>
              ) : fileError ? (
                <p className="text-sm text-red-400">
                  {fileError}
                </p>
              ) : (
                <pre className="whitespace-pre-wrap break-words text-sm leading-7 text-gray-300">
                  <code>{fileContent || "This file is empty."}</code>
                </pre>
              )}
            </div>

          </div>
        )}

        {/* ASK YOUR CODEBASE */}
        <div className="text-center mt-16">
          <div className="text-4xl">✦</div>

          <h2 className="mt-5 text-3xl font-bold">
            Ask Your Codebase
          </h2>

          <p className="mt-3 text-gray-400">
            Understand your repository with AI-powered code intelligence.
          </p>
        </div>

        
{/* CHAT MESSAGES */}
<div className="mt-12 space-y-6">
  {messages.map((message, index) => (
    <div
      key={index}
      className={`flex ${
        message.role === "user" ? "justify-end" : "justify-start"
      }`}
    >
      <div
        className={`max-w-[85%] rounded-2xl px-5 py-4 ${
          message.role === "user"
            ? "rounded-br-sm bg-violet-600/20"
            : "rounded-bl-sm border border-white/10 bg-[#11131c]"
        }`}
      >
        <p className="text-xs text-violet-300">
          {message.role === "user" ? "YOU" : "REPOLENS AI"}
        </p>

        

{message.role === "assistant" ? (
  <div className="mt-4 space-y-4 text-sm leading-7 text-gray-300">
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        h1: ({ children }) => (
          <h1 className="mb-4 mt-6 text-2xl font-bold text-white">
            {children}
          </h1>
        ),
        h2: ({ children }) => (
          <h2 className="mb-3 mt-6 border-b border-white/10 pb-2 text-xl font-semibold text-white">
            {children}
          </h2>
        ),
        h3: ({ children }) => (
          <h3 className="mb-2 mt-5 text-lg font-semibold text-violet-300">
            {children}
          </h3>
        ),
        p: ({ children }) => (
          <p className="my-3 leading-7 text-gray-300">{children}</p>
        ),
        strong: ({ children }) => (
          <strong className="font-semibold text-white">{children}</strong>
        ),
        ul: ({ children }) => (
          <ul className="my-3 list-disc space-y-2 pl-6">{children}</ul>
        ),
        ol: ({ children }) => (
          <ol className="my-3 list-decimal space-y-2 pl-6">{children}</ol>
        ),
        li: ({ children }) => (
          <li className="pl-1 text-gray-300">{children}</li>
        ),
        blockquote: ({ children }) => (
          <blockquote className="my-4 border-l-2 border-violet-400 bg-violet-500/5 py-2 pl-4 text-gray-300">
            {children}
          </blockquote>
        ),
        a: ({ children, href }) => (
          <a href={href} target="_blank" rel="noreferrer" className="text-violet-400 underline underline-offset-4 hover:text-violet-300">
            {children}
          </a>
        ),
        table: ({ children }) => (
          <div className="my-5 overflow-x-auto rounded-xl border border-white/10">
            <table className="w-full border-collapse text-left text-sm">{children}</table>
          </div>
        ),
        th: ({ children }) => (
          <th className="border-b border-white/10 bg-white/5 px-4 py-3 font-semibold text-white">{children}</th>
        ),
        td: ({ children }) => (
          <td className="border-b border-white/10 px-4 py-3 text-gray-300">{children}</td>
        ),
        pre: ({ children }) => (
          <pre className="my-5 overflow-x-auto rounded-xl border border-white/10 bg-[#090b12] p-5 text-sm leading-6 text-gray-200">{children}</pre>
        ),
        code: ({ children, className }) => (
          <code className={className ? "font-mono text-sm text-violet-200" : "rounded bg-violet-500/10 px-1.5 py-0.5 font-mono text-violet-300"}>
            {children}
          </code>
        ),
        hr: () => <hr className="my-6 border-white/10" />,
      }}
    >
      {message.content}
    </ReactMarkdown>
  </div>
) : (
  <p className="mt-2 whitespace-pre-wrap text-sm leading-7 text-gray-200">
    {message.content}
  </p>
)}

      </div>
    </div>
  ))}

  {chatLoading && (
    <p className="text-sm text-violet-300">
      RepoLens AI is thinking...
    </p>
  )}

  {chatError && (
    <p className="text-sm text-red-400">
      {chatError}
    </p>
  )}
</div>

        {/* CHAT INPUT */}
        <div className="mt-16 rounded-2xl border border-white/10 bg-[#11131c] p-4">
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask anything about your repository..."
            rows={3}
            className="w-full resize-none bg-transparent p-3 text-sm text-white outline-none placeholder:text-gray-500"
          />

          <div className="mt-3 flex items-center justify-between">
            <p className="text-xs text-gray-500">
              Ask questions about your codebase
            </p>

            <button
  onClick={handleSend}
  disabled={chatLoading || !question.trim()}
  className="rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-6 py-3 text-sm font-semibold transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
>
  {chatLoading ? "Thinking..." : "Send ↗"}
</button>
          </div>
        </div>

      </main>
    </div>
  );
}

export default Assistant;
