# VoiceRecorder CLI (Go)

Console version of VoiceRecorder for Windows.

## Requirements

- Go 1.2+ for building
- `ffmpeg`, `ffprobe`, `ffplay` in `PATH`
- `python -m whisper` for transcription

## Build

```powershell
go build -o voicerecorder_cli.exe voicerecorder_cli.go
```

Or use the starter:

```powershell
.\run_voicerecorder_cli.cmd
.\run_voicerecorder_cli.cmd help
```

## Commands

### TUI mode

Menu-driven text UI:

```powershell
.\voicerecorder_cli.exe tui
.\run_voicerecorder_cli.cmd
```

Inside TUI, press Enter in the `Audio file path` prompt to open the Windows Explorer file picker.
For long Whisper runs in TUI, leave `Chunk timeout` at `auto` for adaptive watchdog timing.
Use `none` or `0` only if you want to disable the timeout completely.

### List capture devices

```powershell
.\voicerecorder_cli.exe devices
.\run_voicerecorder_cli.cmd devices
```

### Record from microphone

Record until Enter:

```powershell
.\voicerecorder_cli.exe record -out note.wav
```

Record for fixed duration:

```powershell
.\voicerecorder_cli.exe record -out note.mp3 -duration 30
```

Choose device explicitly:

```powershell
.\voicerecorder_cli.exe record -device "Микрофон (High Definition Audio Device)" -out note.wav
```

### Play from timestamp

```powershell
.\voicerecorder_cli.exe play -file .\note.wav -from 00:45
```

### Chunked transcription with checkpoint

```powershell
.\voicerecorder_cli.exe transcribe -file .\note.wav
```

Use adaptive timeout explicitly:

```powershell
.\voicerecorder_cli.exe transcribe -file .\note.wav -chunk-timeout auto
```

Disable chunk timeout explicitly:

```powershell
.\voicerecorder_cli.exe transcribe -file .\note.wav -chunk-timeout 0
```

Resume from saved checkpoint:

```powershell
.\voicerecorder_cli.exe transcribe -file .\note.wav -resume
```

Custom model and chunk size:

```powershell
.\voicerecorder_cli.exe transcribe -file .\lecture.mp3 -model large -language ru -chunk 180
```

## Files produced by transcription

- `<audio>.txt` - accumulated transcript
- `<audio>.transcription_state.json` - checkpoint state for resume

The transcript is saved after each chunk. If a chunk times out or fails, rerun the same command with `-resume`.
