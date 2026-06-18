# VoiceRecorder Pro

Windows voice recorder with silence detection, Whisper transcription, live
streaming transcription, and a Telegram bot. Records audio from the microphone,
transcribes speech to text, and integrates into the Windows Explorer context
menu for right-click transcription of audio and video files.

## Features

- **Recording** — start/pause/stop via GUI or global hotkeys
- **Silence detection** — auto-pause on prolonged silence (configurable 1–30 s)
- **Whisper transcription** — audio & video to text (RU by default, any language)
- **Live transcription** — real-time streaming text as you speak (faster-whisper + VAD)
- **Long-file chunking** — splits media with ffmpeg, chains context between chunks
- **Hallucination trimming** — detects and cuts repetitive Whisper tails
- **Queue dispatcher** — right-click several files; they are transcribed in order
- **Context menu** — "Transcribe" for WAV/MP3/M4A/OGG and video files
- **Telegram bot** — send a voice/video message, get the transcript back
- **Go CLI** — headless record/play/transcribe with checkpointed resume
- **Fast startup** — heavy AI modules load lazily; record button appears instantly

## Hotkeys

### Global (work anywhere in Windows)

| Hotkey | Action |
|---|---|
| `Ctrl+Alt+R` | Start recording |
| `Ctrl+Alt+P` | Pause / Resume recording |
| `Ctrl+Alt+S` | Stop recording and save |
| `Ctrl+Alt+L` | Open Live Transcription window |

### In the Live Transcription window

| Key | Action |
|---|---|
| `Esc` (while recording) | Stop recording, move focus to **Copy** button |
| `Esc` (after stopped) | Close the window |
| `Enter` (on Copy button) | Copy text to clipboard |

### In the Go CLI TUI

| Key | Action |
|---|---|
| `Enter` (empty file path) | Open Windows file picker |
| `Enter` (during record) | Stop recording |

## Supported formats

`WAV MP3 M4A FLAC OGG OPUS AAC MP4 MOV M4V MKV WEBM AVI`

## Requirements

- Windows 10/11
- Python 3.10+ (3.13 tested)
- `ffmpeg`, `ffprobe` in `PATH` (required for chunking and video)
- Optional: NVIDIA GPU + CUDA for faster transcription (auto-detected)

## Installation

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

For the Telegram bot:

```powershell
pip install -r tg_transcribe_bot\requirements.txt
copy tg_transcribe_bot\.env.example tg_transcribe_bot\.env
# edit .env and set TELEGRAM_TOKEN
```

## User guide

### 1. Record audio

1. Launch the app: `python "voiceRecorder_DS диктофон.py"`
2. Press `Ctrl+Alt+R` (or click the red record button).
3. Speak. The status indicator turns red while recording.
4. Press `Ctrl+Alt+P` to pause, again to resume.
5. Press `Ctrl+Alt+S` to stop. The file is saved as
   `recording_YYYYMMDD_HHMMSS_WindowTitle.wav`.

**Silence detection:** If enabled, recording auto-pauses after the configured
silence limit (default 3 s). Adjust the threshold and duration in the settings
panel.

### 2. Transcribe a recording or file

1. Click **Transcribe** in the GUI, or press the transcribe button.
2. Choose the last recording, or click **Select file** to pick any audio/video.
3. Select model (`tiny` fastest, `large` most accurate), language, and options.
4. The transcript appears in the text panel and saves to `<filename>.txt`.

**Long files:** Audio longer than the chunk threshold is split into segments.
Context is chained between chunks via `initial_prompt` to reduce drift.

### 3. Live transcription (streaming)

1. Press `Ctrl+Alt+L` or click **Live Transcription**.
2. The window opens and starts recording immediately (after model loads).
3. Text streams in as you speak — segments are transcribed every ~10 seconds
   with VAD silence filtering.
4. Press `Esc` to stop. Focus moves to the **Copy** button.
5. Press `Enter` to copy, or click **Save .txt**.

This mode uses `faster-whisper` with Silero VAD for real-time results. The
model loads once and stays resident for the session.

### 4. Right-click context menu transcription

1. Merge `add_audio_menu.reg` (double-click or `reg import`).
2. Right-click any `.wav`, `.m4a`, `.mp3`, `.ogg`, `.mp4`, `.mov`, `.mkv`,
   `.webm`, `.avi`, `.m4v` file in Explorer.
3. Select **Transcribe (recognize text)**.
4. A console window opens, transcribes the file, and saves `<filename>.txt`.

