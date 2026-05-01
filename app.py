"""Flask web app for the Rewriter."""

from __future__ import annotations

import logging
from dataclasses import asdict
from flask import Flask, Response, jsonify, render_template, request, stream_with_context

import core

logging.basicConfig(
    level=logging.INFO,
    format='[%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # 100MB upload cap


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/models")
def api_models():
    logger.info("GET /api/models - loading available models")
    models = [asdict(m) for m in core.list_models()]
    logger.info(f"Found {len(models)} total models")
    return jsonify({
        "models": models,
        "cloud_status": core.cloud_provider_status(),
    })


@app.route("/api/preview", methods=["POST"])
def api_preview():
    """Show how the input will be chunked, without calling the LLM."""
    data = request.get_json(force=True) or {}
    text = (data.get("text") or "").strip()
    model_id = data.get("model_id") or ""
    preserve = bool(data.get("preserve_quotes"))

    model = core.find_model(model_id)
    if not text:
        logger.warning("Preview request with no text")
        return jsonify({"error": "No text provided"}), 400
    if not model:
        logger.warning(f"Preview request with unknown model: {model_id}")
        return jsonify({"error": f"Unknown model: {model_id}"}), 400

    working = text
    quote_count = 0
    if preserve:
        mask = core.mask_quotes(text)
        working = mask.masked_text
        quote_count = len(mask.quotes)

    budget = core.chunk_budget_chars(model.context)
    chunks = core.chunk_text(working, budget)
    logger.info(f"Preview: {len(text)} chars, {len(chunks)} chunks, model={model.label}, preserve_quotes={preserve}")
    return jsonify({
        "chunk_count": len(chunks),
        "chunk_char_budget": budget,
        "input_chars": len(text),
        "input_tokens_estimate": core.estimate_tokens(text),
        "preserved_quotes": quote_count,
        "model": asdict(model),
    })


def _parse_options(data: dict) -> tuple[core.ModelInfo | None, core.RewriteOptions, str, str | None]:
    text = (data.get("text") or "").strip()
    model_id = data.get("model_id") or ""
    options = core.RewriteOptions(
        target_style=(data.get("target_style") or "").strip(),
        reduce_length=bool(data.get("reduce_length")),
        target_reduction_pct=int(data.get("target_reduction_pct") or 30),
        preserve_quotes=bool(data.get("preserve_quotes")),
    )
    model = core.find_model(model_id)
    error = None
    if not text:
        error = "No text provided"
    elif not model:
        error = f"Unknown model: {model_id}"
    elif not model.is_local and not model.available:
        error = f"{model.label} is unavailable — set the API key (see CLOUD_SETUP.md)."
    return model, options, text, error


@app.route("/api/rewrite", methods=["POST"])
def api_rewrite():
    data = request.get_json(force=True) or {}
    model, options, text, error = _parse_options(data)
    if error:
        logger.warning(f"Rewrite request error: {error}")
        return jsonify({"error": error}), 400

    logger.info(f"Starting rewrite: {len(text)} chars, model={model.label}, reduce_length={options.reduce_length}, preserve_quotes={options.preserve_quotes}")
    try:
        final, results = core.rewrite(text, model, options)
    except core.ProviderError as e:
        logger.error(f"Provider error: {e}")
        return jsonify({"error": str(e)}), 502
    except Exception as e:  # surface anything else cleanly
        logger.error(f"Unexpected error: {e}")
        return jsonify({"error": f"Unexpected error: {e}"}), 500

    logger.info(f"Rewrite complete: {len(final)} chars output, {len(results)} chunks processed")
    return jsonify({
        "rewritten_text": final,
        "chunks": [asdict(r) for r in results],
        "model": asdict(model),
    })


@app.route("/api/rewrite/stream", methods=["POST"])
def api_rewrite_stream():
    """Server-Sent Events: emits a `chunk` event per processed chunk, then `done`."""
    data = request.get_json(force=True) or {}
    model, options, text, error = _parse_options(data)
    if error:
        logger.warning(f"Stream rewrite request error: {error}")
        return jsonify({"error": error}), 400

    logger.info(f"Starting stream rewrite: {len(text)} chars, model={model.label}")

    def generate():
        pieces: list[str] = []
        mask = core.mask_quotes(text) if options.preserve_quotes else None
        working = mask.masked_text if mask else text
        budget = core.chunk_budget_chars(model.context)
        chunks = core.chunk_text(working, budget)
        total = len(chunks)

        logger.info(f"Stream: Processing {total} chunks (budget: {budget} chars/chunk)")
        yield core.sse("start", {
            "total": total,
            "chunk_char_budget": budget,
            "preserved_quotes": len(mask.quotes) if mask else 0,
            "model": asdict(model),
        })

        try:
            for i, chunk in enumerate(chunks):
                logger.info(f"Stream: Processing chunk {i+1}/{total}")
                has_ph = bool(mask and core.QUOTE_PLACEHOLDER_RE.search(chunk))
                prompt = core.build_prompt(
                    chunk=chunk,
                    target_style=options.target_style,
                    reduce_length=options.reduce_length,
                    target_reduction_pct=options.target_reduction_pct,
                    has_placeholders=has_ph,
                    is_continuation=(i > 0),
                )
                rewritten = core.call_model(model, prompt)
                pieces.append(rewritten)
                yield core.sse("chunk", {
                    "index": i,
                    "total": total,
                    "rewritten": rewritten,
                })
        except core.ProviderError as e:
            logger.error(f"Stream provider error: {e}")
            yield core.sse("error", {"message": str(e)})
            return
        except Exception as e:
            logger.error(f"Stream unexpected error: {e}")
            yield core.sse("error", {"message": f"Unexpected error: {e}"})
            return

        final = "\n\n".join(p.strip() for p in pieces if p.strip())
        if mask:
            final = mask.restore(final)
        logger.info(f"Stream complete: {len(final)} chars output")
        yield core.sse("done", {"rewritten_text": final})

    return Response(stream_with_context(generate()), mimetype="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


if __name__ == "__main__":
    port = 5473
    print(f"\n{'=' * 60}")
    print("  Rewriter")
    print(f"{'=' * 60}")
    print(f"  Server running at: http://localhost:{port}")
    print(f"{'=' * 60}\n")
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
