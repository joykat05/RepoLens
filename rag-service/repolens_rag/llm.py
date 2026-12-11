"""LLM backends (synopsis 4.1 step 5).

DummyLLM            - no network. Produces an *extractive* answer straight from the retrieved
                      chunks, with [n] citations. Lets the whole pipeline be demoed/tested.
OpenAICompatibleLLM - any hosted chat-completions endpoint (Groq, OpenRouter, Gemini's OpenAI
                      compatibility layer, OpenAI, ...). Chosen by free-tier availability, as the
                      synopsis says.
"""
from __future__ import annotations

import re
from typing import Protocol

from .config import Config
from .models import RetrievedChunk

SYSTEM_PROMPT = (
    "You are RepoLens, an assistant that answers questions about a software repository. "
    "Answer ONLY from the numbered code/doc excerpts provided. Cite excerpts like [1], [2]. "
    "Reference file paths and function names. If the excerpts do not contain the answer, say so "
    "plainly instead of guessing. If the question is broad and the excerpts cover only part of it, "
    "answer what they show and list which parts are not covered."
)


def build_context(sources: list[RetrievedChunk], max_chars: int = 20000) -> str:
    parts, used = [], 0
    for i, s in enumerate(sources, 1):
        c = s.chunk
        header = f"[{i}] {c.location} ({c.file_type}, {c.kind}{' ' + c.name if c.name else ''})"
        block = f"{header}\n```{c.file_type}\n{c.text}\n```"
        if used + len(block) > max_chars and parts:
            continue          # skip this one, a smaller excerpt further down may still fit
        parts.append(block)
        used += len(block)
    return "\n\n".join(parts)


def build_messages(question: str, sources: list[RetrievedChunk]) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Repository excerpts:\n\n{build_context(sources)}\n\nQuestion: {question}"},
    ]


class LLM(Protocol):
    name: str

    def generate(self, question: str, sources: list[RetrievedChunk]) -> str: ...


_DOC = re.compile(r'"""(.*?)"""|\'\'\'(.*?)\'\'\'', re.S)


def _describe(text: str) -> str:
    """One-line gist of a chunk: docstring/comment first line, else first code line."""
    m = _DOC.search(text)
    if m:
        doc = (m.group(1) or m.group(2)).strip().splitlines()
        if doc:
            return doc[0].strip()
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("#", "//", "*", "/*")) and len(s.strip("#/* ")) > 3:
            return s.strip("#/* ").strip()
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:120]
    return ""


class DummyLLM:
    name = "dummy-extractive"

    def generate(self, question: str, sources: list[RetrievedChunk]) -> str:
        if not sources:
            return ("[dummy LLM] I couldn't find anything in the indexed repository that relates "
                    "to that question.")
        lines = [f"[dummy LLM - no model call] Most relevant places in the repository for: \"{question}\"", ""]
        for i, s in enumerate(sources[:3], 1):
            c = s.chunk
            what = f"`{c.name}`" if c.name else c.kind
            lines.append(f"- [{i}] {what} in `{c.file_path}` (lines {c.start_line}-{c.end_line}): {_describe(c.text)}")
        if len(sources) > 3:
            lines.append("")
            lines.append("Also related: " + ", ".join(f"[{i}] `{s.chunk.file_path}`" for i, s in enumerate(sources[3:], 4)))
        return "\n".join(lines)


class LLMError(Exception):
    """The LLM provider call failed. The message is safe to show to users (API key redacted)."""


class OpenAICompatibleLLM:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 60.0):
        if not (base_url and api_key and model):
            raise RuntimeError(
                "Set REPOLENS_LLM_BASE_URL, REPOLENS_LLM_API_KEY and REPOLENS_LLM_MODEL "
                "(or use REPOLENS_LLM=dummy)."
            )
        self.base_url, self.api_key, self.model, self.timeout = base_url.rstrip("/"), api_key, model, timeout
        self.name = model

    # ---- plumbing ------------------------------------------------------------ #
    def _redact(self, text: str) -> str:
        return text.replace(self.api_key, "***") if self.api_key else text

    def _explain(self, r) -> str:
        """Turn an HTTP error into the provider's own message plus a hint."""
        try:
            body = r.json()
            err = body.get("error", body) if isinstance(body, dict) else body
            msg = err.get("message") if isinstance(err, dict) else str(err)
        except ValueError:
            msg = None
        msg = self._redact((msg or r.text or "").strip())[:300]
        hint = {
            401: "the API key is wrong, expired or has extra spaces/quotes (REPOLENS_LLM_API_KEY)",
            403: "the key is not allowed to use this model or endpoint",
            404: f"model '{self.model}' not found for this key, or the base URL is wrong "
                 f"- run `python -m repolens_rag llm-test` to list the models you can use",
            429: "rate limit or free-tier quota reached - wait a bit and retry",
        }.get(r.status_code, "")
        return f"LLM provider returned HTTP {r.status_code}: {msg}" + (f" [{hint}]" if hint else "")

    def _request(self, method: str, path: str, **kw):
        import httpx
        try:
            r = httpx.request(method, f"{self.base_url}{path}", timeout=self.timeout,
                              headers={"Authorization": f"Bearer {self.api_key}"}, **kw)
        except httpx.HTTPError as e:
            raise LLMError(f"could not reach the LLM provider at {self.base_url} ({type(e).__name__})")
        if r.status_code >= 400:
            raise LLMError(self._explain(r))
        return r

    # ---- API --------------------------------------------------------------------- #
    def chat(self, messages: list[dict]) -> str:
        r = self._request("POST", "/chat/completions",
                          json={"model": self.model, "messages": messages, "temperature": 0.1})
        try:
            return r.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("LLM provider returned an unexpected response format")

    def generate(self, question: str, sources: list[RetrievedChunk]) -> str:
        return self.chat(build_messages(question, sources))

    def list_models(self) -> list[str]:
        r = self._request("GET", "/models")
        try:
            return sorted(m["id"] for m in r.json()["data"])
        except (ValueError, KeyError, TypeError):
            raise LLMError("LLM provider returned an unexpected /models response")


def build_llm(cfg: Config) -> LLM:
    if cfg.llm == "dummy":
        return DummyLLM()
    if cfg.llm == "openai_compatible":
        return OpenAICompatibleLLM(cfg.llm_base_url, cfg.llm_api_key, cfg.llm_model)
    raise ValueError(f"unknown llm {cfg.llm!r} (dummy | openai_compatible)")