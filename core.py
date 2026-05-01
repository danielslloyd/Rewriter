"""Core processing for the Rewriter app: chunking, quote masking, and LLM dispatch."""

from __future__ import annotations

import os
import re
import json
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


CHARS_PER_TOKEN = 4  # rough estimate; good enough for chunk sizing
QUOTE_PLACEHOLDER = "⟦Q{n}⟧"  # ⟦Q1⟧ — unlikely to appear in user text
QUOTE_PLACEHOLDER_RE = re.compile(r"⟦Q(\d+)⟧")


# ---------- Token / chunk sizing ----------

def estimate_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


def chunk_budget_chars(context_window: int) -> int:
    """How many input chars one chunk may consume.

    Reserves room for instructions + the model's reply (which can be roughly the
    same length as the input chunk). Floors at 2k chars to keep small models
    moving."""
    usable_tokens = max(1024, context_window - 1024)
    input_tokens = usable_tokens // 2
    return max(2000, input_tokens * CHARS_PER_TOKEN)


def chunk_text(text: str, max_chars: int) -> list[str]:
    """Split text into chunks that respect paragraph and sentence boundaries."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    buf = ""

    def flush():
        nonlocal buf
        if buf.strip():
            chunks.append(buf.strip())
        buf = ""

    paragraphs = re.split(r"\n\s*\n", text)
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        candidate = (buf + "\n\n" + para) if buf else para
        if len(candidate) <= max_chars:
            buf = candidate
            continue

        flush()

        if len(para) <= max_chars:
            buf = para
            continue

        # Paragraph itself is too large — split by sentence.
        sentences = re.split(r"(?<=[.!?])\s+", para)
        for sent in sentences:
            sent = sent.strip()
            if not sent:
                continue
            candidate = (buf + " " + sent) if buf else sent
            if len(candidate) <= max_chars:
                buf = candidate
                continue
            flush()
            if len(sent) <= max_chars:
                buf = sent
            else:
                # Sentence too long — hard split.
                for i in range(0, len(sent), max_chars):
                    chunks.append(sent[i:i + max_chars])
                buf = ""

    flush()
    return chunks


# ---------- Quote masking ----------

# Matches paired straight or curly double quotes. We deliberately ignore single
# quotes — they're indistinguishable from apostrophes in narrative prose.
_QUOTE_PAIR_RE = re.compile(
    r"\"([^\"\n]{2,}?)\""        # "..."
    r"|“([^”\n]{2,}?)”",  # “...”
)


@dataclass
class QuoteMask:
    masked_text: str
    quotes: list[str] = field(default_factory=list)

    def restore(self, text: str) -> str:
        if not self.quotes:
            return text

        def replace(match: re.Match) -> str:
            idx = int(match.group(1))
            if 0 <= idx < len(self.quotes):
                return self.quotes[idx]
            return match.group(0)

        return QUOTE_PLACEHOLDER_RE.sub(replace, text)


def mask_quotes(text: str) -> QuoteMask:
    quotes: list[str] = []

    def replace(match: re.Match) -> str:
        original = match.group(0)
        idx = len(quotes)
        quotes.append(original)
        return QUOTE_PLACEHOLDER.format(n=idx)

    masked = _QUOTE_PAIR_RE.sub(replace, text)
    return QuoteMask(masked_text=masked, quotes=quotes)


# ---------- Prompt assembly ----------

def build_prompt(
    chunk: str,
    target_style: str,
    reduce_length: bool,
    target_reduction_pct: int,
    has_placeholders: bool,
    is_continuation: bool,
) -> str:
    parts: list[str] = []
    parts.append(
        "You are a precise text rewriter. Rewrite the ORIGINAL TEXT below to "
        "match the target voice/style. Output ONLY the rewritten text — no "
        "preamble, headings, commentary, or quotation marks around the result."
    )
    if target_style.strip():
        parts.append(f"\n\nTarget voice / style / reading level:\n{target_style.strip()}")
    else:
        parts.append("\n\nTarget voice / style: keep the existing voice but improve clarity and flow.")

    if reduce_length:
        pct = max(5, min(90, int(target_reduction_pct)))
        parts.append(
            f"\n\nLength: condense the text by approximately {pct}%. Preserve all "
            "facts, names, numbers, and the order of ideas. Cut redundancy, "
            "filler, and digressions."
        )
    else:
        parts.append("\n\nLength: keep the rewritten length comparable to the original.")

    if has_placeholders:
        parts.append(
            "\n\nQUOTE PRESERVATION: The text contains placeholder tokens of the "
            "form ⟦Q0⟧, ⟦Q1⟧, etc. These mark direct "
            "quotations. Keep every placeholder EXACTLY as written, in its "
            "original position. Do not translate, renumber, remove, or wrap "
            "them in quotation marks."
        )

    if is_continuation:
        parts.append(
            "\n\nThis is a continuation of a longer document. Begin directly — "
            "do not add a transitional sentence or recap."
        )

    parts.append("\n\nPreserve paragraph breaks. Do not add a title.")
    parts.append(f"\n\nORIGINAL TEXT:\n---\n{chunk}\n---\n\nREWRITTEN TEXT:")
    return "".join(parts)


# ---------- Model registry & dispatch ----------

@dataclass
class ModelInfo:
    id: str
    label: str        # display name
    provider: str     # ollama | anthropic | openai
    backend_id: str   # id passed to the provider
    context: int
    is_local: bool
    available: bool = True
    note: str = ""


CLOUD_MODELS: list[ModelInfo] = [
    ModelInfo(
        id="anthropic:claude-opus-4-7",
        label="Claude Opus 4.7",
        provider="anthropic",
        backend_id="claude-opus-4-7",
        context=200_000,
        is_local=False,
    ),
    ModelInfo(
        id="anthropic:claude-sonnet-4-6",
        label="Claude Sonnet 4.6",
        provider="anthropic",
        backend_id="claude-sonnet-4-6",
        context=200_000,
        is_local=False,
    ),
    ModelInfo(
        id="anthropic:claude-haiku-4-5",
        label="Claude Haiku 4.5",
        provider="anthropic",
        backend_id="claude-haiku-4-5-20251001",
        context=200_000,
        is_local=False,
    ),
    ModelInfo(
        id="openai:gpt-4o",
        label="GPT-4o",
        provider="openai",
        backend_id="gpt-4o",
        context=128_000,
        is_local=False,
    ),
    ModelInfo(
        id="openai:gpt-4o-mini",
        label="GPT-4o mini",
        provider="openai",
        backend_id="gpt-4o-mini",
        context=128_000,
        is_local=False,
    ),
]


def cloud_provider_status() -> dict[str, bool]:
    return {
        "anthropic": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
    }


def discover_ollama_models(host: str = "http://localhost:11434") -> list[ModelInfo]:
    try:
        resp = requests.get(f"{host}/api/tags", timeout=2)
        resp.raise_for_status()
        raw = resp.json().get("models", [])
    except Exception:
        return []

    out: list[ModelInfo] = []
    for entry in raw:
        name = entry.get("name") or entry.get("model")
        if not name:
            continue
        ctx = _ollama_context_window(entry) or 8192
        out.append(ModelInfo(
            id=f"ollama:{name}",
            label=name,
            provider="ollama",
            backend_id=name,
            context=ctx,
            is_local=True,
        ))
    return out


def _ollama_context_window(entry: dict) -> int | None:
    details = entry.get("details") or {}
    for key in ("context_length", "num_ctx"):
        if key in details and isinstance(details[key], int):
            return details[key]
    return None


def list_models() -> list[ModelInfo]:
    """Build the dropdown — local models first, then cloud, with availability."""
    local = discover_ollama_models()
    status = cloud_provider_status()
    cloud: list[ModelInfo] = []
    for m in CLOUD_MODELS:
        available = status.get(m.provider, False)
        cloud.append(ModelInfo(
            id=m.id,
            label=m.label,
            provider=m.provider,
            backend_id=m.backend_id,
            context=m.context,
            is_local=False,
            available=available,
            note="" if available else "no API key — see CLOUD_SETUP.md",
        ))
    return local + cloud


def find_model(model_id: str) -> ModelInfo | None:
    for m in list_models():
        if m.id == model_id:
            return m
    return None


# ---------- Provider callers ----------

class ProviderError(Exception):
    pass


def call_ollama(
    backend_id: str,
    prompt: str,
    host: str = "http://localhost:11434",
    timeout: int = 300,
) -> str:
    try:
        resp = requests.post(
            f"{host}/api/generate",
            json={
                "model": backend_id,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.7, "top_p": 0.9},
            },
            timeout=timeout,
        )
        resp.raise_for_status()
    except requests.exceptions.Timeout:
        raise ProviderError("Ollama request timed out.")
    except requests.exceptions.RequestException as e:
        raise ProviderError(f"Ollama error: {e}")
    return (resp.json().get("response") or "").strip()


def call_anthropic(backend_id: str, prompt: str, timeout: int = 300) -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise ProviderError("ANTHROPIC_API_KEY is not set. See CLOUD_SETUP.md.")
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": backend_id,
                "max_tokens": 8000,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=timeout,
        )
        resp.raise_for_status()
    except requests.exceptions.Timeout:
        raise ProviderError("Anthropic request timed out.")
    except requests.exceptions.RequestException as e:
        body = getattr(e.response, "text", "") if hasattr(e, "response") else ""
        raise ProviderError(f"Anthropic error: {e}. {body}")
    body = resp.json()
    blocks = body.get("content") or []
    return "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()


def call_openai(backend_id: str, prompt: str, timeout: int = 300) -> str:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise ProviderError("OPENAI_API_KEY is not set. See CLOUD_SETUP.md.")
    try:
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": backend_id,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.7,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
    except requests.exceptions.Timeout:
        raise ProviderError("OpenAI request timed out.")
    except requests.exceptions.RequestException as e:
        body = getattr(e.response, "text", "") if hasattr(e, "response") else ""
        raise ProviderError(f"OpenAI error: {e}. {body}")
    choices = resp.json().get("choices") or []
    if not choices:
        return ""
    return (choices[0].get("message") or {}).get("content", "").strip()


def call_model(model: ModelInfo, prompt: str) -> str:
    if model.provider == "ollama":
        return call_ollama(model.backend_id, prompt)
    if model.provider == "anthropic":
        return call_anthropic(model.backend_id, prompt)
    if model.provider == "openai":
        return call_openai(model.backend_id, prompt)
    raise ProviderError(f"Unknown provider: {model.provider}")


# ---------- Orchestration ----------

@dataclass
class RewriteOptions:
    target_style: str = ""
    reduce_length: bool = False
    target_reduction_pct: int = 30
    preserve_quotes: bool = False


@dataclass
class ChunkResult:
    index: int
    total: int
    original: str
    rewritten: str
    elapsed_s: float


def rewrite(
    text: str,
    model: ModelInfo,
    options: RewriteOptions,
    on_chunk: Callable[[ChunkResult], None] | None = None,
) -> tuple[str, list[ChunkResult]]:
    """Run the full pipeline. Returns (final_text, per_chunk_results)."""
    text = text.strip()
    if not text:
        return "", []

    mask: QuoteMask | None = None
    if options.preserve_quotes:
        mask = mask_quotes(text)
        working = mask.masked_text
    else:
        working = text

    budget = chunk_budget_chars(model.context)
    chunks = chunk_text(working, budget)
    total = len(chunks)
    results: list[ChunkResult] = []
    rewritten_pieces: list[str] = []

    for i, chunk in enumerate(chunks):
        has_placeholders = bool(mask and QUOTE_PLACEHOLDER_RE.search(chunk))
        prompt = build_prompt(
            chunk=chunk,
            target_style=options.target_style,
            reduce_length=options.reduce_length,
            target_reduction_pct=options.target_reduction_pct,
            has_placeholders=has_placeholders,
            is_continuation=(i > 0),
        )
        started = time.time()
        rewritten = call_model(model, prompt)
        elapsed = time.time() - started

        result = ChunkResult(
            index=i,
            total=total,
            original=chunk,
            rewritten=rewritten,
            elapsed_s=round(elapsed, 2),
        )
        results.append(result)
        rewritten_pieces.append(rewritten)
        if on_chunk:
            on_chunk(result)

    final = "\n\n".join(p.strip() for p in rewritten_pieces if p.strip())
    if mask:
        final = mask.restore(final)
    return final, results


# ---------- SSE helper ----------

def sse(event: str, data: dict | str) -> bytes:
    payload = data if isinstance(data, str) else json.dumps(data)
    return f"event: {event}\ndata: {payload}\n\n".encode("utf-8")
