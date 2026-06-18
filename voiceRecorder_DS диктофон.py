import sys
import json
import numpy as np
import sounddevice as sd
from PyQt5.QtWidgets import (QApplication, QWidget, QPushButton, QVBoxLayout, 
                            QLabel, QSystemTrayIcon, QMenu, QMessageBox, QCheckBox,
                            QSpinBox, QHBoxLayout, QGroupBox, QProgressBar, QTextEdit,
                            QFileDialog, QComboBox, QDoubleSpinBox, QLineEdit, QToolButton,
                            QAction, QActionGroup, QInputDialog, QSlider)
from PyQt5.QtCore import QTimer, Qt, QDateTime, QThread, pyqtSignal, QUrl, QRectF
from PyQt5.QtGui import QIcon, QDesktopServices, QPainter, QColor, QPen
import win32gui  # Для получения заголовка активного окна
from scipy.io import wavfile
import keyboard  # Для глобальных горячих клавиш
import os
import threading
import time
import shutil
import subprocess
import tempfile
import ctypes
from ctypes import wintypes
# Whisper и faster-whisper — тяжёлые модули (~7 с импорт).
# Грузятся лениво при первом обращении к транскрипции, чтобы окно диктофона
# открывалось мгновенно.
_whisper_module = None
_whisper_checked = False


def get_whisper():
    """Ленивый импорт openai-whisper. Возвращает модуль или None."""
    global _whisper_module, _whisper_checked
    if not _whisper_checked:
        _whisper_checked = True
        try:
            import whisper as _w
            _whisper_module = _w
        except ImportError:
            _whisper_module = None
    return _whisper_module


def format_seconds_compact(seconds):
    total = int(max(0.0, float(seconds or 0.0)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_bytes_compact(num_bytes):
    if num_bytes is None:
        return "n/a"
    size = float(num_bytes)
    for unit in ["Б", "КБ", "МБ", "ГБ", "ТБ"]:
        if size < 1024.0 or unit == "ТБ":
            if unit == "Б":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} ТБ"


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class WindowsHealthMonitor:
    def __init__(self):
        self._last_cpu_times = None
        self._last_cpu_percent = None
        self._kernel32 = getattr(ctypes, "windll", None).kernel32 if hasattr(ctypes, "windll") else None
        self._psapi = ctypes.WinDLL("Psapi.dll") if sys.platform == "win32" else None

    def _read_cpu_percent(self):
        if not self._kernel32:
            return None
        idle = FILETIME()
        kernel = FILETIME()
        user = FILETIME()
        ok = self._kernel32.GetSystemTimes(
            ctypes.byref(idle),
            ctypes.byref(kernel),
            ctypes.byref(user),
        )
        if not ok:
            return None
        current = tuple(
            (item.dwHighDateTime << 32) | item.dwLowDateTime
            for item in (idle, kernel, user)
        )
        if self._last_cpu_times is None:
            self._last_cpu_times = current
            return self._last_cpu_percent
        prev_idle, prev_kernel, prev_user = self._last_cpu_times
        idle_delta = current[0] - prev_idle
        kernel_delta = current[1] - prev_kernel
        user_delta = current[2] - prev_user
        total = kernel_delta + user_delta
        self._last_cpu_times = current
        if total <= 0:
            return self._last_cpu_percent
        busy = max(0, total - idle_delta)
        self._last_cpu_percent = (busy * 100.0) / total
        return self._last_cpu_percent

    def _read_memory(self):
        if not self._kernel32:
            return {}
        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not self._kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {}
        return {
            "memory_load_percent": float(status.dwMemoryLoad),
            "memory_total_bytes": int(status.ullTotalPhys),
            "memory_available_bytes": int(status.ullAvailPhys),
            "pagefile_total_bytes": int(status.ullTotalPageFile),
            "pagefile_available_bytes": int(status.ullAvailPageFile),
        }

    def _read_process_memory(self):
        if not self._kernel32 or not self._psapi:
            return None
        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        handle = self._kernel32.GetCurrentProcess()
        ok = self._psapi.GetProcessMemoryInfo(
            handle,
            ctypes.byref(counters),
            ctypes.sizeof(PROCESS_MEMORY_COUNTERS),
        )
        if not ok:
            return None
        return int(counters.WorkingSetSize)

    def get_snapshot(self):
        snapshot = {"cpu_percent": self._read_cpu_percent()}
        snapshot.update(self._read_memory())
        snapshot["process_working_set_bytes"] = self._read_process_memory()
        try:
            temp_dir = tempfile.gettempdir()
            usage = shutil.disk_usage(temp_dir)
            snapshot["temp_dir"] = temp_dir
            snapshot["temp_free_bytes"] = int(usage.free)
            snapshot["temp_total_bytes"] = int(usage.total)
        except Exception:
            snapshot["temp_dir"] = tempfile.gettempdir()
            snapshot["temp_free_bytes"] = None
            snapshot["temp_total_bytes"] = None
        return snapshot

class TranscriptionThread(QThread):
    finished = pyqtSignal(str, str, float)
    error = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    chunk_text = pyqtSignal(str, float, float)
    hallucination_at = pyqtSignal(float, str)
    activity = pyqtSignal(str, float)

    CHUNK_SECONDS = 180

    def __init__(self, filepath, model_name="large", language="ru", temperature=0.2, beam_size=5, initial_prompt="", translate=False, start_offset=0.0):
        super().__init__()
        self.filepath = filepath
        self.model_name = model_name
        self.language = language
        self.temperature = float(temperature)
        self.beam_size = int(beam_size)
        self.initial_prompt = initial_prompt or ""
        self.translate = bool(translate)
        self.start_offset = float(start_offset)

    def _get_duration(self, path):
        r = subprocess.run(
            ["ffprobe", "-v", "quiet",
             "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True,
        )
        return float(r.stdout.strip())

    def _split_audio(self, path, chunk_sec, from_sec=0.0):
        duration = self._get_duration(path)
        remaining = duration - from_sec
        if remaining <= 0:
            return [], 0.0
        if remaining <= chunk_sec:
            return [(path, from_sec, remaining)], 1
        tmp = tempfile.mkdtemp(prefix="whisper_chunks_")
        chunks = []
        start = 0.0
        idx = 0
        actual_start = from_sec
        while start < remaining:
            cp = os.path.join(tmp, f"chunk_{idx:04d}.wav")
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(path),
                 "-ss", str(actual_start + start), "-t", str(chunk_sec),
                 "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", cp],
                capture_output=True,
            )
            if os.path.exists(cp) and os.path.getsize(cp) > 0:
                chunks.append((cp, actual_start + start, min(chunk_sec, remaining - start)))
            start += chunk_sec
            idx += 1
        return chunks, idx

    def _detect_hallucination(self, text):
        if len(text) < 600:
            return text, False
        words = [w for w in text.split() if w]
        if len(words) < 200:
            return text, False
        for ws in [30, 50, 80]:
            if len(words) < ws * 3:
                continue
            snippet = " ".join(words[:ws])
            cnt = 1
            pos = ws
            while pos + ws <= len(words):
                cand = " ".join(words[pos:pos + ws])
                if cand == snippet:
                    cnt += 1
                else:
                    cnt = 1
                    snippet = cand
                if cnt >= 3:
                    cut = pos - ws * (cnt - 1)
                    return " ".join(words[:cut]).strip(), True
                pos += ws
        return text, False

    def _transcribe_segment(self, model, chunk_path, kwargs):
        result = model.transcribe(chunk_path, **kwargs)
        text = result.get("text", "").strip()
        return self._detect_hallucination(text)

    def _cleanup_dir(self, path):
        if not path or not os.path.isdir(path):
            return
        if "whisper_chunks_" not in path:
            return
        for f in os.listdir(path):
            try:
                os.remove(os.path.join(path, f))
            except OSError:
                pass
        try:
            os.rmdir(path)
        except OSError:
            pass

    def run(self):
        try:
            whisper_module = get_whisper()
            if whisper_module is None:
                self.error.emit("Whisper не установлен. Установите: pip install openai-whisper")
                return
            if self.isInterruptionRequested():
                self.finished.emit(self.filepath, "", self.start_offset)
                return
            self.activity.emit("Загрузка модели Whisper", self.start_offset)
            device = "cuda" if whisper_module.torch.cuda.is_available() else "cpu"
            model = whisper_module.load_model(self.model_name, device=device)
            if self.isInterruptionRequested():
                self.finished.emit(self.filepath, "", self.start_offset)
                return
            self.activity.emit(f"Модель {self.model_name} загружена ({device})", self.start_offset)
            kwargs = {"temperature": self.temperature}
            if self.language and self.language != "auto":
                kwargs["language"] = self.language
            if self.beam_size and self.beam_size > 1:
                kwargs["beam_size"] = self.beam_size
            if self.initial_prompt:
                kwargs["initial_prompt"] = self.initial_prompt
            if self.translate:
                kwargs["task"] = "translate"

            try:
                self.activity.emit("Определение длительности файла", self.start_offset)
                duration = self._get_duration(self.filepath)
            except Exception:
                duration = 0.0

            effective = duration - self.start_offset
            if effective <= 0:
                self.finished.emit(self.filepath, "", 0.0)
                return

            if effective <= self.CHUNK_SECONDS or duration == 0.0:
                if self.isInterruptionRequested():
                    self.finished.emit(self.filepath, "", self.start_offset)
                    return
                if self.start_offset > 0:
                    self.activity.emit("Подготовка хвоста файла", self.start_offset)
                    tmp = tempfile.mkdtemp(prefix="whisper_chunks_")
                    cp = os.path.join(tmp, "chunk_0000.wav")
                    subprocess.run(
                        ["ffmpeg", "-y", "-i", str(self.filepath),
                         "-ss", str(self.start_offset),
                         "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", cp],
                        capture_output=True,
                    )
                    src = cp if os.path.exists(cp) else self.filepath
                else:
                    src = self.filepath
                    tmp = None
                self.activity.emit("Транскрипция файла", self.start_offset)
                result = model.transcribe(src, **kwargs)
                text, hall = self._detect_hallucination(result.get("text", "").strip())
                if tmp:
                    self._cleanup_dir(tmp)
                if hall:
                    self.hallucination_at.emit(self.start_offset, text)
                self.finished.emit(self.filepath, text, self.start_offset)
                return

            self.activity.emit("Разбиение файла на чанки", self.start_offset)
            chunks, _ = self._split_audio(self.filepath, self.CHUNK_SECONDS, self.start_offset)
            if not chunks:
                self.finished.emit(self.filepath, "", 0.0)
                return

            total = len(chunks)
            parts = []
            hallucination_offset = None
            chunk_tmp_dir = None
            for i, (cp, ts, dur) in enumerate(chunks):
                if self.isInterruptionRequested():
                    break
                self.activity.emit(f"Чанк {i + 1}/{total}", ts)
                self.progress.emit(i + 1, total)
                prev = " ".join(parts[-3:]) if parts else ""
                sk = dict(kwargs)
                if prev:
                    sk["initial_prompt"] = prev[-500:]
                elif kwargs.get("initial_prompt"):
                    sk["initial_prompt"] = kwargs["initial_prompt"]

                seg, hall = self._transcribe_segment(model, cp, sk)
                if "whisper_chunks_" in cp:
                    chunk_tmp_dir = os.path.dirname(cp)

                if hall and hallucination_offset is None:
                    hallucination_offset = ts

                if cp != self.filepath:
                    try:
                        os.remove(cp)
                    except OSError:
                        pass

                if seg:
                    parts.append(seg)
                    self.chunk_text.emit(seg, ts, dur)

                if hallucination_offset is not None or self.isInterruptionRequested():
                    break

            if chunk_tmp_dir:
                self._cleanup_dir(chunk_tmp_dir)

            self.activity.emit("Финализация результата", self.start_offset)
            full = " ".join(parts).strip()
            full, _ = self._detect_hallucination(full)

            if hallucination_offset is not None:
                self.hallucination_at.emit(hallucination_offset, full)
            self.finished.emit(self.filepath, full, self.start_offset)
        except Exception as e:
            self.error.emit(f"Ошибка транскрипции: {str(e)}")

class SilenceSettingsWindow(QWidget):
    def __init__(self, app):
        super().__init__(app, Qt.Window)
        self.setWindowTitle("Детекция тишины")
        self.setGeometry(380, 380, 360, 180)

        layout = QVBoxLayout()

        silence_duration_layout = QHBoxLayout()
        silence_duration_layout.addWidget(QLabel("Лимит тишины (сек):"))
        self.silence_spinbox = QSpinBox()
        self.silence_spinbox.setRange(1, 30)
        self.silence_spinbox.setValue(3)
        self.silence_spinbox.valueChanged.connect(app.update_silence_duration)
        silence_duration_layout.addWidget(self.silence_spinbox)
        layout.addLayout(silence_duration_layout)

        silence_threshold_layout = QHBoxLayout()
        silence_threshold_layout.addWidget(QLabel("Порог тишины:"))
        self.silence_threshold_spin = QDoubleSpinBox()
        self.silence_threshold_spin.setRange(0.001, 0.100)
        self.silence_threshold_spin.setSingleStep(0.001)
        self.silence_threshold_spin.setValue(0.01)
        self.silence_threshold_spin.valueChanged.connect(app.update_silence_threshold)
        silence_threshold_layout.addWidget(self.silence_threshold_spin)
        layout.addLayout(silence_threshold_layout)

        self.setLayout(layout)

