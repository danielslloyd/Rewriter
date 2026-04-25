# Cloud Model Setup

The Rewriter ships with built-in support for two cloud providers: **Anthropic
(Claude)** and **OpenAI (GPT)**. Cloud models stay greyed out in the dropdown
until the matching API key is on the environment.

You only need to set up the providers you actually want to use. Local Ollama
models keep working with no setup at all.

---

## 1. Pick a provider (or both)

| Provider | Models | Where to sign up | Pricing notes |
| --- | --- | --- | --- |
| Anthropic | Claude Opus 4.7, Sonnet 4.6, Haiku 4.5 | <https://console.anthropic.com/> | Pay-as-you-go after a small free credit. Haiku is cheapest, Opus is most expensive. |
| OpenAI | GPT-4o, GPT-4o mini | <https://platform.openai.com/> | Pay-as-you-go. `gpt-4o-mini` is the cheap default; `gpt-4o` costs more. |

Both work fine for rewriting; pick whichever you already have an account with.

---

## 2. Generate an API key

### Anthropic

1. Go to <https://console.anthropic.com/>.
2. Sign in (or create an account and verify your email/phone).
3. Add a payment method under **Plans & Billing**. New accounts usually get
   a small free credit, but a card on file is required to use the API.
4. Open **API Keys** in the sidebar.
5. Click **Create Key**, give it a name like `rewriter-local`, and copy the
   value. It starts with `sk-ant-…`. **Anthropic only shows the key once** —
   if you lose it, just make a new one.

### OpenAI

1. Go to <https://platform.openai.com/>.
2. Sign in (or create an account and verify your email/phone).
3. Add a payment method under **Settings → Billing** and load some credit
   (e.g. $5).
4. Open **API Keys** under **Settings → API Keys** (or
   <https://platform.openai.com/api-keys>).
5. Click **Create new secret key**, give it a name, and copy the value. It
   starts with `sk-…`. **OpenAI only shows the key once.**

> **Treat keys like passwords.** Anyone with the key can spend your money. Do
> not paste them into chats, screenshots, or commits.

---

## 3. Make the keys visible to the app

The Rewriter reads two environment variables:

- `ANTHROPIC_API_KEY`
- `OPENAI_API_KEY`

You can set them per-shell, system-wide, or via a `.env` file in the project
folder. Pick whichever is most convenient. **A `.env` file is the easiest
option** and is already covered by `.gitignore`.

### Option A — `.env` file (recommended)

1. In the project root (next to `app.py`), create a file named `.env`:

   ```
   ANTHROPIC_API_KEY=sk-ant-your-real-key-here
   OPENAI_API_KEY=sk-your-real-key-here
   ```

2. Install the optional dependency once:

   ```bash
   pip install python-dotenv
   ```

   (It is also listed in `requirements.txt`, so the launcher installs it for
   you.)

3. Restart the app. On startup, `core.py` calls `load_dotenv()` and the keys
   are picked up automatically.

Only include the lines for providers you actually have keys for. Missing
providers stay disabled in the dropdown.

### Option B — set in the current shell (one session)

**macOS / Linux (bash, zsh):**

```bash
export ANTHROPIC_API_KEY="sk-ant-your-real-key-here"
export OPENAI_API_KEY="sk-your-real-key-here"
python launcher.py
```

The variables disappear when you close the terminal.

**Windows PowerShell:**

```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-your-real-key-here"
$env:OPENAI_API_KEY    = "sk-your-real-key-here"
python launcher.py
```

**Windows cmd.exe:**

```cmd
set ANTHROPIC_API_KEY=sk-ant-your-real-key-here
set OPENAI_API_KEY=sk-your-real-key-here
python launcher.py
```

### Option C — persist system-wide

**macOS / Linux** — append to `~/.zshrc` or `~/.bashrc`:

```bash
export ANTHROPIC_API_KEY="sk-ant-your-real-key-here"
export OPENAI_API_KEY="sk-your-real-key-here"
```

Then `source ~/.zshrc` (or open a new terminal).

**Windows** — open **Settings → System → About → Advanced system settings →
Environment Variables**, and add `ANTHROPIC_API_KEY` and `OPENAI_API_KEY`
under **User variables**. New terminals will inherit them.

---

## 4. Verify

1. Start the app: `python launcher.py`.
2. The status line in the header should report the providers it found, e.g.

   > `2 local models, 1/2 cloud providers configured`

3. Open the **Model** dropdown. Cloud models for any configured provider are
   selectable. Unconfigured providers show `(no API key)` next to each model
   and stay disabled.
4. Pick a cloud model and click **Rewrite** on a short paragraph. If the call
   fails, the error from the provider is shown verbatim — read it carefully
   (most often: missing payment method, key revoked, or wrong key copied).

---

## 5. Adding more providers

The model registry lives in `core.py` under `CLOUD_MODELS`. To add a new
provider:

1. Add `ModelInfo` entries for each model, with the provider name (e.g.
   `"groq"`), the exact backend ID the provider expects, and a context window.
2. Add a `call_<provider>(...)` function modeled after `call_anthropic` /
   `call_openai`.
3. Wire it into `call_model()` and add the env-var name to
   `cloud_provider_status()`.
4. Document the new env var here.

---

## Cost & rate-limit tips

- The app processes long inputs in chunks. Each chunk is a separate API call,
  so a 50k-character document on a 200k-context model still makes 1 call, but
  on an 8k-context local model it might make 8+ calls. Keep an eye on the
  **chunks** label below the input pane.
- Cloud providers bill on input + output tokens. Reducing length cuts the
  output bill; preserving quotations does not change billing meaningfully.
- For drafting/iterating, prefer cheaper models (Haiku, GPT-4o mini). For a
  final pass, swap to the larger model.
