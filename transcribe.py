import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import whisper

SUPPORTED_MEDIA_EXTENSIONS = (
    ".wav",
    ".mp3",
    ".m4a",
    ".flac",
    ".ogg",
    ".opus",
    ".aac",
    ".mp4",
    ".mov",
    ".m4v",
    ".mkv",
    ".webm",
    ".avi",
)
PROMPT_CONTEXT_CHARS = 500


def detect_hallucination(text):
    if len(text) < 600:
        return text, False
    words = [word for word in text.split() if word]
    if len(words) < 200:
        return text, False
    for window_size in (30, 50, 80):
        if len(words) < window_size * 3:
            continue
        snippet = " ".join(words[:window_size])
        repeat_count = 1
        position = window_size
        while position + window_size <= len(words):
            candidate = " ".join(words[position:position + window_size])
            if candidate == snippet:
                repeat_count += 1
            else:
                repeat_count = 1
                snippet = candidate
            if repeat_count >= 3:
                cutoff = position - window_size * (repeat_count - 1)
                return " ".join(words[:cutoff]).strip(), True
            position += window_size
    return text, False


def parse_args():
    parser = argparse.ArgumentParser(
        description="Транскрибировать аудио или видео файл через Whisper."
    )
    parser.add_argument(
        "input_file",
        nargs="?",
        default="audio.m4a",
        help="Путь к исходному аудио/видео файлу.",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Путь к итоговому .txt файлу. По умолчанию создаётся рядом с исходником.",
    )
    parser.add_argument(
        "--model",
        default="large-v3",
        help="Whisper model name. Например: base, small, medium, large-v3.",
    )
    parser.add_argument(
        "--language",
        default="ru",
        help="Код языка. Используйте auto для автоопределения.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.2,
        help="Температура декодирования.",
    )
    parser.add_argument(
        "--beam-size",
        type=int,
        default=5,
        help="Количество beam search лучей. 1 отключает beam search.",
    )
    parser.add_argument(
        "--initial-prompt",
        default="",
        help="Начальная подсказка с именами и терминологией.",
    )
    parser.add_argument(
        "--translate",
        action="store_true",
        help="Перевести результат на английский вместо дословной транскрипции.",
    )
    parser.add_argument(
        "--device",
        choices=("auto", "cuda", "cpu"),
        default="auto",
        help="Устройство для модели Whisper.",
    )
    parser.add_argument(
        "--chunk-seconds",
        type=int,
        default=180,
        help="Размер чанка в секундах для длинных файлов. 0 отключает нарезку.",
    )
    return parser.parse_args()


def choose_device(device_name):
    if device_name != "auto":
        return device_name
    return "cuda" if whisper.torch.cuda.is_available() else "cpu"


def ensure_audio_stream(file_path):
    if shutil.which("ffprobe") is None:
        return
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(file_path),
        ],
        capture_output=True,
        text=True,
    )
    if "audio" not in result.stdout.lower():
        raise RuntimeError(f"В файле нет аудиодорожки: {file_path}")


