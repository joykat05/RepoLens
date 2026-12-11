"""Turn raw retrieval hits into the context that is sent to the LLM and shown as sources.

Problem this solves: a big unit (e.g. a long JSX landing-page component) is split into several
overlapping 60-line windows. Those windows used to fill all the top-k slots, so (a) the sources
list showed the same function many times and (b) other files/components never reached the LLM.

What it does:
  1. Groups hits by code unit = (file, kind, name).
  2. Keeps at most `max_units` different units, and at most `per_unit` windows of each unit.
  3. Merges overlapping or touching windows of the same unit into ONE continuous excerpt, so the
     LLM sees the function as a whole and the UI shows one source (e.g. "Landing.jsx 12-140").
"""
from __future__ import annotations

from dataclasses import replace

from .models import RetrievedChunk


def _unit_key(h: RetrievedChunk) -> tuple[str, str, str]:
    c = h.chunk
    return (c.file_path, c.kind, c.name)


def _consistent(h: RetrievedChunk) -> bool:
    c = h.chunk
    return len(c.text.split("\n")) == c.end_line - c.start_line + 1


def _best(values, pick):
    vals = [v for v in values if v is not None]
    return pick(vals) if vals else None


def _join(a: RetrievedChunk, b: RetrievedChunk) -> RetrievedChunk:
    """b starts at or before a.end_line + 1 and a.start_line <= b.start_line."""
    ca, cb = a.chunk, b.chunk
    end = max(ca.end_line, cb.end_line)
    text = ca.text
    if cb.end_line > ca.end_line:
        skip = max(0, ca.end_line - cb.start_line + 1)          # lines already present in a
        text = ca.text + "\n" + "\n".join(cb.text.split("\n")[skip:])
    merged = replace(ca, id=f"{ca.file_path}:{ca.start_line}-{end}:merged", end_line=end, text=text)
    return RetrievedChunk(
        chunk=merged,
        score=max(a.score, b.score),
        dense_rank=_best([a.dense_rank, b.dense_rank], min),
        sparse_rank=_best([a.sparse_rank, b.sparse_rank], min),
        dense_score=_best([a.dense_score, b.dense_score], max),
        sparse_score=_best([a.sparse_score, b.sparse_score], max),
    )


def _merge_group(group: list[RetrievedChunk]) -> list[RetrievedChunk]:
    group = sorted(group, key=lambda h: h.chunk.start_line)
    out: list[RetrievedChunk] = []
    cur: RetrievedChunk | None = None
    for h in group:
        if cur is None:
            cur = h
        elif h.chunk.start_line <= cur.chunk.end_line + 1 and _consistent(cur) and _consistent(h):
            cur = _join(cur, h)
        else:
            out.append(cur)
            cur = h
    if cur is not None:
        out.append(cur)
    return out


def select_context(hits: list[RetrievedChunk], max_units: int, per_unit: int = 8) -> list[RetrievedChunk]:
    """`hits` must be ranked best-first. Returns merged excerpts, best unit first."""
    units: dict[tuple[str, str, str], list[RetrievedChunk]] = {}
    for h in hits:
        k = _unit_key(h)
        if k not in units:
            if len(units) >= max_units:
                continue
            units[k] = []
        if len(units[k]) < per_unit:
            units[k].append(h)
    result: list[RetrievedChunk] = []
    for group in units.values():
        result.extend(_merge_group(group))
    return result