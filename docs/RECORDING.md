# Recording product demos

From the repository root, run:

```sh
.venv/bin/python scripts/record/record.py --clip chat-rag --lang en --out docs/assets/media
.venv/bin/python scripts/record/record.py --all --lang es --out docs/assets/media
```

Use Python 3.11+ with the project dependencies, Node with the PWA dependencies
and Playwright Chromium installed, VHS for the terminal clips, and FFmpeg
with H.264 and VP9. For animated WebP, use FFmpeg with `libwebp_anim` or
Pillow with WebP support. Install any dependencies
required by your VHS build, such as `ttyd`, before recording.
Run Ollama at `127.0.0.1:11434` with `qwen3.5:4b` and
`qwen3-embedding:0.6b` already downloaded. The recorder does not install
dependencies or pull Ollama models. The call clip can download its speech
model into scratch, as described below.

| Clip | Captures |
| --- | --- |
| `chat-rag` | A question against the seeded collection, plus its source card |
| `index` | Selecting the demo folder, indexing progress, and the result |
| `agent-approval` | Reading the guide, reviewing and allowing an exact read-only command, and its output |
| `agent-web` | A web search approval, then a page fetch approval. `RECORD_WEB=0` records `web_fetch` of `https://example.com` |
| `pair` | Generating a single-use pairing code on the temporary host |
| `voice-call` | A synthetic microphone utterance, a reply with the speaking indicator, the transcript, and the reply audio when it is captured |
| `tui` | Full-screen agent, a streaming answer, Shift+Tab modes, the slash palette, a file mention, and an approved command |
| `cli-research` | Depth-one local research through its cited answer |
| `cli-agent` | A classic agent turn that edits the demo checklist after approval |
| `cli-doctor` | Doctor and status in the temporary installation, not the installed product |

The browser recording is 1280 × 720. The terminal tapes are in
`scripts/record/tapes/`. Demos use fixed prompts and inputs, but inference
results and timing can vary. Long static pauses are shortened first; if the
video is still long, the entire clip is sped up to fit 30 seconds.
Each successful clip generates H.264 MP4, VP9 WebM, a JPEG poster, and animated
WebP in `<out>/<lang>/`. MP4 and WebM are capped at 4 MB each, WebP at 3 MB.
The manifest is keyed by clip name and then language. Failed attempts leave
previous outputs in place.

Every attempt prints and retains its own `mktemp -d` directory with the source
snapshot, fixture files, storage, logs, and raw media. The recorder starts a
temporary backend and, for PWA clips, a separate gateway; both listen only on
loopback. It does not use or stop the installed TrinaxAI services. If an
attempt fails, check its `backend.log`, `gateway.log`, `pwa-build.log`, and
`failure.png` when present. The command needs permission to bind local ports
and connect to local Ollama. In a batch, failed clips set a nonzero exit code;
a single skipped clip exits with code 77.

The web clip uses the default DuckDuckGo provider and no API key. It shows
the search approval and then a page-fetch approval. Set `RECORD_WEB=0` to
skip the live search and record `web_fetch` of `https://example.com` instead.
If the probe or the live search is blocked, the probe is retried once and
the clip records that same `example.com` fetch. `RECORD_WEB_MODE` is set by
the recorder for one attempt (`search` or `fetch`).

For the call clip, macOS `say` prepares the microphone sample. Set
`RECORD_STT_MODEL` to an existing faster-whisper model directory to copy
that model into scratch. When it is unset, Apple Silicon uses `mlx-whisper`:
the recorder downloads `mlx-community/whisper-small-mlx` into the scratch
directory and points the temporary install at that snapshot. The isolated
home does not read a user Hugging Face cache. When the spoken reply is
captured, the MP4 and WebM include that audio, time-compressed with the
picture. The poster and animated WebP stay silent.

Recorder-only variables use the `RECORD_` prefix. An operator sets
`RECORD_WEB` and `RECORD_STT_MODEL`. The recorder sets `RECORD_WEB_MODE`,
`RECORD_URL`, `RECORD_API`, `RECORD_WORKSPACE`, `RECORD_LANG`,
`RECORD_MODEL`, `RECORD_CLIP`, `RECORD_PROMPT`, `RECORD_FETCH_PROMPT`,
`RECORD_PYTHON_FETCH`, `RECORD_SCRATCH`, `RECORD_MIC`, and
`RECORD_PLAYWRIGHT` for one attempt.