def get_duration(file_path):
    if shutil.which("ffprobe") is None:
        return None
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(file_path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def split_media(file_path, chunk_seconds):
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("FFmpeg не найден. Установите ffmpeg и добавьте его в PATH.")
    duration = get_duration(file_path)
    if duration is None or duration <= chunk_seconds:
        return [file_path], None

    temp_dir = Path(tempfile.mkdtemp(prefix="whisper_chunks_"))
    chunks = []
    start = 0.0
    index = 0
    while start < duration:
        chunk_path = temp_dir / f"chunk_{index:04d}.wav"
        result = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(file_path),
                "-map",
                "0:a:0",
                "-ss",
                str(start),
                "-t",
                str(chunk_seconds),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(chunk_path),
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            message = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(message or f"Не удалось подготовить чанк {index + 1}.")
        if chunk_path.exists() and chunk_path.stat().st_size > 0:
            chunks.append(chunk_path)
        start += chunk_seconds
        index += 1

    if not chunks:
        raise RuntimeError("FFmpeg не смог извлечь аудиодорожку из файла.")
    return chunks, temp_dir


def cleanup_temp_dir(temp_dir):
    if temp_dir is None or not temp_dir.exists():
        return
    for child in temp_dir.iterdir():
        try:
            child.unlink()
        except OSError:
            pass
    try:
        temp_dir.rmdir()
    except OSError:
        pass


def build_transcribe_kwargs(args):
    kwargs = {"temperature": float(args.temperature)}
    if args.language and args.language != "auto":
        kwargs["language"] = args.language
    if args.beam_size and args.beam_size > 1:
        kwargs["beam_size"] = int(args.beam_size)
    if args.initial_prompt:
        kwargs["initial_prompt"] = args.initial_prompt
    if args.translate:
        kwargs["task"] = "translate"
    return kwargs


def load_model_with_fallback(model_name, device_name):
    print(f"Загрузка модели Whisper {model_name} ({device_name})...")
    try:
        return whisper.load_model(model_name, device=device_name), device_name
    except RuntimeError as exc:
        message = str(exc).lower()
        if device_name == "cuda" and "out of memory" in message:
            print("CUDA-памяти не хватило, повторяю на CPU...")
            whisper.torch.cuda.empty_cache()
            return whisper.load_model(model_name, device="cpu"), "cpu"
        raise


def transcribe_chunks(model, chunks, kwargs):
    parts = []
    total = len(chunks)
    for index, chunk_path in enumerate(chunks, start=1):
        print(f"Транскрибация чанка {index}/{total}: {chunk_path.name}")
        chunk_kwargs = dict(kwargs)
        previous_text = " ".join(parts[-3:]) if parts else ""
        if previous_text:
            chunk_kwargs["initial_prompt"] = previous_text[-PROMPT_CONTEXT_CHARS:]
        elif kwargs.get("initial_prompt"):
            chunk_kwargs["initial_prompt"] = kwargs["initial_prompt"]
        result = model.transcribe(str(chunk_path), **chunk_kwargs)
        text = result.get("text", "").strip()
        if text:
            parts.append(text)
    full_text, hallucination_detected = detect_hallucination(" ".join(parts).strip())
    if hallucination_detected:
        print("Обнаружен повторяющийся хвост, обрезаю финальный результат.")
    return full_text


def main():
    try:
        args = parse_args()
        input_path = Path(args.input_file).expanduser()
        if not input_path.exists():
            print(f"Файл не найден: {input_path}", file=sys.stderr)
            return 2

        suffix = input_path.suffix.lower()
        if suffix and suffix not in SUPPORTED_MEDIA_EXTENSIONS:
            print(
                f"Предупреждение: формат {suffix} не входит в список проверенных, пробую всё равно.",
                file=sys.stderr,
            )

        output_path = Path(args.output).expanduser() if args.output else input_path.with_suffix(".txt")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        ensure_audio_stream(input_path)
        kwargs = build_transcribe_kwargs(args)
        device_name = choose_device(args.device)
        model, actual_device = load_model_with_fallback(args.model, device_name)
        print(f"Модель загружена на {actual_device}.")

        temp_dir = None
        try:
            if args.chunk_seconds > 0:
                duration = get_duration(input_path)
            else:
                duration = None

            if duration and duration > args.chunk_seconds > 0:
                print(
                    f"Обнаружен длинный файл ({duration / 60:.1f} мин). "
                    f"Нарезаю на чанки по {args.chunk_seconds} сек."
                )
                chunks, temp_dir = split_media(input_path, args.chunk_seconds)
                text = transcribe_chunks(model, chunks, kwargs)
            else:
                print("Транскрибация файла целиком...")
                result = model.transcribe(str(input_path), **kwargs)
                text, hallucination_detected = detect_hallucination(result.get("text", "").strip())
                if hallucination_detected:
                    print("Обнаружен повторяющийся хвост, обрезаю результат.")
        finally:
            cleanup_temp_dir(temp_dir)

        with output_path.open("w", encoding="utf-8") as handle:
            handle.write(text)

        print(f"\nГотово. Текст сохранён в файл: {output_path}")
        return 0
    except Exception as exc:
        print(f"Ошибка транскрибации: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
