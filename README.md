# Rewriter

A focused web app for rewriting arbitrarily long text in a target voice, style,
or reading level — using either a **local** model (Ollama) or a **cloud** model
(Anthropic / OpenAI). The backend chunks the input automatically so it never
overflows the model's context window, and it can identify and preserve direct
quotations so only the narrative gets rewritten.

## Features

- **Two-pane editor.** Paste or upload a text file of any length on the left;
  the rewritten output streams in on the right, chunk by chunk.
- **Target voice / style / reading level.** A free-form prompt — e.g.
  *"Casual blog tone, 8th-grade reading level, second person."*
- **Optional length reduction.** Toggle on, set a target percentage, and the
  rewrite condenses while preserving facts and order.
- **Optional quote preservation.** When enabled, the app finds direct
  quotations (straight `"…"` and curly `“…”`), masks them with placeholders,
  rewrites only the narrative, then restores the quotes verbatim.
- **One model dropdown.** Local Ollama models and configured cloud models
  appear in the same list, clearly labelled (`Local · Ollama` /
  `Cloud · Anthropic` / `Cloud · OpenAI`). Models without a configured API key
  are visible but disabled.
- **Automatic chunking.** Splits on paragraphs, then sentences, sized to the
  selected model's context window. The UI shows the chunk count before you
  run, and progress per chunk while it runs.

## Quick start

1. Install [Ollama](https://ollama.ai) (optional, for local models) and pull
   any model you like, e.g. `ollama pull llama3.2`.
2. (Optional) Configure cloud API keys — see **[CLOUD_SETUP.md](CLOUD_SETUP.md)**.
3. Launch:

   - **macOS / Linux:** `./launcher.sh`
   - **Windows:** double-click `launcher.bat`
   - **Manual:** `pip install -r requirements.txt && python app.py`

   The app opens at <http://localhost:5473>.

## Using it

1. Paste a document or click **Upload .txt**.
2. Describe the target voice / style / reading level.
3. (Optional) Toggle **Reduce length** and set a percentage.
4. (Optional) Toggle **Preserve quotations** if your text contains direct
   quotes you do not want rewritten.
5. Pick a model from the dropdown.
6. Click **Rewrite**. Output streams in chunk by chunk; **Cancel** stops
   in-flight requests.
7. **Copy** or **Download** the result.

## How quote preservation works

When the toggle is on, the app:

1. Scans the input for paired straight (`"…"`) or curly (`“…”`) double quotes.
2. Replaces each quote with a placeholder (`⟦Q0⟧`, `⟦Q1⟧`, …) before any LLM
   call.
3. Tells the model to keep every placeholder exactly where it is.
4. Restores the original quotes after the rewrite is complete.

Single quotes / apostrophes are deliberately ignored — they are
indistinguishable from possessives in narrative prose. If you need a different
quoting convention preserved, edit `_QUOTE_PAIR_RE` in `core.py`.

## How chunking works

For the chosen model, the app reserves roughly half the context window for
input and the other half for instructions + output. Input is split first on
paragraph breaks, then on sentence breaks, then (only as a last resort) by
hard character count. The chunk count is shown beneath the input pane so you
know what to expect before clicking **Rewrite**.

A 200k-context Claude model typically processes a long document in a single
chunk; an 8k-context local model may take many.

## Configuration

- **Port:** edit the bottom of `app.py` (default `5473`).
- **Model registry:** add cloud models in `CLOUD_MODELS` in `core.py`.
- **Cloud provider keys:** see [CLOUD_SETUP.md](CLOUD_SETUP.md).

## Project layout

```
Rewriter/
├── app.py                # Flask routes (thin)
├── core.py               # Chunking, quote masking, model registry, providers
├── templates/
│   └── index.html        # UI
├── static/
│   ├── css/style.css
│   └── js/app.js
├── launcher.py / .sh / .bat
├── requirements.txt
├── CLOUD_SETUP.md        # Cloud API key setup walkthrough
├── example_input.txt
└── README.md
```

## API

### `GET /api/models`

```json
{
  "models": [
    {"id": "ollama:llama3.2", "label": "llama3.2", "provider": "ollama",
     "is_local": true, "available": true, "context": 8192, "note": ""},
    {"id": "anthropic:claude-haiku-4-5", "label": "Claude Haiku 4.5",
     "provider": "anthropic", "is_local": false, "available": false,
     "context": 200000, "note": "no API key — see CLOUD_SETUP.md"}
  ],
  "cloud_status": {"anthropic": false, "openai": false}
}
```

### `POST /api/preview`

Reports the chunk count and budget without calling any model.

```json
{ "text": "...", "model_id": "ollama:llama3.2", "preserve_quotes": true }
```

### `POST /api/rewrite`

Synchronous rewrite. Returns the full rewritten text.

```json
{
  "text": "...",
  "target_style": "Casual blog tone, 8th-grade reading level.",
  "reduce_length": true,
  "target_reduction_pct": 30,
  "preserve_quotes": true,
  "model_id": "anthropic:claude-haiku-4-5"
}
```

### `POST /api/rewrite/stream`

Same payload, but streams Server-Sent Events: `start`, repeated `chunk`,
then either `done` or `error`. The UI uses this endpoint by default.

## Troubleshooting

- **Ollama not detected.** Run `ollama serve` (or open the Ollama desktop app)
  and refresh the page.
- **Cloud model disabled.** No API key for that provider — see
  [CLOUD_SETUP.md](CLOUD_SETUP.md).
- **Chunk timing out on a local model.** Try a smaller model, or shorten the
  input — the UI shows token estimate and chunk count beneath the input.
- **Placeholders leaked into the output.** Some smaller models occasionally
  drop `⟦Qn⟧` markers under heavy rewriting. Switch to a stronger model or
  turn off quote preservation.
