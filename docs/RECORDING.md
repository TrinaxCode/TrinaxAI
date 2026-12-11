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
dependencies or pull models.

| Clip | Captures |
| --- | --- |
| `chat-rag` | A question against the seeded collection, plus its source card |
| `index` | Selecting the demo folder, indexing progress, and the result |
| `agent-approval` | Reading the guide, reviewing and allowing an exact read-only command, and its output |
| `agent-web` | A web search request, approval, and results |
| `pair` | Generating a single-use pairing code on the temporary host |
| `voice-call` | A synthetic microphone utterance, a reply with the speaking indicator, and the transcript |
| `tui` | Full-screen chat, Shift+Tab modes, the slash palette, and a file mention |
| `cli-research` | Depth-one local research |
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

The web demo is disabled by default. Set `TRINAXAI_RECORD_WEB=1` only when
authorized to send its fixed Python documentation query anonymously to
DuckDuckGo. For the call demo, install the voice extras and set
`TRINAXAI_RECORD_STT_MODEL` to a previously downloaded faster-whisper model
directory. The recorder copies the model into scratch and uses macOS `say`
to prepare the microphone input. Playwright video does not capture playback
audio; the call clip uses the visible transcript and speaking indicator.
