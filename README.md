# VoiceRecorder Pro

Windows voice recorder with silence detection, Whisper transcription, and a
Telegram bot. Records audio from the microphone, transcribes speech to text via
OpenAI Whisper, and integrates into the Windows Explorer context menu for
right-click transcription of audio and video files.

## Features

- **Recording** — start/pause/stop via GUI or global hotkeys (`Ctrl+Alt+R/P/S`)
- **Silence detection** — auto-pause on prolonged silence (configurable 1–30 s)
- **Whisper transcription** — audio & video → text (RU by default, any language)
- **Long-file chunking** — splits media with ffmpeg, chains context between chunks
- **Hallucination trimming** — detects and cuts repetitive Whisper tails
- **Queue dispatcher** — right-click several files; they are transcribed in order
- **Context menu** — "Transcribe (распознать текст)" for WAV/MP3/M4A/OGG/MP4/...
- **Telegram bot** — send a voice/video message, get the transcript back
- **Go CLI** — headless record/play/transcribe with checkpointed resume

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

## Usage

### GUI application

```powershell
python "voiceRecorder_DS диктофон.py"
```

Or build a portable EXE:

```powershell
python build_exe.py
```

### Standalone transcription

```powershell
python transcribe.py path\to\audio_or_video.mp4
python transcribe.py file.mp3 --model large-v3 --language ru --chunk-seconds 180
```

Key options: `--model`, `--language` (`auto` to autodetect), `--temperature`,
`--beam-size`, `--initial-prompt`, `--translate`, `--device auto|cuda|cpu`,
`--chunk-seconds` (0 disables splitting), `-o output.txt`.

### Queued transcription (context menu)

Right-click a media file → **Transcribe (распознать текст)**. Files are queued
in `transcribe_queue.json` and processed one at a time so only one Whisper model
is loaded at once.

```powershell
python transcribe_queue.py file.mp3
```

### Go CLI

```powershell
.\run_voicerecorder_cli.cmd                  # TUI
.\voicerecorder_cli.exe transcribe -file note.wav -resume
```

See [README_VoiceRecorder_Go.md](README_VoiceRecorder_Go.md) for full CLI reference.

### Telegram bot

```powershell
python tg_transcribe_bot\bot.py
```

Send a voice or video message to your bot — it replies with the transcript.
Per-user model/language settings are stored in `tg_transcribe_bot\user_settings.json`.

## Windows context menu setup

Merge [add_audio_menu.reg](add_audio_menu.reg) to register context-menu entries:

- **Convert to mp3** — for `.m4a`, `.wav`
- **Transcribe (распознать текст)** — for `.wav`, `.m4a`, `.mp3`, `.ogg` and
  video (`.mp4`, `.mov`, `.m4v`, `.mkv`, `.webm`, `.avi`)

The registry paths point to `E:\pyLearn\voiceRec\*.cmd`. If you clone elsewhere,
update the paths in the `.reg` (and the wrappers) or rebuild them.

To remove the entries, delete these registry keys:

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

## Notes

- Whisper downloads models on first run (~3 GB for `large-v3`); cached as `.pt`.
- Transcripts are saved next to the source file as `<name>.txt`.
- Chunked transcription chains the last segments as `initial_prompt` to keep
  context across boundaries and reduce drift.

## License

Provided as-is for personal use.