**Queue:** If you right-click multiple files, they are serialized — only one
Whisper model runs at a time. Files wait in `transcribe_queue.json`.

### 5. Go CLI

```powershell
.\run_voicerecorder_cli.cmd                  # TUI menu
.\voicerecorder_cli.exe devices              # list microphones
.\voicerecorder_cli.exe record -out note.wav # record until Enter
.\voicerecorder_cli.exe transcribe -file note.wav -resume
```

See [README_VoiceRecorder_Go.md](README_VoiceRecorder_Go.md) for full reference.

### 6. Telegram bot

```powershell
python tg_transcribe_bot\bot.py
```

Send a voice or video message to your bot — it replies with the transcript.
Per-user model/language settings via `/settings`.

## Standalone transcription

```powershell
python transcribe.py path\to\audio_or_video.mp4
python transcribe.py file.mp3 --model large-v3 --language ru --chunk-seconds 180
```

Key options: `--model`, `--language` (`auto` to autodetect), `--temperature`,
`--beam-size`, `--initial-prompt`, `--translate`, `--device auto|cuda|cpu`,
`--chunk-seconds` (0 disables splitting), `-o output.txt`.

## Live transcription (standalone)

```powershell
python live_transcribe.py --model small --language ru
```

Options: `--model`, `--language`, `--temperature`, `--beam-size`,
`--initial-prompt`, `--translate`.

## Windows context menu setup

Merge [add_audio_menu.reg](add_audio_menu.reg) to register context-menu entries:

- **Convert to mp3** — for `.m4a`, `.wav`
- **Transcribe (recognize text)** — for `.wav`, `.m4a`, `.mp3`, `.ogg` and
  video (`.mp4`, `.mov`, `.m4v`, `.mkv`, `.webm`, `.avi`)

The registry paths are hardcoded to the project folder. If you clone elsewhere,
update the paths in the `.reg` file.

To remove the entries:

```powershell
Get-ChildItem 'HKCU:\Software\Classes\SystemFileAssociations' |
  ForEach-Object { Get-ChildItem "$($_.PSPath)\shell" -EA SilentlyContinue } |
  Where-Object Name -Match 'ConvertToMP3|Transcribe' |
  Remove-Item -Recurse
```

## Project structure

```
voiceRec/
├── voiceRecorder_DS диктофон.py    # Main PyQt5 GUI application
├── voiceRecorder_lightweight.py    # Lightweight GUI variant
├── voiceRecorder_no_ai.py          # Recorder without Whisper dependency
├── transcribe.py                   # Standalone Whisper transcription script
├── transcribe_queue.py             # Queue dispatcher (serializes jobs)
├── live_transcribe.py              # Live streaming transcription (faster-whisper)
├── voicerecorder_cli.go            # Go CLI (record/play/transcribe)
├── run_voicerecorder_cli.cmd       # Go CLI launcher (builds on first run)
├── tg_transcribe_bot/              # Telegram transcription bot
│   ├── bot.py
│   ├── handlers/ services/ config/
│   ├── .env.example
│   └── requirements.txt
├── add_audio_menu.reg              # Explorer context-menu registration
├── *_transcribe.cmd                # Wrappers: m4a/mp3/ogg/video/wav
├── build_exe.py                    # PyInstaller build script
├── requirements.txt
└── README.md
```

## How the queue works

Each `*_transcribe.cmd` wrapper calls `transcribe_queue.py`, which:

1. Appends the file to `transcribe_queue.json`.
2. Tries to acquire an exclusive lock (`transcribe.lock`, via `msvcrt.locking`).
3. If it gets the lock — it becomes the worker and drains the queue in FIFO order,
   calling `transcribe.py` for each item, then releases the lock.
4. If the lock is held by another instance — it prints
   `Queued (waiting for previous job to finish)` and exits; the running worker
   will pick the file up in its turn.

This keeps memory usage bounded: only one Whisper model is loaded at a time.

## Startup optimization

Whisper and faster-whisper pull in PyTorch / CTranslate2 (~7 seconds of import
time). These modules are loaded **lazily** — only when you first use
transcription. The record button and main window appear instantly. A deferred
check (100 ms after startup) verifies whether Whisper is installed and shows a
warning label if not.

## Notes

- Whisper downloads models on first run (~3 GB for `large-v3`); cached as `.pt`.
- Transcripts are saved next to the source file as `<name>.txt`.
- Chunked transcription chains the last segments as `initial_prompt` to keep
  context across boundaries and reduce drift.
- GPU (CUDA) is auto-detected for both openai-whisper and faster-whisper.

## License

Provided as-is for personal use.
