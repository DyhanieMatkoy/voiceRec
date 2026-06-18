"""File-based queue + lock so multiple transcribe invocations run one at a time.

Usage: python transcribe_queue.py <media_file>

- Always enqueues the given file.
- Tries to acquire an exclusive lock.
  * If acquired: drains the queue (transcribes each file in order), then releases.
  * If not acquired (another instance is processing): just exits; the running
    instance will pick this file up from the queue in its turn.
"""
import json
import msvcrt
import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
LOCK_FILE = BASE_DIR / "transcribe.lock"
QUEUE_FILE = BASE_DIR / "transcribe_queue.json"


def acquire_lock():
    """Return os-level fd if lock acquired, else None."""
    fd = None
    try:
        fd = os.open(str(LOCK_FILE), os.O_RDWR | os.O_CREAT)
        # Ensure at least one byte exists for locking to work on Windows.
        if os.lseek(fd, 0, os.SEEK_END) == 0:
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return fd
    except OSError:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        return None


def release_lock(fd):
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def load_queue():
    if not QUEUE_FILE.exists():
        return []
    try:
        return json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError):
        return []


def save_queue(items):
    QUEUE_FILE.write_text(
        json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def enqueue(path):
    items = load_queue()
    items.append(path)
    save_queue(items)


def dequeue():
    items = load_queue()
    if not items:
        return None
    next_item = items.pop(0)
    save_queue(items)
    return next_item


def transcribe(path):
    print(f"==> Transcribing: {path}", flush=True)
    result = subprocess.run(
        [sys.executable, str(BASE_DIR / "transcribe.py"), path]
    )
    print(f"==> Finished ({result.returncode}): {path}", flush=True)
    return result.returncode


def main():
    if len(sys.argv) < 2:
        print("Usage: transcribe_queue.py <media_file>")
        sys.exit(1)

    input_file = os.path.abspath(sys.argv[1])
    if not os.path.exists(input_file):
        print(f"File not found: {input_file}")
        sys.exit(1)

    enqueue(input_file)

    fd = acquire_lock()
    if fd is None:
        print(f"Queued (waiting for previous job to finish): {input_file}")
        return

    try:
        while True:
            item = dequeue()
            if item is None:
                break
            if not os.path.exists(item):
                print(f"Skipping (missing): {item}")
                continue
            transcribe(item)
    finally:
        release_lock(fd)


if __name__ == "__main__":
    main()
