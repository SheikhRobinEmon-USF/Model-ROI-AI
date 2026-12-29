# Setup

## Requirements

- Git and Python 3.12 or newer.
- [Ollama](https://ollama.com/download): Windows 10 22H2+, macOS 14+ or Linux. On Linux, run
  `ollama serve` if the service is not running.
- About 20 GB of disk for the three default models. On a 16 GB machine the 20B judge is the largest
  memory user; close other apps if generation is slow.

## Install and start

```bash
git clone https://github.com/SheikhRobinEmon-USF/Model-ROI-AI.git
```

```bash
cd Model-ROI-AI && ollama pull qwen3:4b && ollama pull gemma4:e4b && ollama pull gpt-oss:20b
```

```bash
python3 scripts/start_local.py
```

On Windows use `py -3.12 scripts/start_local.py`. The launcher checks that Ollama is running,
creates `.venv`, installs the package and starts the studio on localhost. Keep the terminal open;
Ctrl+C stops it. To update, stop the launcher, run `git pull --ff-only` and start it again.

| Model | Role |
|---|---|
| `qwen3:4b` | Default candidate |
| `gemma4:e4b` | Default candidate |
| `gpt-oss:20b` | Judge and Results summaries |

To check inference without the studio: `.venv/bin/python -m modelroi.providers.local --model qwen3:4b`.

## Manual install

```bash
python3.12 -m venv .venv && source .venv/bin/activate && pip install -e '.[dev]'
```

```bash
MODELROI_ENABLE_LOCAL=true python -m uvicorn modelroi.api.main:app --port 8598
```

On Windows, call `.venv\Scripts\python.exe` directly instead of activating the environment. The
`/studio` routes respond only when `MODELROI_ENABLE_LOCAL=true` and the request comes from localhost.

## Hosted models

Hosted mode sends prompts to provider APIs instead of Ollama. Use free-tier keys or keys with a
spending cap: the studio has no paid fallback, but a key on a billed account can still incur charges.
Set the keys in the launcher's environment, then start with `--hosted` to skip the Ollama check:

```bash
read -rs "GROQ_API_KEY?Groq key: " && export GROQ_API_KEY && python3 scripts/start_local.py --hosted
```

| Provider | Variable | Model |
|---|---|---|
| Google | `GEMINI_API_KEY` | `gemini-3.5-flash-lite` |
| Groq | `GROQ_API_KEY` | `qwen/qwen3.8-27b`, and the judge `openai/gpt-oss-120b` |
| OpenRouter | `OPENROUTER_API_KEY` | `google/gemma-4-26b-a4b-it:free` |
| Mistral | `MISTRAL_API_KEY` | `mistral-small-latest` |
| Cloudflare | `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` |

Grading in hosted mode needs the Groq key. Providers receive the prompt, any excerpt and that
model's own earlier turns; Groq also receives answers for grading. Keys stay on the server. A
single HTTP 429 with a short `Retry-After` is retried once.

## Adding your own model

Choose **Add model** in Prompt lab or Benchmark:

- **Upload a file**: a `.gguf` file is checked, staged in `~/.modelroi/uploads`, copied into Ollama and
  registered as `modelroi/<name>`. It needs free disk space of about twice the file size while
  copying.
- **Download by name**: an Ollama tag such as `llama3.2:1b`, or `hf.co/user/repo:quantization` for a
  GGUF repository on Hugging Face. Cancelled downloads resume next time.
- **Customize installed**: a new tag from an installed model with your own system instructions.

Existing names are never overwritten. **Your models** in the same dialog lists and removes added
models. Only GGUF text models are supported; convert PyTorch, Transformers or MLX weights first,
for example with llama.cpp's `convert_hf_to_gguf.py`. See the
[Ollama import guide](https://docs.ollama.com/import).

## Conversation context

Follow-ups send each model its own earlier turns, newest first, within a budget:

| Mode | Turns | Characters | Context window |
|---|---|---|---|
| Extended (default) | 12 | 8,000 | 8,192 tokens |
| Standard | 6 | 3,200 | 4,096 tokens |

Set `MODELROI_CHAT_CONTEXT=standard` before starting the launcher for the smaller budget. Hosted
mode offers a longer option of up to 32 turns and 24,000 characters.

## Storage and backup

Runs are stored in `~/.modelroi/runs/history.sqlite3`, or in `MODELROI_HISTORY_DIR` if set,
including any document excerpts you submitted. Older JSON reports in that folder are imported on
first read. To back up, stop the studio and copy the folder.

## Troubleshooting

| Problem | Fix |
|---|---|
| Connection refused | Open Ollama or run `ollama serve`; port 11434 must be free |
| Model not found | `ollama pull <tag>`, then **Refresh model status** |
| Out of memory | Close other apps, use the standard context budget, or a smaller model such as `qwen3:1.7b` |
| Slow answers | CPU-only inference is slow; timings include model loading |

Keep Ollama bound to localhost; its API has no authentication.