class TranscriptionWindow(QWidget):
    def __init__(self, app):
        super().__init__(app, Qt.Window)
        self._app = app
        self._selected_file = None
        self._previous_text = ""
        self._hallucination_offset = None
        self.setWindowTitle("Транскрипция — файл не выбран")
        self.setGeometry(380, 280, 620, 600)

        layout = QVBoxLayout()

        top_row = QHBoxLayout()
        self.transcribe_btn = QPushButton("Транскрибировать")
        self.transcribe_btn.clicked.connect(app.transcribe_recording)
        top_row.addWidget(self.transcribe_btn)

        self.live_btn = QPushButton("Транскрибация на лету")
        self.live_btn.setToolTip("Открыть режим потоковой транскрипции (Ctrl+Alt+L)")
        self.live_btn.clicked.connect(app.open_live_transcribe)
        top_row.addWidget(self.live_btn)

        self.model_combo = QComboBox()
        self.model_combo.addItems(["tiny", "base", "small", "medium", "large"])
        self.model_combo.setCurrentText("large")
        top_row.addWidget(QLabel("Модель:"))
        top_row.addWidget(self.model_combo)
        top_row.addStretch()
        layout.addLayout(top_row)

        file_row = QHBoxLayout()
        self.choose_file_btn = QPushButton("Выбрать файл...")
        self.choose_file_btn.clicked.connect(self._choose_file)
        file_row.addWidget(self.choose_file_btn)
        self.file_label = QLabel("Текущий: последняя запись")
        self.file_label.setWordWrap(True)
        file_row.addWidget(self.file_label, 1)
        layout.addLayout(file_row)

        offset_row = QHBoxLayout()
        offset_row.addWidget(QLabel("Начать с (мм:сс):"))
        self.offset_edit = QLineEdit("00:00")
        self.offset_edit.setMaximumWidth(80)
        self.offset_edit.setToolTip("Точка возобновления в формате мм:сс")
        offset_row.addWidget(self.offset_edit)
        self.offset_info_label = QLabel("")
        self.offset_info_label.setStyleSheet("color: orange; font-weight: bold;")
        offset_row.addWidget(self.offset_info_label, 1)
        layout.addLayout(offset_row)

        playback_row = QHBoxLayout()
        self.play_from_offset_btn = QPushButton("▶ С таймкода")
        self.play_from_offset_btn.clicked.connect(lambda: app.play_transcription_from_offset())
        playback_row.addWidget(self.play_from_offset_btn)
        self.pause_playback_btn = QPushButton("⏸ Пауза")
        self.pause_playback_btn.clicked.connect(lambda: app.pause_resume_transcription_playback())
        playback_row.addWidget(self.pause_playback_btn)
        self.stop_playback_btn = QPushButton("⏹ Стоп")
        self.stop_playback_btn.clicked.connect(lambda: app.stop_transcription_audio_playback())
        playback_row.addWidget(self.stop_playback_btn)
        layout.addLayout(playback_row)

        self.playback_status_label = QLabel("Воспроизведение: остановлено")
        self.playback_status_label.setWordWrap(True)
        layout.addWidget(self.playback_status_label)

        stt_controls_layout = QHBoxLayout()
        self.language_combo = QComboBox()
        self.language_combo.addItems(["auto", "ru", "en", "uk", "de", "fr", "es", "it", "zh", "ja"])
        self.language_combo.setCurrentText("ru")
        stt_controls_layout.addWidget(QLabel("Язык:"))
        stt_controls_layout.addWidget(self.language_combo)

        self.temperature_spin = QDoubleSpinBox()
        self.temperature_spin.setRange(0.0, 1.0)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setValue(0.2)
        stt_controls_layout.addWidget(QLabel("Температура:"))
        stt_controls_layout.addWidget(self.temperature_spin)

        self.beam_spin = QSpinBox()
        self.beam_spin.setRange(1, 10)
        self.beam_spin.setValue(5)
        stt_controls_layout.addWidget(QLabel("Лучей:"))
        stt_controls_layout.addWidget(self.beam_spin)

        layout.addLayout(stt_controls_layout)

        prompt_layout = QHBoxLayout()
        prompt_layout.addWidget(QLabel("Подсказка:"))
        self.initial_prompt_edit = QLineEdit()
        self.initial_prompt_edit.setPlaceholderText("Контекст, имена, терминология")
        prompt_layout.addWidget(self.initial_prompt_edit)
        self.translate_checkbox = QCheckBox("Перевод на английский")
        prompt_layout.addWidget(self.translate_checkbox)
        layout.addLayout(prompt_layout)

        self.transcription_progress = QProgressBar()
        self.transcription_progress.setVisible(False)
        layout.addWidget(self.transcription_progress)

        diagnostics_group = QGroupBox("Контроль зависания")
        diagnostics_layout = QVBoxLayout()
        self.runtime_status_label = QLabel("Стадия: ожидание")
        self.watchdog_status_label = QLabel("Watchdog: не активен")
        self.system_status_label = QLabel("CPU/RAM: ожидание данных")
        self.process_status_label = QLabel("Процесс/TEMP: ожидание данных")
        for label in (
            self.runtime_status_label,
            self.watchdog_status_label,
            self.system_status_label,
            self.process_status_label,
        ):
            label.setWordWrap(True)
            diagnostics_layout.addWidget(label)
        diagnostics_group.setLayout(diagnostics_layout)
        layout.addWidget(diagnostics_group)

        self.transcription_text = QTextEdit()
        self.transcription_text.setPlaceholderText("Результат транскрипции появится здесь...")
        layout.addWidget(self.transcription_text, 1)

        self.whisper_warning_label = QLabel("⚠️ Для транскрипции установите: pip install openai-whisper")
        self.whisper_warning_label.setStyleSheet("color: orange; font-weight: bold;")
        self.whisper_warning_label.setVisible(False)
        layout.addWidget(self.whisper_warning_label)

        self.setLayout(layout)
        self.update_playback_controls(False, False, 0.0, "Воспроизведение: остановлено")

    def _choose_file(self):
        start_dir = ""
        if self._selected_file:
            start_dir = os.path.dirname(self._selected_file)
        elif self._app.last_filename:
            start_dir = os.path.dirname(self._app.last_filename)
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите файл для транскрипции",
            start_dir,
            "Media Files (*.wav *.mp3 *.m4a *.flac *.ogg *.opus *.aac *.mp4 *.mov *.mkv *.webm *.avi);;All Files (*)"
        )
        if file_path:
            self._app.stop_transcription_audio_playback(notify=False, reset_offset=False)
            self._selected_file = file_path
            self.refresh_file_display()
            return file_path
        return None

    def _update_file_display(self):
        if self._selected_file:
            name = os.path.basename(self._selected_file)
            self.file_label.setText(f"Выбран: {name}")
            self.setWindowTitle(f"Транскрипция — {name}")
        elif self._app.last_filename and os.path.exists(self._app.last_filename):
            name = os.path.basename(self._app.last_filename)
            self.file_label.setText(f"Текущий: {name}")
            self.setWindowTitle(f"Транскрипция — {name}")
        else:
            self.file_label.setText("Текущий: файл не выбран")
            self.setWindowTitle("Транскрипция — файл не выбран")

    def get_file_to_transcribe(self):
        if self._selected_file and os.path.exists(self._selected_file):
            return self._selected_file
        if self._app.last_filename and os.path.exists(self._app.last_filename):
            return self._app.last_filename
        return None

    def get_start_offset(self):
        raw = self.offset_edit.text().strip()
        try:
            parts = raw.split(":")
            if len(parts) == 2:
                return float(int(parts[0]) * 60 + int(parts[1]))
            if len(parts) == 3:
                return float(int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]))
            return float(raw)
        except (ValueError, IndexError):
            return 0.0

    def set_hallucination_info(self, offset_seconds, partial_text):
        self.set_resume_checkpoint_info(
            offset_seconds,
            partial_text,
            f"⚠ Сбой обнаружен на {format_seconds_compact(offset_seconds)}. Нажмите «Транскрибировать» для продолжения.",
        )

    def set_resume_checkpoint_info(self, offset_seconds, partial_text, label_text):
        self._hallucination_offset = offset_seconds
        self._previous_text = partial_text
        label_offset = format_seconds_compact(offset_seconds)
        self.offset_edit.setText(label_offset)
        self.offset_info_label.setText(label_text)
        self.transcribe_btn.setText(f"Продолжить с {label_offset}")

    def set_running_info(self, current_offset=0.0, label_text="Идёт транскрипция. Нажмите «Стоп» для сохранения позиции."):
        self.offset_edit.setText(format_seconds_compact(current_offset))
        self.offset_info_label.setText(label_text)
        self.transcribe_btn.setText("Стоп")

    def clear_hallucination_info(self):
        self._hallucination_offset = None
        self._previous_text = ""
        self.offset_info_label.setText("")
        self.offset_edit.setText("00:00")
        self.transcribe_btn.setText("Транскрибировать")

    def _find_hallucination_in_text(self, text):
        words = text.split()
        if len(words) < 30:
            return len(text), "none"

        for window in [20, 40, 60]:
            if len(words) < window * 3:
                continue
            pos = 0
            while pos + window * 3 <= len(words):
                first = " ".join(words[pos:pos + window])
                second = " ".join(words[pos + window:pos + window * 2])
                third = " ".join(words[pos + window * 2:pos + window * 3])
                if first == second == third:
                    cut_char = len(" ".join(words[:pos]))
                    return cut_char, "repeat"
                pos += 1

        prev = ""
        run_len = 0
        first_repeat = -1
        for i, w in enumerate(words):
            if w == prev and w:
                run_len += 1
                if run_len >= 15 and first_repeat == -1:
                    first_repeat = i - run_len
            else:
                run_len = 0
                prev = w
            if first_repeat >= 0 and run_len >= 50:
                cut_char = len(" ".join(words[:first_repeat]))
                return cut_char, "single_word"
        if first_repeat >= 0:
            cut_char = len(" ".join(words[:first_repeat]))
            return cut_char, "single_word"

        return len(text), "none"

    def _estimate_offset_from_text(self, audio_path, good_char_count):
        try:
            r = subprocess.run(
                ["ffprobe", "-v", "quiet",
                 "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
                capture_output=True, text=True,
            )
            duration = float(r.stdout.strip())
        except Exception:
            return 0.0
        total_chars = len(self._previous_text)
        if total_chars <= 0 or duration <= 0:
            return 0.0
        ratio = good_char_count / total_chars
        ratio = max(0.0, min(ratio, 1.0))
        offset = duration * ratio
        margin = max(15.0, duration * 0.01)
        return max(0.0, offset - margin)

    def auto_load_transcription(self):
        audio = self.get_file_to_transcribe()
        if not audio:
            self.transcription_text.clear()
            return
        checkpoint = self._app.read_transcription_checkpoint(audio)
        txt_path = os.path.splitext(audio)[0] + ".txt"
        if not os.path.exists(txt_path):
            self.transcription_text.clear()
            self.clear_hallucination_info()
            return
        try:
            with open(txt_path, "r", encoding="utf-8") as f:
                full_text = f.read().strip()
        except Exception:
            self.transcription_text.clear()
            return
        if not full_text:
            self.transcription_text.clear()
            self.clear_hallucination_info()
            return
        if checkpoint and checkpoint.get("status") in {"running", "watchdog_restart", "error", "hallucination", "interrupted", "stopped"}:
            offset = float(checkpoint.get("checkpoint_offset_seconds") or 0.0)
            if offset > 0:
                self.transcription_text.setPlainText(full_text)
                self.set_resume_checkpoint_info(
                    offset,
                    full_text,
                    f"💾 Найден checkpoint ({checkpoint.get('status')}). Продолжить с {format_seconds_compact(offset)}.",
                )
                cursor = self.transcription_text.textCursor()
                cursor.movePosition(cursor.End)
                self.transcription_text.setTextCursor(cursor)
                self.transcription_text.ensureCursorVisible()
                return
        self._previous_text = full_text
        cut_char, hall_type = self._find_hallucination_in_text(full_text)
        if hall_type == "none":
            self.transcription_text.setPlainText(full_text)
            self._hallucination_offset = None
            self.offset_info_label.setText("")
            self.offset_edit.setText("00:00")
            self.transcribe_btn.setText("Транскрибировать")
            return
        good_text = full_text[:cut_char].rstrip()
        self.transcription_text.setPlainText(good_text)
        offset = self._estimate_offset_from_text(audio, cut_char)
        self._hallucination_offset = offset
        self._previous_text = good_text
        if hall_type == "single_word":
            label = f"⚠ Зацикливание слова. Продолжить с {format_seconds_compact(offset)}"
        else:
            label = f"⚠ Повтор текста обнаружен. Продолжить с {format_seconds_compact(offset)}"
        self.set_resume_checkpoint_info(offset, good_text, label)
        cursor = self.transcription_text.textCursor()
        cursor.movePosition(cursor.End)
        self.transcription_text.setTextCursor(cursor)
        self.transcription_text.ensureCursorVisible()

    def refresh_file_display(self):
        if self._selected_file and not os.path.exists(self._selected_file):
            self._selected_file = None
        self._update_file_display()
        self.auto_load_transcription()

    def update_diagnostics(self, runtime_text, watchdog_text, system_text, process_text):
        self.runtime_status_label.setText(runtime_text)
        self.watchdog_status_label.setText(watchdog_text)
        self.system_status_label.setText(system_text)
        self.process_status_label.setText(process_text)

    def update_playback_controls(self, is_playing, is_paused, position_seconds, status_text):
        if position_seconds is not None:
            self.offset_edit.setText(format_seconds_compact(position_seconds))
        self.playback_status_label.setText(status_text)
        self.pause_playback_btn.setEnabled(bool(is_playing or is_paused))
        self.stop_playback_btn.setEnabled(bool(is_playing or is_paused))
        if is_paused:
            self.pause_playback_btn.setText("▶ Продолжить")
        else:
            self.pause_playback_btn.setText("⏸ Пауза")

    def closeEvent(self, event):
        self._app.stop_transcription_audio_playback(notify=False, reset_offset=False)
        super().closeEvent(event)

class TrimTimelineWidget(QWidget):
    selectionChanged = pyqtSignal(int, int)
    playheadChanged = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(220)
        self.setMouseTracking(True)
        self.waveform = np.array([], dtype=np.float32)
        self.total_samples = 0
        self.sample_rate = 44100
        self.selection_start = 0
        self.selection_end = 0
        self.playhead_sample = 0
        self.view_start = 0
        self.view_samples = 0
        self._drag_mode = None
        self._drag_anchor = 0
        self._anchor_start = 0
        self._anchor_end = 0

    def set_audio(self, waveform, sample_rate):
        self.waveform = waveform.astype(np.float32, copy=False)
        self.total_samples = int(len(self.waveform))
        self.sample_rate = int(sample_rate)
        self.selection_start = 0
        self.selection_end = self.total_samples
        self.playhead_sample = 0
        self.view_start = 0
        self.view_samples = max(1, self.total_samples)
        self.selectionChanged.emit(self.selection_start, self.selection_end)
        self.playheadChanged.emit(self.playhead_sample)
        self.update()

    def set_selection(self, start_sample, end_sample, emit_signal=False):
        if self.total_samples <= 1:
            self.selection_start = 0
            self.selection_end = self.total_samples
        else:
            min_len = max(1, int(self.sample_rate * 0.05))
            start_sample = int(max(0, min(start_sample, self.total_samples - 1)))
            end_sample = int(max(start_sample + 1, min(end_sample, self.total_samples)))
            if end_sample - start_sample < min_len:
                end_sample = min(self.total_samples, start_sample + min_len)
                if end_sample - start_sample < min_len:
                    start_sample = max(0, end_sample - min_len)
            self.selection_start = start_sample
            self.selection_end = end_sample
        if emit_signal:
            self.selectionChanged.emit(self.selection_start, self.selection_end)
        self.update()

    def set_playhead(self, sample, emit_signal=False):
        if self.total_samples <= 0:
            self.playhead_sample = 0
        else:
            self.playhead_sample = int(max(0, min(sample, self.total_samples - 1)))
        if emit_signal:
            self.playheadChanged.emit(self.playhead_sample)
        self.update()

    def set_view(self, view_start, view_samples):
        if self.total_samples <= 0:
            self.view_start = 0
            self.view_samples = 0
            self.update()
            return
        min_view = max(1, int(self.sample_rate * 0.05))
        self.view_samples = int(max(min_view, min(view_samples, self.total_samples)))
        max_start = max(0, self.total_samples - self.view_samples)
        self.view_start = int(max(0, min(view_start, max_start)))
        self.update()

    def _draw_rect(self):
        margin_left = 10
        margin_right = 10
        margin_top = 12
        margin_bottom = 34
        return QRectF(
            margin_left,
            margin_top,
            max(1, self.width() - margin_left - margin_right),
            max(1, self.height() - margin_top - margin_bottom)
        )

    def _sample_to_x(self, sample, area):
        if self.view_samples <= 0:
            return area.left()
        rel = (sample - self.view_start) / self.view_samples
        rel = max(0.0, min(1.0, rel))
        return area.left() + rel * area.width()

    def _x_to_sample(self, x, area):
        if self.total_samples <= 0:
            return 0
        rel = (x - area.left()) / max(1.0, area.width())
        rel = max(0.0, min(1.0, rel))
        return int(self.view_start + rel * self.view_samples)

    def _event_x(self, event):
        if hasattr(event, "position"):
            return event.position().x()
        return event.x()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.fillRect(self.rect(), QColor("#0b0b0b"))

        area = self._draw_rect()
        painter.setPen(QPen(QColor("#2a2a2a")))
        painter.drawRect(area)

        if self.total_samples <= 0 or self.view_samples <= 0:
            return

        start = self.view_start
        end = min(self.total_samples, self.view_start + self.view_samples)
        width = int(area.width())
        if width > 1 and end > start:
            x_values = np.arange(width, dtype=np.int32)
            sample_indices = start + ((x_values / max(1, width - 1)) * (end - start - 1)).astype(np.int64)
            sample_indices = np.clip(sample_indices, 0, self.total_samples - 1)
            values = self.waveform[sample_indices]
            center_y = area.center().y()
            half_h = area.height() / 2.0
            painter.setPen(QPen(QColor("#7CFF00")))
            left = int(area.left())
            for i in range(width):
                v = float(values[i])
                y = center_y - v * half_h
                painter.drawLine(left + i, int(center_y), left + i, int(y))

        sel_start_x = self._sample_to_x(self.selection_start, area)
        sel_end_x = self._sample_to_x(self.selection_end, area)
        painter.fillRect(QRectF(sel_start_x, area.top(), max(1.0, sel_end_x - sel_start_x), area.height()), QColor(124, 255, 0, 40))
        painter.setPen(QPen(QColor("#7CFF00"), 2))
        painter.drawLine(int(sel_start_x), int(area.top()), int(sel_start_x), int(area.bottom()))
        painter.drawLine(int(sel_end_x), int(area.top()), int(sel_end_x), int(area.bottom()))

        play_x = self._sample_to_x(self.playhead_sample, area)
        painter.setPen(QPen(QColor("#ff2a2a"), 2))
        painter.drawLine(int(play_x), int(area.top()), int(play_x), int(area.bottom()))

    def wheelEvent(self, event):
        if self.total_samples <= 0:
            return
        area = self._draw_rect()
        cursor_sample = self._x_to_sample(self._event_x(event), area)
        factor = 0.85 if event.angleDelta().y() > 0 else 1.15
        new_view = int(self.view_samples * factor)
        min_view = max(1, int(self.sample_rate * 0.05))
        new_view = max(min_view, min(self.total_samples, new_view))
        if self.view_samples == 0:
            self.view_samples = self.total_samples
        rel = (cursor_sample - self.view_start) / max(1, self.view_samples)
        new_start = int(cursor_sample - rel * new_view)
        self.set_view(new_start, new_view)

    def mousePressEvent(self, event):
        if self.total_samples <= 0 or event.button() != Qt.LeftButton:
            return
        area = self._draw_rect()
        x = self._event_x(event)
        sample = self._x_to_sample(x, area)
        start_x = self._sample_to_x(self.selection_start, area)
        end_x = self._sample_to_x(self.selection_end, area)
        handle_threshold = 8
        self._anchor_start = self.selection_start
        self._anchor_end = self.selection_end
        self._drag_anchor = sample
        if abs(x - start_x) <= handle_threshold:
            self._drag_mode = "start"
        elif abs(x - end_x) <= handle_threshold:
            self._drag_mode = "end"
        elif self.selection_start < sample < self.selection_end:
            self._drag_mode = "move"
        else:
            self._drag_mode = "pan"
            self._drag_anchor = int(x)
            self._anchor_start = self.view_start
            self.set_playhead(sample, emit_signal=True)

    def mouseMoveEvent(self, event):
        if self.total_samples <= 0 or not (event.buttons() & Qt.LeftButton) or not self._drag_mode:
            return
        area = self._draw_rect()
        x = self._event_x(event)
        sample = self._x_to_sample(x, area)
        if self._drag_mode == "start":
            self.set_selection(sample, self.selection_end, emit_signal=True)
            return
        if self._drag_mode == "end":
            self.set_selection(self.selection_start, sample, emit_signal=True)
            return
        if self._drag_mode == "move":
            length = self._anchor_end - self._anchor_start
            offset = sample - self._drag_anchor
            new_start = self._anchor_start + offset
            new_end = new_start + length
            if new_start < 0:
                new_end -= new_start
                new_start = 0
            if new_end > self.total_samples:
                delta = new_end - self.total_samples
                new_start -= delta
                new_end = self.total_samples
            self.set_selection(new_start, new_end, emit_signal=True)
            return
        if self._drag_mode == "pan":
            dx = int(x) - self._drag_anchor
            delta_samples = int((-dx / max(1.0, area.width())) * self.view_samples)
            self.set_view(self._anchor_start + delta_samples, self.view_samples)

    def mouseReleaseEvent(self, event):
        self._drag_mode = None


class TrimWindow(QWidget):
    def __init__(self, app, file_path):
        super().__init__(app, Qt.Window)
        self.app = app
        self.file_path = os.path.abspath(file_path)
        self.audio_data = None
        self.display_waveform = None
        self.sample_rate = 44100
        self.undo_stack = []
        self.is_playing = False
        self.play_start_sample = 0
        self.play_end_sample = 0
        self.play_started_monotonic = 0.0
        self._sync_controls = False
        self.setWindowTitle("Обрезка аудио")
        self.setGeometry(340, 240, 980, 520)
        self._build_ui()
        self._load_file()

    def _build_ui(self):
        layout = QVBoxLayout()
        self.file_label = QLabel(self.file_path)
        layout.addWidget(self.file_label)

        self.info_label = QLabel("")
        layout.addWidget(self.info_label)

        self.timeline = TrimTimelineWidget(self)
        self.timeline.selectionChanged.connect(self._on_selection_changed)
        self.timeline.playheadChanged.connect(self._on_playhead_changed)
        layout.addWidget(self.timeline)

        border_layout = QHBoxLayout()
        border_layout.addWidget(QLabel("Left border"))
        self.left_border_slider = QSlider(Qt.Horizontal)
        border_layout.addWidget(self.left_border_slider)
        border_layout.addWidget(QLabel("Right border"))
        self.right_border_slider = QSlider(Qt.Horizontal)
        border_layout.addWidget(self.right_border_slider)
        layout.addLayout(border_layout)

        time_layout = QHBoxLayout()
        time_layout.addWidget(QLabel("Left"))
        self.left_time_spin = QDoubleSpinBox()
        self.left_time_spin.setDecimals(3)
        self.left_time_spin.setSingleStep(0.01)
        self.left_time_spin.setSuffix(" s")
        time_layout.addWidget(self.left_time_spin)
        time_layout.addWidget(QLabel("Right"))
        self.right_time_spin = QDoubleSpinBox()
        self.right_time_spin.setDecimals(3)
        self.right_time_spin.setSingleStep(0.01)
        self.right_time_spin.setSuffix(" s")
        time_layout.addWidget(self.right_time_spin)
        time_layout.addWidget(QLabel("Play"))
        self.play_time_spin = QDoubleSpinBox()
        self.play_time_spin.setDecimals(3)
        self.play_time_spin.setSingleStep(0.01)
        self.play_time_spin.setSuffix(" s")
        time_layout.addWidget(self.play_time_spin)
        layout.addLayout(time_layout)

        controls_layout = QHBoxLayout()
        self.cut_btn = QPushButton("Cut")
        self.play_btn = QPushButton("Play")
        self.play_selected_btn = QPushButton("Play Selected")
        self.undo_btn = QPushButton("Undo Cut")
        self.save_btn = QPushButton("Save")
        controls_layout.addWidget(self.cut_btn)
        controls_layout.addWidget(self.play_btn)
        controls_layout.addWidget(self.play_selected_btn)
        controls_layout.addWidget(self.undo_btn)
        controls_layout.addWidget(self.save_btn)
        layout.addLayout(controls_layout)

        self.setLayout(layout)

        self.cut_btn.clicked.connect(self.cut_selection)
        self.play_btn.clicked.connect(self.play_all_from_playhead)
        self.play_selected_btn.clicked.connect(self.play_selected)
        self.undo_btn.clicked.connect(self.undo_cut)
        self.save_btn.clicked.connect(self.save_audio)
        self.left_border_slider.valueChanged.connect(self._on_left_border_slider_changed)
        self.right_border_slider.valueChanged.connect(self._on_right_border_slider_changed)
        self.left_time_spin.valueChanged.connect(self._on_left_time_changed)
        self.right_time_spin.valueChanged.connect(self._on_right_time_changed)
        self.play_time_spin.valueChanged.connect(self._on_play_time_changed)

        self.playback_timer = QTimer(self)
        self.playback_timer.timeout.connect(self._update_playhead_during_playback)

    def _format_time(self, sample):
        if self.sample_rate <= 0:
            return "00:00.000"
        seconds = max(0.0, sample / self.sample_rate)
        minutes = int(seconds // 60)
        rem = seconds - minutes * 60
        return f"{minutes:02d}:{rem:06.3f}"

    def _sample_to_seconds(self, sample):
        if self.sample_rate <= 0:
            return 0.0
        return max(0.0, sample / self.sample_rate)

    def _seconds_to_sample(self, seconds, total):
        sample = int(round(max(0.0, seconds) * self.sample_rate))
        if total <= 0:
            return 0
        return max(0, min(sample, total))

    def _normalize_to_float32(self, data):
        if np.issubdtype(data.dtype, np.floating):
            arr = data.astype(np.float32)
            max_abs = np.max(np.abs(arr)) if arr.size else 0.0
            if max_abs > 1.0:
                arr = arr / max_abs
            return arr
        if np.issubdtype(data.dtype, np.integer):
            info = np.iinfo(data.dtype)
            scale = float(max(abs(info.min), info.max))
            return data.astype(np.float32) / scale
        return data.astype(np.float32)

    def _float_to_int16(self, data):
        clipped = np.clip(data, -1.0, 1.0)
        return (clipped * 32767.0).astype(np.int16)

    def _probe_with_ffprobe(self, file_path):
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate,channels",
            "-of", "default=noprint_wrappers=1:nokey=1",
            file_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            message = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(message or "Не удалось получить параметры аудио")
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if len(lines) < 2:
            raise RuntimeError("ffprobe вернул неполные данные")
        sample_rate = int(lines[0])
        channels = int(lines[1])
        if sample_rate <= 0 or channels <= 0:
            raise RuntimeError("Некорректные параметры аудио")
        return sample_rate, channels

    def _load_audio(self, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".wav":
            sample_rate, data = wavfile.read(file_path)
            arr = self._normalize_to_float32(data)
            if arr.ndim == 1:
                arr = arr[:, np.newaxis]
            return arr, int(sample_rate)
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            raise RuntimeError("Для обрезки сжатых аудио/видео файлов установите ffmpeg и ffprobe")
        sample_rate, channels = self._probe_with_ffprobe(file_path)
        cmd = [
            "ffmpeg", "-v", "error", "-i", file_path,
            "-f", "f32le", "-acodec", "pcm_f32le",
            "-ac", str(channels), "-ar", str(sample_rate),
            "pipe:1"
        ]
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode != 0:
            message = result.stderr.decode("utf-8", errors="ignore").strip()
            raise RuntimeError(message or "Не удалось декодировать аудио")
        raw = np.frombuffer(result.stdout, dtype=np.float32)
        if channels > 1:
            frame_count = len(raw) // channels
            raw = raw[:frame_count * channels].reshape(frame_count, channels)
        else:
            raw = raw.reshape(-1, 1)
        return raw.astype(np.float32, copy=False), int(sample_rate)

    def _save_audio_to_path(self, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".wav":
            wavfile.write(file_path, self.sample_rate, self._float_to_int16(self.audio_data))
            return
        if shutil.which("ffmpeg") is None:
            raise RuntimeError("Для сохранения в этот формат установите ffmpeg")
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as temp_file:
                temp_path = temp_file.name
            wavfile.write(temp_path, self.sample_rate, self._float_to_int16(self.audio_data))
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", temp_path, file_path]
            result = subprocess.run(cmd, capture_output=True)
            if result.returncode != 0:
                message = result.stderr.decode("utf-8", errors="ignore").strip()
                raise RuntimeError(message or "Ошибка ffmpeg при сохранении")
        finally:
            if temp_path and os.path.exists(temp_path):
                os.remove(temp_path)

    def _load_file(self):
        try:
            audio, sample_rate = self._load_audio(self.file_path)
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось открыть файл:\n{str(e)}")
            self.close()
            return
        if audio.size == 0 or len(audio) < 2:
            QMessageBox.warning(self, "Ошибка", "Файл слишком короткий для обрезки")
            self.close()
            return
        self.audio_data = audio
        self.sample_rate = sample_rate
        self.display_waveform = np.mean(self.audio_data, axis=1).astype(np.float32, copy=False)
        self.timeline.set_audio(self.display_waveform, self.sample_rate)
        self._refresh_ui_state()

    def _on_selection_changed(self, start, end):
        self._refresh_ui_state()

    def _on_playhead_changed(self, sample):
        self._refresh_ui_state()

    def _refresh_ui_state(self):
        total = len(self.audio_data) if self.audio_data is not None else 0
        if total <= 0:
            self.info_label.setText("")
            self.cut_btn.setEnabled(False)
            self.play_btn.setEnabled(False)
            self.play_selected_btn.setEnabled(False)
            self.undo_btn.setEnabled(False)
            self.save_btn.setEnabled(False)
            self.left_border_slider.setEnabled(False)
            self.right_border_slider.setEnabled(False)
            self.left_time_spin.setEnabled(False)
            self.right_time_spin.setEnabled(False)
            self.play_time_spin.setEnabled(False)
            return
        start = self.timeline.selection_start
        end = self.timeline.selection_end
        play = self.timeline.playhead_sample
        self.info_label.setText(
            f"Длительность: {self._format_time(total)} | "
            f"Выделение: {self._format_time(start)} → {self._format_time(end)} | "
            f"Позиция: {self._format_time(play)}"
        )
        valid_selection = end > start
        self.cut_btn.setEnabled(valid_selection and total > 1)
        self.play_btn.setEnabled(play < total)
        self.play_selected_btn.setEnabled(valid_selection)
        self.undo_btn.setEnabled(len(self.undo_stack) > 0)
        self.save_btn.setEnabled(True)
        self._sync_controls = True
        max_sample = total - 1
        self.left_border_slider.setEnabled(True)
        self.right_border_slider.setEnabled(True)
        self.left_time_spin.setEnabled(True)
        self.right_time_spin.setEnabled(True)
        self.play_time_spin.setEnabled(True)
        self.left_border_slider.setRange(0, max_sample)
        self.right_border_slider.setRange(1, total)
        self.left_border_slider.setValue(start)
        self.right_border_slider.setValue(end)
        total_seconds = self._sample_to_seconds(total)
        self.left_time_spin.setRange(0.0, total_seconds)
        self.right_time_spin.setRange(0.0, total_seconds)
        self.play_time_spin.setRange(0.0, total_seconds)
        self.left_time_spin.setValue(self._sample_to_seconds(start))
        self.right_time_spin.setValue(self._sample_to_seconds(end))
        self.play_time_spin.setValue(self._sample_to_seconds(play))
        self._sync_controls = False

    def _on_left_border_slider_changed(self, value):
        if self._sync_controls or self.audio_data is None:
            return
        end = self.timeline.selection_end
        if value >= end:
            value = max(0, end - 1)
        self.timeline.set_selection(value, end, emit_signal=True)

    def _on_right_border_slider_changed(self, value):
        if self._sync_controls or self.audio_data is None:
            return
        start = self.timeline.selection_start
        if value <= start:
            value = min(len(self.audio_data), start + 1)
        self.timeline.set_selection(start, value, emit_signal=True)

    def _on_left_time_changed(self, seconds):
        if self._sync_controls or self.audio_data is None:
            return
        total = len(self.audio_data)
        start = self._seconds_to_sample(seconds, total)
        end = self.timeline.selection_end
        if start >= end:
            start = max(0, end - 1)
        self.timeline.set_selection(start, end, emit_signal=True)

    def _on_right_time_changed(self, seconds):
        if self._sync_controls or self.audio_data is None:
            return
        total = len(self.audio_data)
        end = self._seconds_to_sample(seconds, total)
        start = self.timeline.selection_start
        if end <= start:
            end = min(total, start + 1)
        self.timeline.set_selection(start, end, emit_signal=True)

    def _on_play_time_changed(self, seconds):
        if self._sync_controls or self.audio_data is None:
            return
        total = len(self.audio_data)
        sample = self._seconds_to_sample(seconds, total)
        if sample >= total:
            sample = total - 1
        self.timeline.set_playhead(sample, emit_signal=True)

    def _push_undo(self):
        self.undo_stack.append((
            self.audio_data.copy(),
            self.timeline.selection_start,
            self.timeline.selection_end,
            self.timeline.playhead_sample,
            self.timeline.view_start,
            self.timeline.view_samples
        ))
        if len(self.undo_stack) > 20:
            self.undo_stack.pop(0)

    def cut_selection(self):
        if self.audio_data is None:
            return
        start = self.timeline.selection_start
        end = self.timeline.selection_end
        if end <= start:
            return
        if len(self.audio_data) - (end - start) < 2:
            QMessageBox.warning(self, "Ошибка", "После обрезки файл станет слишком коротким")
            return
        self.stop_playback()
        self._push_undo()
        self.audio_data = np.concatenate([self.audio_data[:start], self.audio_data[end:]], axis=0)
        self.display_waveform = np.mean(self.audio_data, axis=1).astype(np.float32, copy=False)
        self.timeline.set_audio(self.display_waveform, self.sample_rate)
        new_start = min(start, len(self.audio_data) - 1)
        new_end = min(len(self.audio_data), new_start + max(1, int(self.sample_rate * 0.5)))
        self.timeline.set_selection(new_start, max(new_start + 1, new_end), emit_signal=True)
        self.timeline.set_playhead(new_start, emit_signal=True)
        self._refresh_ui_state()

    def undo_cut(self):
        if not self.undo_stack:
            return
        self.stop_playback()
        audio, sel_start, sel_end, playhead, view_start, view_samples = self.undo_stack.pop()
        self.audio_data = audio
        self.display_waveform = np.mean(self.audio_data, axis=1).astype(np.float32, copy=False)
        self.timeline.set_audio(self.display_waveform, self.sample_rate)
        self.timeline.set_selection(sel_start, sel_end, emit_signal=True)
        self.timeline.set_playhead(playhead, emit_signal=True)
        self.timeline.set_view(view_start, view_samples)
        self._refresh_ui_state()

    def _play_range(self, start, end):
        if self.audio_data is None:
            return
        total = len(self.audio_data)
        start = int(max(0, min(start, total - 1)))
        end = int(max(start + 1, min(end, total)))
        segment = self.audio_data[start:end]
        self.stop_playback()
        try:
            sd.play(segment, self.sample_rate)
        except Exception as e:
            QMessageBox.warning(self, "Ошибка", f"Не удалось начать воспроизведение:\n{str(e)}")
            return
        self.is_playing = True
        self.play_start_sample = start
        self.play_end_sample = end
        self.play_started_monotonic = time.monotonic()
        self.playback_timer.start(30)
        self.timeline.set_playhead(start, emit_signal=True)

    def play_all_from_playhead(self):
        if self.audio_data is None:
            return
        total = len(self.audio_data)
        self._play_range(self.timeline.playhead_sample, total)

    def play_selected(self):
        if self.audio_data is None:
            return
        self._play_range(self.timeline.selection_start, self.timeline.selection_end)

    def _update_playhead_during_playback(self):
        if not self.is_playing:
            return
        elapsed = max(0.0, time.monotonic() - self.play_started_monotonic)
        sample = self.play_start_sample + int(elapsed * self.sample_rate)
        if sample >= self.play_end_sample:
            self.stop_playback()
            self.timeline.set_playhead(self.play_end_sample - 1, emit_signal=True)
            return
        self.timeline.set_playhead(sample, emit_signal=True)

    def stop_playback(self):
        if self.is_playing:
            sd.stop()
        self.is_playing = False
        self.playback_timer.stop()

    def save_audio(self):
        if self.audio_data is None:
            return
        src_base, src_ext = os.path.splitext(self.file_path)
        default_path = f"{src_base}_trimmed{src_ext if src_ext else '.wav'}"
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить обрезанный файл",
            default_path,
            "Media Files (*.wav *.mp3 *.m4a *.flac *.ogg *.aac *.mp4 *.mov *.mkv *.webm *.avi);;All Files (*)"
        )
        if not out_path:
            return
        try:
            self._save_audio_to_path(out_path)
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось сохранить файл:\n{str(e)}")
            return
        self.file_path = os.path.abspath(out_path)
        self.file_label.setText(self.file_path)
        self.app.filename_edit.setText(self.file_path)
        self.app.last_filename = self.file_path
        QMessageBox.information(self, "Готово", f"Файл сохранён:\n{self.file_path}")

    def closeEvent(self, event):
        self.stop_playback()
        super().closeEvent(event)

class DictaphoneApp(QWidget):
    def __init__(self):
        super().__init__()
        self.recording = []
        self.is_recording = False
        self.is_paused = False
        self.sample_rate = 44100
        self.selected_input_device = None
        self.selected_input_device_name = "Системный по умолчанию"
        self.convert_format = "mp3"
        self.convert_quality = "max"
        self.convert_format_actions = {}
        self.convert_quality_actions = {}
        self.convert_quality_labels = {
            "low": "Низкое",
            "standard": "Стандарт",
            "high": "Высокое",
            "max": "Максимум"
        }
        
        # Silence detection
        self.silence_detection_enabled = True
        self.silence_threshold = 0.01  # Amplitude threshold for silence
        self.silence_duration_limit = 3  # seconds
        self.silence_counter = 0
        self.last_filename = None
        
        # Transcription
        self.transcription_thread = None
        self.transcription_health_monitor = WindowsHealthMonitor()
        self.transcription_watchdog_timeout_seconds = max(420, TranscriptionThread.CHUNK_SECONDS * 2)
        self.transcription_max_auto_restarts = 6
        self.transcription_auto_restart_count = 0
        self.transcription_last_activity_monotonic = None
        self.transcription_started_monotonic = None
        self.transcription_current_phase = "Ожидание"
        self.transcription_current_file = None
        self.transcription_current_config = {}
        self.transcription_last_checkpoint_offset = 0.0
        self.transcription_last_chunk_offset = 0.0
        self.transcription_accumulated_text = ""
        self.transcription_resume_prefix_text = ""
        self.transcription_pending_separator = False
        self.transcription_detected_hallucination_offset = None
        self.transcription_watchdog_in_recovery = False
        self.transcription_stop_requested = False
        self.transcription_last_error = ""
        self.transcription_checkpoint_status = "idle"
        self.transcription_checkpoint_path = None
        self.transcription_output_path = None
        self.transcription_playback_audio_data = None
        self.transcription_playback_sample_rate = 0
        self.transcription_playback_source_path = None
        self.transcription_playback_is_playing = False
        self.transcription_playback_is_paused = False
        self.transcription_playback_start_sample = 0
        self.transcription_playback_end_sample = 0
        self.transcription_playback_pause_sample = 0
        self.transcription_playback_started_monotonic = 0.0
        self._recording_started_monotonic = None
        self._recording_elapsed_seconds = 0.0
        self.trim_window = None
        
        self.init_ui()
        self.setup_hotkeys()
        self.setup_tray_icon()
        
    def init_ui(self):
        self.setWindowTitle('Диктофон Pro')
        self.setGeometry(300, 300, 450, 200)
        self.setStyleSheet(
            "QWidget { background-color: #101010; color: #d8ffd8; font-family: Tahoma; font-size: 11px; }"
            "QGroupBox { border: 1px solid #2a2a2a; margin-top: 10px; padding: 8px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #7CFF00; }"
            "QPushButton { background-color: #1b1b1b; border: 1px solid #3a3a3a; padding: 6px 10px; }"
            "QPushButton:hover { border-color: #7CFF00; }"
            "QPushButton:pressed { background-color: #0f0f0f; }"
            "QPushButton:disabled { color: #666666; border-color: #222222; }"
            "QPushButton[iconBtn=\"true\"] { padding: 0px; font-size: 20px; }"
            "QPushButton#recordBtn[mode=\"record\"] { color: #ff2a2a; font-weight: bold; font-size: 22px; }"
            "QPushButton#recordBtn[mode=\"pause\"] { color: #d8ffd8; font-weight: bold; font-size: 22px; }"
            "QPushButton#recordBtn[mode=\"resume\"] { color: #7CFF00; font-weight: bold; font-size: 22px; }"
            "QPushButton#stopBtn { color: #ff2a2a; font-weight: bold; }"
            "QPushButton#cancelBtn { color: #ff6a6a; font-weight: bold; }"
            "QToolButton { background-color: #1b1b1b; border: 1px solid #3a3a3a; padding: 0px; font-size: 20px; }"
            "QToolButton:hover { border-color: #7CFF00; }"
            "QLineEdit, QTextEdit, QComboBox { background-color: #0b0b0b; border: 1px solid #2a2a2a; color: #d8ffd8; }"
            "QComboBox::drop-down { border-left: 1px solid #2a2a2a; }"
            "QProgressBar { border: 1px solid #2a2a2a; background: #0b0b0b; text-align: center; }"
            "QProgressBar::chunk { background-color: #7CFF00; }"
            "QLabel#timerLabel { color: #7CFF00; font-size: 18px; font-weight: bold; }"
        )
        
        # Main layout
        main_layout = QVBoxLayout()
        
        top_bar_layout = QHBoxLayout()

#        top_bar_layout.addWidget(self.timer_label)

#        top_bar_layout.addStretch(1)

        file_layout = QHBoxLayout()

        self.open_file_btn = QPushButton('📁', self)
        self.open_file_btn.setToolTip("Выбрать файл (фокус на текущем)")
        self.open_file_btn.setFixedSize(44, 30)
        self.open_file_btn.setProperty("iconBtn", True)
        file_layout.addWidget(self.open_file_btn)

        self.filename_edit = QLineEdit()
        self.filename_edit.setPlaceholderText("Имя файла...")
        self.filename_edit.setReadOnly(True)
        self.filename_edit.setContextMenuPolicy(Qt.CustomContextMenu)
        self.filename_edit.customContextMenuRequested.connect(self.show_filename_context_menu)
        file_layout.addWidget(self.filename_edit)

        self.play_btn = QToolButton()
        self.play_btn.setText("▶")
        self.play_btn.setToolTip("Воспроизвести выбранный файл")
        self.play_btn.clicked.connect(self.play_selected_file)
        file_layout.addWidget(self.play_btn)

        self.trim_btn = QToolButton()
        self.trim_btn.setText("✂")
        self.trim_btn.setToolTip("Открыть окно обрезки")
        self.trim_btn.clicked.connect(self.open_trim_window)
        file_layout.addWidget(self.trim_btn)

        top_bar_layout.addLayout(file_layout)
        main_layout.addLayout(top_bar_layout)

        self.recording_group = QGroupBox("Запись — Готов к записи")
        recording_layout = QHBoxLayout()
        self.timer_label = QLabel("00:00", self)
        self.timer_label.setObjectName("timerLabel")
        self.timer_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        recording_layout.addWidget(self.timer_label)    

        self.sample_rate_combo = QComboBox()
        self.sample_rate_combo.addItems(["8000", "16000", "22050", "32000", "44100", "48000"])
        self.sample_rate_combo.setCurrentText("44100")
        self.sample_rate_combo.currentTextChanged.connect(self.update_sample_rate)
        recording_layout.addWidget(self.sample_rate_combo)
        recording_layout.addWidget(QLabel("Hz"))

        self.open_silence_btn = QPushButton('🔇', self)
        self.open_silence_btn.setToolTip("Окно детекции тишины")
        self.open_silence_btn.setFixedSize(24, 24)
        self.open_silence_btn.setProperty("iconBtn", True)
        recording_layout.addWidget(self.open_silence_btn)

        self.silence_checkbox = QCheckBox("pause on silence")
        self.silence_checkbox.setChecked(True)
        self.silence_checkbox.stateChanged.connect(self.toggle_silence_detection)
        recording_layout.addWidget(self.silence_checkbox)

        self.open_transcription_btn = QPushButton('📝', self)
        self.open_transcription_btn.setToolTip("Окно транскрипции")
        self.open_transcription_btn.setFixedSize(24, 24)
        self.open_transcription_btn.setProperty("iconBtn", True)
        recording_layout.addWidget(self.open_transcription_btn)


        self.recording_group.setLayout(recording_layout)
        main_layout.addWidget(self.recording_group)

        self.silence_window = SilenceSettingsWindow(self)
        self.silence_window.setStyleSheet(self.styleSheet())
        self.silence_spinbox = self.silence_window.silence_spinbox
        self.silence_threshold_spin = self.silence_window.silence_threshold_spin

        self.transcription_window = TranscriptionWindow(self)
        self.transcription_window.setStyleSheet(self.styleSheet())
        self.model_combo = self.transcription_window.model_combo
        self.language_combo = self.transcription_window.language_combo
        self.temperature_spin = self.transcription_window.temperature_spin
        self.beam_spin = self.transcription_window.beam_spin
        self.initial_prompt_edit = self.transcription_window.initial_prompt_edit
        self.translate_checkbox = self.transcription_window.translate_checkbox
        self.transcribe_btn = self.transcription_window.transcribe_btn
        self.transcription_progress = self.transcription_window.transcription_progress
        self.transcription_text = self.transcription_window.transcription_text
        self.transcription_play_from_offset_btn = self.transcription_window.play_from_offset_btn
        self.transcription_pause_playback_btn = self.transcription_window.pause_playback_btn
        self.transcription_stop_playback_btn = self.transcription_window.stop_playback_btn
        self.transcription_playback_status_label = self.transcription_window.playback_status_label
        
        self.setLayout(main_layout)

        bottom_buttons = QHBoxLayout()

        self.record_btn = QPushButton('●', self)
        self.record_btn.setObjectName("recordBtn")
        self.record_btn.setToolTip("Начать запись (Ctrl+Alt+R)")
        self.record_btn.setFixedSize(44, 30)
        self.record_btn.setProperty("iconBtn", True)
        self.record_btn.setProperty("mode", "record")
        self.record_btn.setContextMenuPolicy(Qt.CustomContextMenu)
        self.record_btn.customContextMenuRequested.connect(self.show_record_context_menu)
        bottom_buttons.addWidget(self.record_btn)

        self.stop_btn = QPushButton('⏹', self)
        self.stop_btn.setObjectName("stopBtn")
        self.stop_btn.setToolTip("Сохранить и остановить (Ctrl+Alt+S)")
        self.stop_btn.setFixedSize(44, 30)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setProperty("iconBtn", True)
        bottom_buttons.addWidget(self.stop_btn)

        self.cancel_btn = QPushButton('✖', self)
        self.cancel_btn.setObjectName("cancelBtn")
        self.cancel_btn.setToolTip("Отменить запись без сохранения")
        self.cancel_btn.setFixedSize(44, 30)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setProperty("iconBtn", True)
        bottom_buttons.addWidget(self.cancel_btn)



#mp3

        self.convert_mp3_btn = QPushButton('♫', self)
        self.convert_mp3_btn.setToolTip("Конвертировать выбранный/последний файл в MP3")
        self.convert_mp3_btn.setFixedSize(44, 30)
        self.convert_mp3_btn.setProperty("iconBtn", True)
        self.convert_mp3_btn.setContextMenuPolicy(Qt.CustomContextMenu)
        self.convert_mp3_btn.customContextMenuRequested.connect(self.show_convert_context_menu)
        bottom_buttons.addWidget(self.convert_mp3_btn)

        bottom_buttons.addStretch(1)
        main_layout.addLayout(bottom_buttons)
        
        # Button connections
        self.record_btn.clicked.connect(self.record_button_clicked)
        self.stop_btn.clicked.connect(self.stop_recording)
        self.cancel_btn.clicked.connect(self.cancel_recording)
        self.convert_mp3_btn.clicked.connect(self.convert_to_mp3)
        self.open_transcription_btn.clicked.connect(self.show_transcription_window)
        self.open_silence_btn.clicked.connect(self.show_silence_window)
        self.open_file_btn.clicked.connect(self.browse_audio_file)
        self._init_convert_context_menu()
        self._update_convert_tooltip()
        self._update_record_tooltip()
        
        # Timer for UI updates
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_status)
        self.timer.start(500)

        # Проверка доступности Whisper отложена, чтобы не тормозить старт
        QTimer.singleShot(100, self._check_whisper_availability)

        self.transcription_watchdog_timer = QTimer(self)
        self.transcription_watchdog_timer.timeout.connect(self.check_transcription_watchdog)
        self.transcription_watchdog_timer.start(2000)

        self.transcription_diagnostics_timer = QTimer(self)
        self.transcription_diagnostics_timer.timeout.connect(self.update_transcription_diagnostics)
        self.transcription_diagnostics_timer.start(2000)
        self.transcription_playback_timer = QTimer(self)
        self.transcription_playback_timer.timeout.connect(self._update_transcription_playback)
        self.transcription_playback_timer.start(120)
        self.update_transcription_diagnostics()
    
    def setup_hotkeys(self):
        # Глобальные горячие клавиши
        keyboard.add_hotkey('ctrl+alt+r', self.start_recording)
        keyboard.add_hotkey('ctrl+alt+p', self.pause_recording)
        keyboard.add_hotkey('ctrl+alt+s', self.stop_recording)
        keyboard.add_hotkey('ctrl+alt+l', self.open_live_transcribe)
    
    def setup_tray_icon(self):
        self.tray_icon = QSystemTrayIcon(self)
        # Use default icon if microphone.ico not found
        try:
            self.tray_icon.setIcon(QIcon('microphone.ico'))
        except:
            self.tray_icon.setIcon(self.style().standardIcon(self.style().SP_ComputerIcon))
        
        tray_menu = QMenu()
        show_action = tray_menu.addAction("Показать")
        show_action.triggered.connect(self.show)
        
        exit_action = tray_menu.addAction("Выход")
        exit_action.triggered.connect(self.close_app)
        
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.show()
        self.tray_icon.setToolTip("Диктофон Pro - Готов к записи")
    
    def get_active_window_title(self):
        try:
            return win32gui.GetWindowText(win32gui.GetForegroundWindow())
        except:
            return "unknown"

    def record_button_clicked(self):
        if not self.is_recording:
            self.start_recording()
            return
        self.pause_recording()

    def show_record_context_menu(self, pos):
        menu = QMenu(self)
        device_menu = menu.addMenu("Микрофон")
        action_group = QActionGroup(self)
        action_group.setExclusive(True)

        default_action = device_menu.addAction("Системный по умолчанию")
        default_action.setCheckable(True)
        default_action.setData(None)
        default_action.setChecked(self.selected_input_device is None)
        default_action.triggered.connect(self._on_input_device_selected)
        action_group.addAction(default_action)

        try:
            devices = sd.query_devices()
        except Exception as e:
            QMessageBox.warning(self, "Ошибка", f"Не удалось получить список микрофонов: {str(e)}")
            return

        for index, device in enumerate(devices):
            if int(device.get("max_input_channels", 0)) <= 0:
                continue
            name = device.get("name", f"Устройство {index}")
            action = device_menu.addAction(name)
            action.setCheckable(True)
            action.setData((index, name))
            action.setChecked(self.selected_input_device == index)
            action.triggered.connect(self._on_input_device_selected)
            action_group.addAction(action)

        menu.exec_(self.record_btn.mapToGlobal(pos))

    def _on_input_device_selected(self):
        action = self.sender()
        if not action:
            return
        payload = action.data()
        if payload is None:
            self.selected_input_device = None
            self.selected_input_device_name = "Системный по умолчанию"
        else:
            self.selected_input_device, self.selected_input_device_name = payload
        self._update_record_tooltip()

    def _update_record_tooltip(self):
        self.record_btn.setToolTip(
            f"Начать запись (Ctrl+Alt+R)\nМикрофон: {self.selected_input_device_name}"
        )
    
    def start_recording(self):
        if not self.is_recording:
            self.recording = []
            self.silence_counter = 0
            self._recording_elapsed_seconds = 0.0
            self._recording_started_monotonic = time.monotonic()
            stream_kwargs = {
                "samplerate": self.sample_rate,
                "channels": 1,
                "callback": self.audio_callback
            }
            if self.selected_input_device is not None:
                stream_kwargs["device"] = self.selected_input_device
            try:
                self.stream = sd.InputStream(**stream_kwargs)
            except Exception as e:
                QMessageBox.critical(self, "Ошибка", f"Не удалось открыть микрофон: {str(e)}")
                self._recording_started_monotonic = None
                self._recording_elapsed_seconds = 0.0
                return
            self.stream.start()
            self.is_recording = True
            self.is_paused = False
            
            self.update_buttons()
            self.update_status()
            
            self.tray_icon.showMessage(
                "Диктофон", 
                "Запись начата", 
                QSystemTrayIcon.Information, 
                2000
            )
    
    def audio_callback(self, indata, frames, time, status):
        if self.is_recording and not self.is_paused:
            # Check for silence if enabled
            if self.silence_detection_enabled:
                amplitude = np.max(np.abs(indata))
                if amplitude < self.silence_threshold:
                    self.silence_counter += frames / self.sample_rate
                    if self.silence_counter >= self.silence_duration_limit:
                        # Auto-pause on prolonged silence
                        self.is_paused = True
                        return
                else:
                    self.silence_counter = 0
            
            self.recording.append(indata.copy())
    
    def pause_recording(self):
        if self.is_recording:
            if not self.is_paused and self._recording_started_monotonic is not None:
                self._recording_elapsed_seconds += time.monotonic() - self._recording_started_monotonic
                self._recording_started_monotonic = None
            self.is_paused = not self.is_paused
            if not self.is_paused and self._recording_started_monotonic is None:
                self._recording_started_monotonic = time.monotonic()
            self.update_buttons()
            self.update_status()
            
            message = "Запись приостановлена" if self.is_paused else "Запись продолжена"
            self.tray_icon.showMessage(
                "Диктофон", 
                message, 
                QSystemTrayIcon.Information, 
                2000
            )
    
    def stop_recording(self):
        if self.is_recording:
            if self._recording_started_monotonic is not None:
                self._recording_elapsed_seconds += time.monotonic() - self._recording_started_monotonic
                self._recording_started_monotonic = None
            self.stream.stop()
            self.stream.close()
            self.is_recording = False
            self.save_recording()
            self._recording_elapsed_seconds = 0.0
            
            self.update_buttons()
            self.update_status()
            
            self.tray_icon.showMessage(
                "Диктофон", 
                "Запись сохранена", 
                QSystemTrayIcon.Information, 
                2000
            )

    def cancel_recording(self):
        if self.is_recording:
            if self._recording_started_monotonic is not None:
                self._recording_elapsed_seconds += time.monotonic() - self._recording_started_monotonic
                self._recording_started_monotonic = None
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.is_recording = False
            self.is_paused = False
            self.silence_counter = 0
            self.recording = []
            self._recording_elapsed_seconds = 0.0
            self.update_buttons()
            self.update_status()
            self.tray_icon.showMessage(
                "Диктофон",
                "Запись отменена",
                QSystemTrayIcon.Information,
                2000
            )
    
    def save_recording(self):
        if self.recording:
            audio_data = np.concatenate(self.recording, axis=0)
            
            # Формируем имя файла с timestamp и именем активного окна
            timestamp = QDateTime.currentDateTime().toString("yyyyMMdd_hhmmss")
            window_title = self.get_active_window_title().replace(" ", "_")[:50]
            filename = f"recording_{timestamp}_{window_title}.wav"
            
            wavfile.write(filename, self.sample_rate, audio_data)
            self.last_filename = filename
            print(f"Запись сохранена как {filename}")
            self.filename_edit.setText(os.path.abspath(filename))
    
    def update_buttons(self):
        self.record_btn.setEnabled(True)
        self.stop_btn.setEnabled(self.is_recording)
        self.cancel_btn.setEnabled(self.is_recording)

        if not self.is_recording:
            self.record_btn.setText("●")
            self.record_btn.setProperty("mode", "record")
        elif self.is_paused:
            self.record_btn.setText("▶")
            self.record_btn.setProperty("mode", "resume")
        else:
            self.record_btn.setText("⏸")
            self.record_btn.setProperty("mode", "pause")

        self.record_btn.style().unpolish(self.record_btn)
        self.record_btn.style().polish(self.record_btn)

    def show_transcription_window(self):
        self.transcription_window.refresh_file_display()
        self.transcription_window.show()
        self.transcription_window.raise_()
        self.transcription_window.activateWindow()

    def show_silence_window(self):
        self.silence_window.show()
        self.silence_window.raise_()
        self.silence_window.activateWindow()
    
    def toggle_silence_detection(self, state):
        self.silence_detection_enabled = state == Qt.Checked
        
    def update_silence_duration(self, value):
        self.silence_duration_limit = value
    
    def update_silence_threshold(self, value):
        self.silence_threshold = value
    
    def update_sample_rate(self, value):
        self.sample_rate = int(value)

    def _normalize_audio_to_float32(self, data):
        if np.issubdtype(data.dtype, np.floating):
            arr = data.astype(np.float32)
            max_abs = np.max(np.abs(arr)) if arr.size else 0.0
            if max_abs > 1.0:
                arr = arr / max_abs
            return arr
        if np.issubdtype(data.dtype, np.integer):
            info = np.iinfo(data.dtype)
            scale = float(max(abs(info.min), info.max))
            return data.astype(np.float32) / scale
        return data.astype(np.float32)

    def _probe_audio_stream(self, file_path):
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate,channels",
            "-of", "default=noprint_wrappers=1:nokey=1",
            file_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            message = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(message or "Не удалось получить параметры аудио")
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if len(lines) < 2:
            raise RuntimeError("ffprobe вернул неполные данные")
        sample_rate = int(lines[0])
        channels = int(lines[1])
        if sample_rate <= 0 or channels <= 0:
            raise RuntimeError("Некорректные параметры аудио")
        return sample_rate, channels

    def _load_audio_for_transcription_playback(self, file_path):
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".wav":
            sample_rate, data = wavfile.read(file_path)
            arr = self._normalize_audio_to_float32(data)
            if arr.ndim == 1:
                arr = arr[:, np.newaxis]
            return arr, int(sample_rate)
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            raise RuntimeError("Для воспроизведения сжатых аудио/видео файлов установите ffmpeg и ffprobe")
        sample_rate, channels = self._probe_audio_stream(file_path)
        cmd = [
            "ffmpeg", "-v", "error", "-i", file_path,
            "-f", "f32le", "-acodec", "pcm_f32le",
            "-ac", str(channels), "-ar", str(sample_rate),
            "pipe:1"
        ]
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode != 0:
            message = result.stderr.decode("utf-8", errors="ignore").strip()
            raise RuntimeError(message or "Не удалось декодировать аудио")
        raw = np.frombuffer(result.stdout, dtype=np.float32)
        if channels > 1:
            frame_count = len(raw) // channels
            raw = raw[:frame_count * channels].reshape(frame_count, channels)
        else:
            raw = raw.reshape(-1, 1)
        return raw.astype(np.float32, copy=False), int(sample_rate)

    def _sample_to_seconds_generic(self, sample, sample_rate):
        if sample_rate <= 0:
            return 0.0
        return max(0.0, float(sample) / float(sample_rate))

    def _seconds_to_sample_generic(self, seconds, sample_rate, total):
        sample = int(round(max(0.0, float(seconds or 0.0)) * max(1, int(sample_rate))))
        if total <= 0:
            return 0
        return max(0, min(sample, total - 1))

    def _current_transcription_playback_sample(self):
        if self.transcription_playback_is_playing:
            elapsed = max(0.0, time.monotonic() - self.transcription_playback_started_monotonic)
            sample = self.transcription_playback_start_sample + int(elapsed * self.transcription_playback_sample_rate)
            return max(
                self.transcription_playback_start_sample,
                min(sample, max(self.transcription_playback_start_sample, self.transcription_playback_end_sample - 1)),
            )
        if self.transcription_playback_is_paused:
            return int(self.transcription_playback_pause_sample)
        return 0

    def _set_transcription_playback_status(self, status_text, position_seconds=None):
        self.transcription_window.update_playback_controls(
            self.transcription_playback_is_playing,
            self.transcription_playback_is_paused,
            position_seconds,
            status_text,
        )

    def _ensure_transcription_playback_audio_loaded(self, file_path):
        abs_path = os.path.abspath(file_path)
        if self.transcription_playback_source_path == abs_path and self.transcription_playback_audio_data is not None:
            return True
        self._set_transcription_playback_status("Воспроизведение: загрузка аудио...", None)
        QApplication.processEvents()
        try:
            audio_data, sample_rate = self._load_audio_for_transcription_playback(abs_path)
        except Exception as e:
            self.transcription_playback_audio_data = None
            self.transcription_playback_sample_rate = 0
            self.transcription_playback_source_path = None
            self._set_transcription_playback_status("Воспроизведение: ошибка загрузки", None)
            QMessageBox.critical(self.transcription_window, "Ошибка", f"Не удалось открыть файл для воспроизведения:\n{str(e)}")
            return False
        self.transcription_playback_audio_data = audio_data
        self.transcription_playback_sample_rate = int(sample_rate)
        self.transcription_playback_source_path = abs_path
        return True

    def _start_transcription_playback(self, file_path, start_sample):
        total = len(self.transcription_playback_audio_data) if self.transcription_playback_audio_data is not None else 0
        if total <= 1:
            QMessageBox.warning(self.transcription_window, "Ошибка", "Файл слишком короткий для воспроизведения")
            return False
        start_sample = max(0, min(int(start_sample), total - 1))
        segment = self.transcription_playback_audio_data[start_sample:total]
        if segment.size == 0:
            QMessageBox.warning(self.transcription_window, "Ошибка", "Нечего воспроизводить с этой позиции")
            return False
        if self.trim_window:
            try:
                self.trim_window.stop_playback()
            except Exception:
                pass
        try:
            sd.play(segment, self.transcription_playback_sample_rate)
        except Exception as e:
            QMessageBox.warning(self.transcription_window, "Ошибка", f"Не удалось начать воспроизведение:\n{str(e)}")
            return False
        self.transcription_playback_is_playing = True
        self.transcription_playback_is_paused = False
        self.transcription_playback_start_sample = start_sample
        self.transcription_playback_end_sample = total
        self.transcription_playback_pause_sample = start_sample
        self.transcription_playback_started_monotonic = time.monotonic()
        seconds = self._sample_to_seconds_generic(start_sample, self.transcription_playback_sample_rate)
        self._set_transcription_playback_status(
            f"Воспроизведение: {format_seconds_compact(seconds)} / {os.path.basename(file_path)}",
            seconds,
        )
        return True

    def _finish_transcription_playback(self, status_text, position_seconds):
        try:
            sd.stop()
        except Exception:
            pass
        self.transcription_playback_is_playing = False
        self.transcription_playback_is_paused = False
        self.transcription_playback_start_sample = 0
        self.transcription_playback_end_sample = 0
        self.transcription_playback_pause_sample = 0
        self.transcription_playback_started_monotonic = 0.0
        self._set_transcription_playback_status(status_text, position_seconds)

    def play_transcription_from_offset(self):
        file_path = self.transcription_window.get_file_to_transcribe()
        if not file_path:
            file_path = self.transcription_window._choose_file() or None
            file_path = self.transcription_window.get_file_to_transcribe()
        if not file_path or not os.path.exists(file_path):
            QMessageBox.warning(self.transcription_window, "Ошибка", "Файл не выбран или не существует")
            return
        if not self._ensure_transcription_playback_audio_loaded(file_path):
            return
        self.stop_transcription_audio_playback(notify=False, reset_offset=False)
        total = len(self.transcription_playback_audio_data)
        start_seconds = self.transcription_window.get_start_offset()
        start_sample = self._seconds_to_sample_generic(start_seconds, self.transcription_playback_sample_rate, total)
        self._start_transcription_playback(file_path, start_sample)

    def pause_resume_transcription_playback(self):
        if self.transcription_playback_is_playing:
            current_sample = self._current_transcription_playback_sample()
            try:
                sd.stop()
            except Exception:
                pass
            self.transcription_playback_is_playing = False
            self.transcription_playback_is_paused = True
            self.transcription_playback_pause_sample = current_sample
            seconds = self._sample_to_seconds_generic(current_sample, self.transcription_playback_sample_rate)
            self._set_transcription_playback_status(
                f"Воспроизведение: пауза на {format_seconds_compact(seconds)}",
                seconds,
            )
            return
        if self.transcription_playback_is_paused and self.transcription_playback_source_path and os.path.exists(self.transcription_playback_source_path):
            self._start_transcription_playback(self.transcription_playback_source_path, self.transcription_playback_pause_sample)
            return
        self.play_transcription_from_offset()

    def stop_transcription_audio_playback(self, notify=True, reset_offset=True):
        if not self.transcription_playback_is_playing and not self.transcription_playback_is_paused:
            return False
        current_sample = self._current_transcription_playback_sample()
        seconds = self._sample_to_seconds_generic(current_sample, self.transcription_playback_sample_rate)
        self._finish_transcription_playback(
            f"Воспроизведение: остановлено на {format_seconds_compact(seconds)}",
            seconds if reset_offset else None,
        )
        if notify:
            self.tray_icon.showMessage(
                "Диктофон",
                f"Воспроизведение остановлено на {format_seconds_compact(seconds)}.",
                QSystemTrayIcon.Information,
                2500,
            )
        return True

    def _update_transcription_playback(self):
        if not self.transcription_playback_is_playing:
            return
        current_sample = self._current_transcription_playback_sample()
        if current_sample >= max(self.transcription_playback_start_sample, self.transcription_playback_end_sample - 1):
            end_seconds = self._sample_to_seconds_generic(
                self.transcription_playback_end_sample,
                self.transcription_playback_sample_rate,
            )
            self._finish_transcription_playback(
                "Воспроизведение: конец файла",
                end_seconds,
            )
            return
        seconds = self._sample_to_seconds_generic(current_sample, self.transcription_playback_sample_rate)
        self._set_transcription_playback_status(
            f"Воспроизведение: {format_seconds_compact(seconds)} / {os.path.basename(self.transcription_playback_source_path or '')}",
            seconds,
        )

    def _transcription_paths(self, audio_path):
        base_name = os.path.splitext(audio_path)[0]
        return f"{base_name}.txt", f"{base_name}.transcription_state.json"

    def read_transcription_checkpoint(self, audio_path):
        if not audio_path:
            return None
        _, checkpoint_path = self._transcription_paths(audio_path)
        if not os.path.exists(checkpoint_path):
            return None
        try:
            with open(checkpoint_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return None
        expected = os.path.abspath(audio_path)
        actual = os.path.abspath(data.get("audio_path", audio_path))
        if actual != expected:
            return None
        return data

    def _write_transcription_checkpoint(self, audio_path, text, checkpoint_offset, status, error_message=""):
        if not audio_path:
            return
        txt_path, checkpoint_path = self._transcription_paths(audio_path)
        self.transcription_output_path = txt_path
        self.transcription_checkpoint_path = checkpoint_path
        self.transcription_checkpoint_status = status
        payload = {
            "version": 1,
            "audio_path": os.path.abspath(audio_path),
            "txt_path": os.path.abspath(txt_path),
            "status": status,
            "updated_at_epoch": time.time(),
            "updated_at_iso": QDateTime.currentDateTime().toString(Qt.ISODate),
            "checkpoint_offset_seconds": round(float(checkpoint_offset or 0.0), 3),
            "auto_restart_count": int(self.transcription_auto_restart_count),
            "watchdog_timeout_seconds": int(self.transcription_watchdog_timeout_seconds),
            "phase": self.transcription_current_phase,
            "model_name": self.transcription_current_config.get("model_name", ""),
            "language": self.transcription_current_config.get("language", ""),
            "temperature": self.transcription_current_config.get("temperature", 0.0),
            "beam_size": self.transcription_current_config.get("beam_size", 0),
            "translate": bool(self.transcription_current_config.get("translate", False)),
            "text_length": len(text or ""),
        }
        if error_message:
            payload["error_message"] = error_message
            self.transcription_last_error = error_message
        else:
            self.transcription_last_error = ""
        try:
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(text or "")
            with open(checkpoint_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception as exc:
            self.transcription_last_error = f"Ошибка checkpoint: {str(exc)}"

    def _update_transcription_activity(self, phase=None, offset=None):
        self.transcription_last_activity_monotonic = time.monotonic()
        if phase:
            self.transcription_current_phase = phase
        if offset is not None:
            self.transcription_last_chunk_offset = float(offset)

    def _insert_transcription_separator(self):
        cursor = self.transcription_text.textCursor()
        cursor.movePosition(cursor.End)
        current_text = self.transcription_text.toPlainText()
        if current_text and not current_text.endswith("\n"):
            cursor.insertText("\n")
        cursor.insertText("\n--- продолжение ---\n\n")
        self.transcription_text.setTextCursor(cursor)

    def _prepare_transcription_ui(self, prev_text):
        self.transcription_progress.setVisible(True)
        self.transcription_progress.setRange(0, 0)
        self.transcribe_btn.setEnabled(True)
        self.transcription_text.setPlaceholderText("Транскрипция в процессе...")
        if prev_text:
            self.transcription_text.setPlainText(prev_text)
            cursor = self.transcription_text.textCursor()
            cursor.movePosition(cursor.End)
            self.transcription_text.setTextCursor(cursor)
        else:
            self.transcription_text.clear()
        current_offset = self.transcription_last_checkpoint_offset if self.transcription_last_checkpoint_offset > 0 else 0.0
        self.transcription_window.set_running_info(current_offset)

    def _start_transcription_job(self, file_to_transcribe, start_offset, prev_text, auto_restart=False):
        if not auto_restart:
            self.transcription_auto_restart_count = 0
        model_name = self.model_combo.currentText()
        language = self.language_combo.currentText()
        temperature = self.temperature_spin.value()
        beam_size = self.beam_spin.value()
        initial_prompt = self.initial_prompt_edit.text()
        translate = self.translate_checkbox.isChecked()

        self.transcription_current_file = file_to_transcribe
        self.transcription_current_config = {
            "model_name": model_name,
            "language": language,
            "temperature": float(temperature),
            "beam_size": int(beam_size),
            "initial_prompt": initial_prompt,
            "translate": bool(translate),
        }
        self.transcription_started_monotonic = time.monotonic()
        self.transcription_watchdog_in_recovery = False
        self.transcription_detected_hallucination_offset = None
        self.transcription_last_checkpoint_offset = float(start_offset)
        self.transcription_resume_prefix_text = prev_text or ""
        self.transcription_accumulated_text = prev_text or ""
        self.transcription_pending_separator = bool(prev_text and start_offset > 0)
        self._update_transcription_activity("Подготовка транскрипции", start_offset)
        self._prepare_transcription_ui(prev_text)
        self._write_transcription_checkpoint(file_to_transcribe, self.transcription_accumulated_text, start_offset, "running")

        thread = TranscriptionThread(
            file_to_transcribe,
            model_name,
            language,
            temperature,
            beam_size,
            initial_prompt,
            translate,
            start_offset,
        )
        self.transcription_thread = thread
        thread.finished.connect(self.on_transcription_finished)
        thread.error.connect(self.on_transcription_error)
        thread.progress.connect(self.on_transcription_progress)
        thread.chunk_text.connect(self.on_transcription_chunk)
        thread.hallucination_at.connect(self.on_hallucination_detected)
        thread.activity.connect(self.on_transcription_activity)
        thread.start()
        self.update_transcription_diagnostics()

    def _restart_transcription_from_checkpoint(self, resume_offset, resume_text):
        if not self.transcription_current_file:
            self.transcription_watchdog_in_recovery = False
            return
        self.transcription_window.set_resume_checkpoint_info(
            resume_offset,
            resume_text,
            f"⚠ Watchdog: автоматическое продолжение с {format_seconds_compact(resume_offset)}.",
        )
        self._start_transcription_job(
            self.transcription_current_file,
            resume_offset,
            resume_text,
            auto_restart=True,
        )

    def stop_transcription(self, reason="Остановлено пользователем", status="stopped", notify=True):
        if not self.transcription_thread or not self.transcription_thread.isRunning():
            return False

        active_thread = self.transcription_thread
        self.transcription_stop_requested = True
        self.transcription_watchdog_in_recovery = True
        resume_offset = float(self.transcription_last_checkpoint_offset or 0.0)
        resume_text = self.transcription_accumulated_text or ""
        self.transcription_window._previous_text = resume_text
        self.transcription_current_phase = reason
        self._write_transcription_checkpoint(
            self.transcription_current_file,
            resume_text,
            resume_offset,
            status,
        )
        self.transcription_progress.setVisible(False)
        self.transcription_window.set_resume_checkpoint_info(
            resume_offset,
            resume_text,
            f"⏹ {reason}. Продолжить с {format_seconds_compact(resume_offset)}.",
        )
        self.transcribe_btn.setEnabled(True)
        self.transcription_started_monotonic = None
        self.transcription_last_activity_monotonic = None
        self.transcription_thread = None

        try:
            active_thread.requestInterruption()
            if not active_thread.wait(150):
                active_thread.terminate()
                active_thread.wait(2000)
        except Exception:
            pass

        self.transcription_watchdog_in_recovery = False
        self.update_transcription_diagnostics()
        if notify:
            self.tray_icon.showMessage(
                "Диктофон",
                f"{reason}. Сохранён checkpoint на {format_seconds_compact(resume_offset)}.",
                QSystemTrayIcon.Information,
                4000,
            )
        return True

    def check_transcription_watchdog(self):
        if self.transcription_watchdog_in_recovery:
            return
        if not self.transcription_thread or not self.transcription_thread.isRunning():
            return
        if self.transcription_last_activity_monotonic is None:
            return
        idle_seconds = time.monotonic() - self.transcription_last_activity_monotonic
        if idle_seconds < self.transcription_watchdog_timeout_seconds:
            return

        resume_offset = float(self.transcription_last_checkpoint_offset or 0.0)
        resume_text = self.transcription_accumulated_text or ""
        if self.transcription_auto_restart_count >= self.transcription_max_auto_restarts:
            self.transcription_watchdog_in_recovery = True
            self.transcription_current_phase = "Лимит автоперезапусков достигнут"
            self._write_transcription_checkpoint(
                self.transcription_current_file,
                resume_text,
                resume_offset,
                "error",
                "Watchdog: достигнут лимит автоперезапусков",
            )
            stuck_thread = self.transcription_thread
            self.transcription_thread = None
            if stuck_thread and stuck_thread.isRunning():
                stuck_thread.terminate()
                stuck_thread.wait(2000)
            self.transcription_progress.setVisible(False)
            self.transcribe_btn.setEnabled(True)
            self.transcription_started_monotonic = None
            self.transcription_last_activity_monotonic = None
            self.transcription_window.set_resume_checkpoint_info(
                resume_offset,
                resume_text,
                f"⚠ Watchdog остановил задачу после {self.transcription_auto_restart_count} автоперезапусков. Продолжите вручную с {format_seconds_compact(resume_offset)}.",
            )
            self.update_transcription_diagnostics()
            QMessageBox.warning(
                self.transcription_window,
                "Watchdog транскрипции",
                "Автовосстановление исчерпало лимит попыток. Текущий checkpoint сохранён, задачу можно продолжить вручную.",
            )
            return

        self.transcription_watchdog_in_recovery = True
        self.transcription_auto_restart_count += 1
        self.transcription_current_phase = f"Watchdog: перезапуск #{self.transcription_auto_restart_count}"
        self._write_transcription_checkpoint(
            self.transcription_current_file,
            resume_text,
            resume_offset,
            "watchdog_restart",
        )
        self.transcription_window.set_resume_checkpoint_info(
            resume_offset,
            resume_text,
            f"⚠ Нет активности {int(idle_seconds)} сек. Автопродолжение #{self.transcription_auto_restart_count} с {format_seconds_compact(resume_offset)}.",
        )
        self.tray_icon.showMessage(
            "Диктофон",
            f"Транскрипция зависла. Продолжаю с {format_seconds_compact(resume_offset)} (рестарт {self.transcription_auto_restart_count}).",
            QSystemTrayIcon.Warning,
            5000,
        )
        stuck_thread = self.transcription_thread
        self.transcription_thread = None
        if stuck_thread and stuck_thread.isRunning():
            stuck_thread.terminate()
            stuck_thread.wait(2000)
        QTimer.singleShot(250, lambda: self._restart_transcription_from_checkpoint(resume_offset, resume_text))

    def update_transcription_diagnostics(self):
        snapshot = self.transcription_health_monitor.get_snapshot()
        runtime_text = "Стадия: ожидание"
        if self.transcription_current_file:
            runtime_text = f"Стадия: {self.transcription_current_phase} | Файл: {os.path.basename(self.transcription_current_file)}"
        if self.transcription_started_monotonic and self.transcription_thread and self.transcription_thread.isRunning():
            runtime_text += f" | Сеанс: {format_seconds_compact(time.monotonic() - self.transcription_started_monotonic)}"

        if self.transcription_thread and self.transcription_thread.isRunning() and self.transcription_last_activity_monotonic is not None:
            idle_seconds = time.monotonic() - self.transcription_last_activity_monotonic
            watchdog_text = (
                f"Watchdog: idle {int(idle_seconds)}с / лимит {self.transcription_watchdog_timeout_seconds}с"
                f" | авто: {self.transcription_auto_restart_count}/{self.transcription_max_auto_restarts}"
                f" | checkpoint: {format_seconds_compact(self.transcription_last_checkpoint_offset)}"
            )
        else:
            watchdog_text = (
                f"Watchdog: не активен | последний checkpoint: {format_seconds_compact(self.transcription_last_checkpoint_offset)}"
            )

        cpu_percent = snapshot.get("cpu_percent")
        memory_total = snapshot.get("memory_total_bytes")
        memory_available = snapshot.get("memory_available_bytes")
        memory_load = snapshot.get("memory_load_percent")
        if memory_total and memory_available is not None:
            memory_used = max(0, memory_total - memory_available)
            system_text = (
                f"CPU: {cpu_percent:.1f}% | RAM: {format_bytes_compact(memory_used)}/{format_bytes_compact(memory_total)}"
                f" ({memory_load:.0f}%) | PageFile free: {format_bytes_compact(snapshot.get('pagefile_available_bytes'))}"
            ) if cpu_percent is not None else (
                f"CPU: n/a | RAM: {format_bytes_compact(memory_used)}/{format_bytes_compact(memory_total)}"
                f" ({memory_load:.0f}%) | PageFile free: {format_bytes_compact(snapshot.get('pagefile_available_bytes'))}"
            )
        else:
            system_text = "CPU/RAM: данные недоступны"

        process_text = (
            f"Процесс: {format_bytes_compact(snapshot.get('process_working_set_bytes'))}"
            f" | TEMP free: {format_bytes_compact(snapshot.get('temp_free_bytes'))}"
            f" | Смещение: {format_seconds_compact(self.transcription_last_chunk_offset)}"
        )
        if self.transcription_last_error:
            process_text += f" | Последняя ошибка: {self.transcription_last_error}"

        self.transcription_window.update_diagnostics(
            runtime_text,
            watchdog_text,
            system_text,
            process_text,
        )

    def _check_whisper_availability(self):
        """Отложенная проверка: показывает предупреждение, если Whisper не установлен."""
        if get_whisper() is None:
            self.transcription_window.whisper_warning_label.setVisible(True)

    def open_live_transcribe(self):
        try:
            from live_transcribe import LiveTranscribeWindow
        except ImportError:
            LiveTranscribeWindow = None
        if LiveTranscribeWindow is None:
            QMessageBox.warning(
                self, "Ошибка",
                "faster-whisper не установлен. Установите: pip install faster-whisper"
            )
            return
        # Текущие настройки транскрипции передаются в live-окно
        self.live_window = LiveTranscribeWindow(
            model_name=self.model_combo.currentText(),
            language=self.language_combo.currentText(),
            temperature=self.temperature_spin.value(),
            beam_size=self.beam_spin.value(),
            initial_prompt=self.initial_prompt_edit.text(),
            translate=self.translate_checkbox.isChecked(),
            parent=self,
        )
        self.live_window.setStyleSheet(self.styleSheet())
        self.live_window.show()
        self.live_window.raise_()
        self.live_window.activateWindow()

    def transcribe_recording(self):
        if get_whisper() is None:
            QMessageBox.warning(self, "Ошибка", "Whisper не установлен. Установите: pip install openai-whisper")
            return
        if self.transcription_thread and self.transcription_thread.isRunning():
            self.stop_transcription()
            return

        file_to_transcribe = self.transcription_window.get_file_to_transcribe()
        if not file_to_transcribe:
            file_to_transcribe = self.transcription_window._choose_file() or None
            file_to_transcribe = self.transcription_window.get_file_to_transcribe()

        if not file_to_transcribe:
            QMessageBox.information(self.transcription_window, "Транскрипция", "Файл не выбран.")
            return

        start_offset = self.transcription_window.get_start_offset()
        self.filename_edit.setText(file_to_transcribe)
        self.last_filename = file_to_transcribe
        self.transcription_window.refresh_file_display()

        self.stop_transcription_audio_playback(notify=False, reset_offset=False)
        self.transcription_stop_requested = False
        prev_text = self.transcription_window._previous_text if start_offset > 0 else ""
        self._start_transcription_job(file_to_transcribe, start_offset, prev_text, auto_restart=False)

    def on_transcription_activity(self, message, offset_seconds):
        if self.sender() is not self.transcription_thread:
            return
        self._update_transcription_activity(message, offset_seconds)
        self.transcription_window.set_running_info(
            self.transcription_last_checkpoint_offset,
            f"{message}. Нажмите «Стоп» для сохранения позиции.",
        )
        self.update_transcription_diagnostics()

    def on_transcription_progress(self, current, total):
        if self.sender() is not self.transcription_thread:
            return
        self._update_transcription_activity(f"Чанк {current}/{total} обрабатывается")
        self.transcription_progress.setRange(0, total)
        self.transcription_progress.setValue(current)

    def on_transcription_chunk(self, text, timestamp, duration):
        if self.sender() is not self.transcription_thread:
            return
        clean_text = (text or "").strip()
        if self.transcription_pending_separator:
            if self.transcription_accumulated_text:
                self.transcription_accumulated_text = self.transcription_accumulated_text.rstrip() + "\n\n--- продолжение ---\n\n"
            self._insert_transcription_separator()
            self.transcription_pending_separator = False
        if clean_text:
            if self.transcription_accumulated_text and not self.transcription_accumulated_text.endswith((" ", "\n")):
                self.transcription_accumulated_text += " "
            self.transcription_accumulated_text += clean_text

        cursor = self.transcription_text.textCursor()
        cursor.movePosition(cursor.End)
        current_text = self.transcription_text.toPlainText()
        if current_text and not current_text.endswith((" ", "\n")):
            cursor.insertText(" ")
        cursor.insertText(f"[{format_seconds_compact(timestamp)}] ")
        cursor.insertText(clean_text)
        self.transcription_text.setTextCursor(cursor)
        self.transcription_text.ensureCursorVisible()

        self.transcription_last_checkpoint_offset = max(
            self.transcription_last_checkpoint_offset,
            float(timestamp + duration),
        )
        self.transcription_window._previous_text = self.transcription_accumulated_text
        self._update_transcription_activity("Чанк сохранён", timestamp + duration)
        self.transcription_window.set_running_info(
            self.transcription_last_checkpoint_offset,
            f"Сохранено до {format_seconds_compact(self.transcription_last_checkpoint_offset)}. Нажмите «Стоп» для остановки.",
        )
        self._write_transcription_checkpoint(
            self.transcription_current_file,
            self.transcription_accumulated_text,
            self.transcription_last_checkpoint_offset,
            "running",
        )
        self.update_transcription_diagnostics()

    def on_hallucination_detected(self, offset_seconds, partial_text):
        if self.sender() is not self.transcription_thread:
            return
        self.transcription_stop_requested = False
        self.transcription_detected_hallucination_offset = float(offset_seconds)
        self.transcription_last_checkpoint_offset = float(offset_seconds)
        self.transcription_accumulated_text = partial_text or self.transcription_accumulated_text
        self.transcription_window.set_hallucination_info(offset_seconds, partial_text)
        self._write_transcription_checkpoint(
            self.transcription_current_file,
            self.transcription_accumulated_text,
            offset_seconds,
            "hallucination",
        )
        self.tray_icon.showMessage(
            "Диктофон",
            f"Сбой транскрипции на {format_seconds_compact(offset_seconds)}. Подготовлен checkpoint.",
            QSystemTrayIcon.Warning,
            5000,
        )
        self.update_transcription_diagnostics()

    def _open_audio_file_dialog(self, title):
        current = self.filename_edit.text().strip()
        if not current:
            current = self.last_filename or ""

        start_dir = ""
        if current:
            start_dir = os.path.dirname(current)
        initial = current if current else start_dir
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            title,
            initial,
            "Media Files (*.wav *.mp3 *.m4a *.flac *.ogg *.opus *.aac *.mp4 *.mov *.mkv *.webm *.avi);;All Files (*)"
        )
        return file_path or None

    def on_transcription_finished(self, filepath, transcription, start_offset):
        if self.sender() is not self.transcription_thread:
            return
        self.transcription_stop_requested = False
        self.transcription_progress.setVisible(False)
        self.transcribe_btn.setEnabled(True)

        prefix = self.transcription_resume_prefix_text if start_offset > 0 else ""
        if prefix and start_offset > 0:
            full = prefix + "\n\n--- продолжение ---\n\n" + transcription
        else:
            full = transcription
        full = full.strip()
        self.transcription_accumulated_text = full
        self.transcription_window._previous_text = full
        self.transcription_text.setPlainText(full)

        if self.transcription_detected_hallucination_offset is not None:
            checkpoint_offset = self.transcription_detected_hallucination_offset
            checkpoint_status = "hallucination"
        else:
            checkpoint_offset = 0.0
            checkpoint_status = "finished"
            self.transcription_window.clear_hallucination_info()

        self._write_transcription_checkpoint(
            filepath,
            full,
            checkpoint_offset,
            checkpoint_status,
        )
        self.transcription_thread = None
        self.transcription_started_monotonic = None
        self.transcription_last_activity_monotonic = None
        self.transcription_watchdog_in_recovery = False
        self.transcription_current_phase = "Ожидает продолжения" if checkpoint_status == "hallucination" else "Завершено"
        self.transcription_window.refresh_file_display()

        self.tray_icon.showMessage(
            "Диктофон",
            f"Транскрипция сохранена: {self.transcription_output_path}",
            QSystemTrayIcon.Information,
            3000
        )
        self.update_transcription_diagnostics()

    def on_transcription_error(self, error_message):
        if self.sender() is not self.transcription_thread:
            return
        self.transcription_stop_requested = False
        self.transcription_progress.setVisible(False)
        self.transcribe_btn.setEnabled(True)
        self.transcription_text.setPlaceholderText("Результат транскрипции появится здесь...")
        self.transcription_current_phase = "Ошибка транскрипции"
        if self.transcription_last_checkpoint_offset > 0:
            self.transcription_window.set_resume_checkpoint_info(
                self.transcription_last_checkpoint_offset,
                self.transcription_accumulated_text,
                f"⚠ Ошибка. Можно продолжить с {format_seconds_compact(self.transcription_last_checkpoint_offset)}.",
            )
        self._write_transcription_checkpoint(
            self.transcription_current_file,
            self.transcription_accumulated_text,
            self.transcription_last_checkpoint_offset,
            "error",
            error_message,
        )
        self.transcription_thread = None
        self.transcription_started_monotonic = None
        self.transcription_last_activity_monotonic = None
        self.transcription_watchdog_in_recovery = False
        self.update_transcription_diagnostics()
        QMessageBox.critical(self, "Ошибка транскрипции", error_message)

    def update_status(self):
        if self.is_recording and self.is_paused and self._recording_started_monotonic is not None:
            self._recording_elapsed_seconds += time.monotonic() - self._recording_started_monotonic
            self._recording_started_monotonic = None

        if self.is_recording and not self.is_paused and self._recording_started_monotonic is not None:
            elapsed = self._recording_elapsed_seconds + (time.monotonic() - self._recording_started_monotonic)
        else:
            elapsed = self._recording_elapsed_seconds if self.is_recording else 0.0

        total_seconds = int(max(0.0, elapsed))
        minutes = total_seconds // 60
        seconds = total_seconds % 60
        self.timer_label.setText(f"{minutes:02d}:{seconds:02d}")

        if self.is_recording:
            if self.is_paused:
                if self.silence_detection_enabled and self.silence_counter >= self.silence_duration_limit:
                    status = "Запись: пауза (тишина)"
                else:
                    status = "Запись: приостановлена"
                color = "orange"
            else:
                status = "Запись: идёт..."
                color = "red"
        else:
            status = "Готов к записи"
            color = "green"
        
        self.recording_group.setTitle(f"Запись — {status}")
        
        # Обновляем иконку в трее
        tooltip = f"Диктофон Pro - {status}"
        self.tray_icon.setToolTip(tooltip)
        self.update_buttons()
    
    def close_app(self):
        if self.is_recording:
            reply = QMessageBox.question(
                self, 'Подтверждение', 
                'Идёт запись. Вы уверены, что хотите выйти?', 
                QMessageBox.Yes | QMessageBox.No, 
                QMessageBox.No
            )
            if reply == QMessageBox.No:
                return

        self.stop_transcription_audio_playback(notify=False, reset_offset=False)
        
        # Stop transcription thread if running
        if self.transcription_thread and self.transcription_thread.isRunning():
            self._write_transcription_checkpoint(
                self.transcription_current_file,
                self.transcription_accumulated_text,
                self.transcription_last_checkpoint_offset,
                "interrupted",
                "Приложение закрыто во время транскрипции",
            )
            self.transcription_thread.terminate()
            self.transcription_thread.wait()
        
        # Удаляем горячие клавиши перед выходом
        keyboard.unhook_all_hotkeys()
        self.tray_icon.hide()
        QApplication.quit()
    
    def closeEvent(self, event):
        self.close_app()
        event.accept()

    def convert_to_mp3(self):
        source_path = self.filename_edit.text().strip()
        if not source_path or not os.path.exists(source_path):
            if self.last_filename and os.path.exists(self.last_filename):
                source_path = self.last_filename
            else:
                QMessageBox.warning(self, "Ошибка", "Нет файла для конвертации")
                return

        target_ext = self.convert_format
        base_name, _ = os.path.splitext(source_path)
        default_out = f"{base_name}.{target_ext}"
        format_caption = target_ext.upper()
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            f"Сохранить {format_caption}",
            default_out,
            f"{format_caption} Files (*.{target_ext});;All Files (*)"
        )
        if not out_path:
            return
        if not out_path.lower().endswith(f".{target_ext}"):
            out_path += f".{target_ext}"

        import shutil
        import subprocess

        if shutil.which("ffmpeg") is None:
            QMessageBox.warning(self, "Ошибка", "FFmpeg не найден. Установите ffmpeg и добавьте в PATH")
            return

        try:
            quality_args = self._build_ffmpeg_quality_args()
            result = subprocess.run(
                ["ffmpeg", "-y", "-i", source_path, *quality_args, out_path],
                capture_output=True,
                text=True
            )
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось запустить ffmpeg: {str(e)}")
            return

        if result.returncode != 0:
            details = (result.stderr or result.stdout or "").strip()
            QMessageBox.critical(self, "Ошибка", f"Не удалось конвертировать в {format_caption}:\n{details}")
            return

        self.last_filename = out_path
        self.filename_edit.setText(out_path)
        self.tray_icon.showMessage(
            "Диктофон",
            f"{format_caption} сохранён: {os.path.basename(out_path)}",
            QSystemTrayIcon.Information,
            3000
        )

    def _init_convert_context_menu(self):
        self.convert_menu = QMenu(self)
        format_menu = self.convert_menu.addMenu("Формат")
        quality_menu = self.convert_menu.addMenu("Качество")

        format_group = QActionGroup(self)
        format_group.setExclusive(True)
        for title, fmt in [("MP3", "mp3"), ("AAC", "aac"), ("OGG", "ogg"), ("FLAC", "flac"), ("WAV", "wav")]:
            action = format_menu.addAction(title)
            action.setCheckable(True)
            action.setData(fmt)
            if fmt == self.convert_format:
                action.setChecked(True)
            action.triggered.connect(self._on_convert_format_selected)
            format_group.addAction(action)
            self.convert_format_actions[fmt] = action

        quality_group = QActionGroup(self)
        quality_group.setExclusive(True)
        for title, quality in [("Низкое", "low"), ("Стандарт", "standard"), ("Высокое", "high"), ("Максимум", "max")]:
            action = quality_menu.addAction(title)
            action.setCheckable(True)
            action.setData(quality)
            if quality == self.convert_quality:
                action.setChecked(True)
            action.triggered.connect(self._on_convert_quality_selected)
            quality_group.addAction(action)
            self.convert_quality_actions[quality] = action

    def show_convert_context_menu(self, pos):
        self.convert_menu.exec_(self.convert_mp3_btn.mapToGlobal(pos))

    def _on_convert_format_selected(self):
        action = self.sender()
        if action:
            self.convert_format = action.data()
            self._update_convert_tooltip()

    def _on_convert_quality_selected(self):
        action = self.sender()
        if action:
            self.convert_quality = action.data()
            self._update_convert_tooltip()

    def _update_convert_tooltip(self):
        format_caption = self.convert_format.upper()
        quality_caption = self.convert_quality_labels.get(self.convert_quality, "Стандарт")
        self.convert_mp3_btn.setToolTip(
            f"Конвертировать выбранный/последний файл в {format_caption} ({quality_caption})"
        )

    def _build_ffmpeg_quality_args(self):
        if self.convert_format == "mp3":
            bitrate = {"low": "128k", "standard": "192k", "high": "320k", "max": "0"}[self.convert_quality]
            if self.convert_quality == "max":
                return ["-codec:a", "libmp3lame", "-q:a", bitrate]
            return ["-codec:a", "libmp3lame", "-b:a", bitrate]

        if self.convert_format == "aac":
            bitrate = {"low": "96k", "standard": "160k", "high": "256k", "max": "320k"}[self.convert_quality]
            return ["-codec:a", "aac", "-b:a", bitrate]

        if self.convert_format == "ogg":
            quality = {"low": "3", "standard": "5", "high": "7", "max": "9"}[self.convert_quality]
            return ["-codec:a", "libvorbis", "-q:a", quality]

        if self.convert_format == "flac":
            compression = {"low": "0", "standard": "5", "high": "8", "max": "12"}[self.convert_quality]
            return ["-codec:a", "flac", "-compression_level", compression]

        sample_fmt = {"low": "pcm_s16le", "standard": "pcm_s16le", "high": "pcm_s24le", "max": "pcm_s32le"}[self.convert_quality]
        return ["-codec:a", sample_fmt]

    def browse_audio_file(self):
        file_path = self._open_audio_file_dialog("Выберите файл для транскрипции")
        if file_path:
            self.filename_edit.setText(file_path)
            self.last_filename = file_path

    def show_filename_context_menu(self, pos):
        menu = self.filename_edit.createStandardContextMenu()
        menu.addSeparator()
        input_action = menu.addAction("Ввести имя файла")
        clear_action = menu.addAction("Очистить")
        action = menu.exec_(self.filename_edit.mapToGlobal(pos))
        if action == input_action:
            self.input_filename_from_menu()
            return
        if action == clear_action:
            self.clear_filename_field()

    def _build_full_path_from_filename(self, entered_name):
        name = (entered_name or "").strip().strip('"').strip("'")
        if not name:
            return None
        invalid_chars = '<>:"/\\|?*'
        sanitized = "".join("_" if ch in invalid_chars else ch for ch in name)
        sanitized = os.path.basename(sanitized).strip()
        if not sanitized:
            return None
        base_dir = ""
        current = self.filename_edit.text().strip()
        if current:
            current_abs = os.path.abspath(current)
            if os.path.isdir(current_abs):
                base_dir = current_abs
            else:
                base_dir = os.path.dirname(current_abs)
        if not base_dir:
            base_dir = os.getcwd()
        stem, ext = os.path.splitext(sanitized)
        if not ext:
            sanitized = f"{sanitized}.wav"
        return os.path.abspath(os.path.join(base_dir, sanitized))

    def input_filename_from_menu(self):
        current = self.filename_edit.text().strip()
        suggestion = ""
        if current:
            base = os.path.basename(current)
            suggestion = os.path.splitext(base)[0]
        text, ok = QInputDialog.getText(
            self,
            "Имя файла",
            "Введите имя файла:",
            text=suggestion
        )
        if not ok:
            return
        full_path = self._build_full_path_from_filename(text)
        if not full_path:
            QMessageBox.warning(self, "Ошибка", "Введите корректное имя файла")
            return
        self.filename_edit.setText(full_path)
        self.last_filename = full_path

    def clear_filename_field(self):
        self.filename_edit.clear()
        self.last_filename = None

    def play_selected_file(self):
        file_path = self.filename_edit.text().strip()
        if not file_path:
            file_path = self.last_filename or ""
        if not file_path or not os.path.exists(file_path):
            QMessageBox.warning(self, "Ошибка", "Файл не выбран или не существует")
            return
        ok = QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(file_path)))
        if not ok:
            QMessageBox.warning(self, "Ошибка", "Не удалось открыть файл для воспроизведения")

    def open_trim_window(self):
        file_path = self.filename_edit.text().strip()
        if not file_path:
            file_path = self.last_filename or ""
        if not file_path or not os.path.exists(file_path):
            QMessageBox.warning(self, "Ошибка", "Файл не выбран или не существует")
            return
        self.trim_window = TrimWindow(self, file_path)
        self.trim_window.setStyleSheet(self.styleSheet())
        self.trim_window.show()
        self.trim_window.raise_()
        self.trim_window.activateWindow()

    def reveal_in_explorer(self):
        file_path = self.filename_edit.text().strip()
        if not file_path:
            file_path = self.last_filename or ""
        if not file_path or not os.path.exists(file_path):
            QMessageBox.warning(self, "Ошибка", "Файл не выбран или не существует")
            return
        import subprocess
        file_path = os.path.abspath(file_path)
        subprocess.Popen(["explorer.exe", f"/select,{file_path}"])

if __name__ == '__main__':
    app = QApplication(sys.argv)
    
    # Устанавливаем иконку приложения
    try:
        app.setWindowIcon(QIcon('microphone.ico'))
    except:
        pass  # Use default icon
    
    ex = DictaphoneApp()
    ex.show()
    sys.exit(app.exec_())
