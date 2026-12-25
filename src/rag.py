"""Multi-note temporal hybrid RAG (section-aware chunking + BM25 + recency RRF)."""
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

_SECTION_RE = re.compile(
    r"^(?:Subjective|Objective|Assessment|Plan|Medications|Allergies|Events|History|Labs|Imaging)\s*:",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class NoteChunk:
    chunk_id: str
    note_id: str
    section: str
    text: str
    recorded_at: str
    char_start: int
    char_end: int


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def chunk_notes(notes: list[dict], *, max_chars: int = 450) -> list[NoteChunk]:
    """Split encounter notes into section-aware chunks with provenance offsets."""
    chunks: list[NoteChunk] = []
    for note in notes:
        note_id = note.get("source", "note_unknown")
        raw = note.get("text", "")
        header, _, body = raw.partition("\n\n")
        recorded_at = ""
        for line in header.splitlines():
            if line.lower().startswith("recorded at:"):
                recorded_at = line.split(":", 1)[1].strip()
                break
        body_text = body.strip() or raw.strip()

        current_section = "General"
        buffer: list[str] = []
        buf_start = 0
        cursor = 0
        idx = 1

        def _flush(end_pos: int) -> None:
            nonlocal idx, buffer, buf_start
            joined = "\n".join(buffer).strip()
            if joined:
                chunks.append(
                    NoteChunk(
                        chunk_id=f"{note_id}#c{idx}",
                        note_id=note_id,
                        section=current_section,
                        text=joined,
                        recorded_at=recorded_at,
                        char_start=buf_start,
                        char_end=end_pos,
                    )
                )
                idx += 1
            buffer = []

        for line in body_text.splitlines():
            line_end = cursor + len(line) + 1
            if _SECTION_RE.match(line.strip()) and buffer:
                _flush(cursor)
                current_section = line.split(":", 1)[0].strip().title()
                buf_start = cursor
            buffer.append(line)
            if sum(len(x) + 1 for x in buffer) >= max_chars:
                _flush(line_end)
                buf_start = line_end
            cursor = line_end
        _flush(len(body_text))
    return chunks


def retrieve_relevant_chunks(
    notes: list[dict],
    query: str,
    *,
    top_k: int = 5,
    rrf_k: int = 60,
) -> list[dict]:
    """Rank note chunks using BM25 lexical relevance fused with temporal recency via RRF."""
    chunks = chunk_notes(notes)
    if not chunks:
        return []

    q_terms = _tokens(query)
    doc_tokens = [_tokens(c.text + " " + c.section) for c in chunks]
    avg_dl = sum(len(d) for d in doc_tokens) / max(len(doc_tokens), 1)
    n_docs = len(chunks)
    df: Counter[str] = Counter()
    for toks in doc_tokens:
        df.update(set(toks))

    bm25_scores: list[tuple[int, float]] = []
    k1, b = 1.5, 0.75
    for i, toks in enumerate(doc_tokens):
        tf = Counter(toks)
        dl = len(toks) or 1
        score = 0.0
        for term in q_terms:
            if term not in tf:
                continue
            idf = math.log((n_docs - df[term] + 0.5) / (df[term] + 0.5) + 1.0)
            freq = tf[term]
            score += idf * ((freq * (k1 + 1)) / (freq + k1 * (1 - b + b * dl / avg_dl)))
        bm25_scores.append((i, score))

    bm25_rank = {idx: rank for rank, (idx, _) in enumerate(sorted(bm25_scores, key=lambda x: x[1], reverse=True), 1)}

    def _ts(chunk: NoteChunk) -> float:
        if not chunk.recorded_at:
            return 0.0
        try:
            return datetime.fromisoformat(chunk.recorded_at).timestamp()
        except ValueError:
            return 0.0

    recency_rank = {
        idx: rank
        for rank, idx in enumerate(sorted(range(n_docs), key=lambda i: _ts(chunks[i]), reverse=True), 1)
    }

    fused = []
    for i, chunk in enumerate(chunks):
        rrf_score = (1.0 / (rrf_k + bm25_rank[i])) + (0.6 / (rrf_k + recency_rank[i]))
        fused.append((rrf_score, chunk))

    fused.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "chunk_id": chunk.chunk_id,
            "note_id": chunk.note_id,
            "section": chunk.section,
            "text": chunk.text,
            "recorded_at": chunk.recorded_at,
            "char_start": chunk.char_start,
            "char_end": chunk.char_end,
            "score": round(score, 6),
        }
        for score, chunk in fused[:top_k]
    ]
