"""Режим «Транскрибация на лету».

Запись идёт через sounddevice, аудио режется на сегменты по ~10 секунд,
каждый сегмент распознаётся faster-whisper с VAD-фильтром. Текст стримится
по мере декодирования каждого сегмента (генератор segments).

Запуск:
    python live_transcribe.py            # отдельное окно
    python live_transcribe.py --model small --language ru

Управление:
    Esc   — остановить запись, после финиshа фокус на кнопку «Копировать»
    Esc   — закрыть окно (когда запись уже остановлена)
"""
import argparse
import queue
import sys
import threading
import time
from datetime import datetime

import numpy as np
import sounddevice as sd
from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

try:
    from faster_whisper import WhisperModel
    FASTER_WHISPER_AVAILABLE = True
except ImportError:
    FASTER_WHISPER_AVAILABLE = False


SAMPLE_RATE = 16000          # native rate для Whisper
CHANNELS = 1
CHUNK_SECONDS = 10           # сегмент для распознавания
SILENCE_ENERGY_THRESHOLD = 0.002  # превентивный фильтр пауз
PROMPT_CONTEXT_CHARS = 500


class LiveTranscribeWorker(QThread):
    """Постоянный воркер: грузит модель один раз и опустошает очередь сегментов."""

    chunk_text = pyqtSignal(str)
    segment_done = pyqtSignal()
    model_loaded = pyqtSignal()
    error = pyqtSignal(str)
    finished_all = pyqtSignal()

    def __init__(self, model_name, language, temperature=0.2,
                 beam_size=5, initial_prompt="", translate=False):
        super().__init__()
        self.model_name = model_name
        self.language = language if language and language != "auto" else None
        self.temperature = temperature
        self.beam_size = beam_size
        self.user_initial_prompt = initial_prompt or ""
        self.translate = translate
        self._queue = queue.Queue()
        self._stop = False
        self.model = None

    def enqueue(self, audio_array):
        self._queue.put(audio_array)

    def request_stop(self):
        self._stop = True
        self._queue.put(None)  # sentinel

    def run(self):
        if not FASTER_WHISPER_AVAILABLE:
            self.error.emit(
                "faster-whisper не установлен. Установите: pip install faster-whisper"
            )
            return
        try:
            self.model = WhisperModel(
                self.model_name, device="auto", compute_type="auto"
            )
            self.model_loaded.emit()
        except Exception as exc:
            self.error.emit(f"Ошибка загрузки модели: {exc}")
            return

        accumulated = self.user_initial_prompt
        while not self._stop:
            try:
                audio_array = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if audio_array is None:
                break

            # Превентивный фильтр тишины
            energy = float(np.sqrt(np.mean(np.square(audio_array))))
            if energy < SILENCE_ENERGY_THRESHOLD:
                self.segment_done.emit()
                continue

            prompt = accumulated[-PROMPT_CONTEXT_CHARS:] if accumulated else None
            try:
                segments, _info = self.model.transcribe(
                    audio_array,
                    language=self.language,
                    temperature=self.temperature,
                    beam_size=self.beam_size,
                    vad_filter=True,
                    vad_parameters=dict(
                        min_silence_duration_ms=600,
                        threshold=0.5,
                    ),
                    initial_prompt=prompt,
                    task="translate" if self.translate else "transcribe",
                )
                for seg in segments:
                    if self._stop:
                        break
                    text = seg.text.strip()
                    if text:
                        self.chunk_text.emit(text + " ")
                        accumulated += " " + text
            except Exception as exc:
                self.error.emit(f"Ошибка распознавания: {exc}")
            self.segment_done.emit()

        self.finished_all.emit()


class LiveTranscribeWindow(QWidget):
    """Окно: запись + потоковый текст + кнопка копирования."""

    def __init__(self, model_name="small", language="ru", temperature=0.2,
                 beam_size=5, initial_prompt="", translate=False, parent=None):
        super().__init__(parent)
        self.model_name = model_name
        self.language = language
        self.temperature = temperature
        self.beam_size = beam_size
        self.initial_prompt = initial_prompt
        self.translate = translate

        self.is_recording = False
        self.is_stopped = False
        self.stream = None
        self.start_time = 0
        self._buffer = []
        self._lock = threading.Lock()
        self.worker = None

        self.setWindowTitle("Транскрибация на лету")
        self.setGeometry(350, 250, 620, 480)
        self.setFocusPolicy(Qt.StrongFocus)
        self._build_ui()
        self.start_recording()

    def _build_ui(self):
        layout = QVBoxLayout()

        # Шапка: индикатор + таймер + модель
        header = QHBoxLayout()
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("color: gray; font-size: 20px;")
        header.addWidget(self.status_dot)

        self.status_label = QLabel("Загрузка модели…")
        self.status_label.setStyleSheet("font-size: 14px; font-weight: bold;")
        header.addWidget(self.status_label, 1)

        self.timer_label = QLabel("00:00")
        self.timer_label.setStyleSheet("font-size: 14px;")
        header.addWidget(self.timer_label)
        layout.addLayout(header)

        # Поле текста
        self.text_edit = QTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setPlaceholderText(
            "Здесь появится распознанный текст…\n"
            "Esc — остановить запись, затем фокус на «Копировать»."
        )
        f = QFont()
        f.setPointSize(12)
        self.text_edit.setFont(f)
        layout.addWidget(self.text_edit, 1)

        # Кнопки
        btn_layout = QHBoxLayout()
        self.copy_btn = QPushButton("Копировать")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self.copy_text)
        btn_layout.addWidget(self.copy_btn)

        self.save_btn = QPushButton("Сохранить .txt")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self.save_text)
        btn_layout.addWidget(self.save_btn)

        self.close_btn = QPushButton("Закрыть")
        self.close_btn.clicked.connect(self.close)
        btn_layout.addWidget(self.close_btn)
        layout.addLayout(btn_layout)

        self.setLayout(layout)

        # Таймер обновления UI и сегментации
        self.ui_timer = QTimer(self)
        self.ui_timer.timeout.connect(self._on_tick)
        self.ui_timer.start(200)

    # ----- запись -----
    def start_recording(self):
        if self.is_recording:
            return
        self.worker = LiveTranscribeWorker(
            self.model_name,
            self.language,
            self.temperature,
            self.beam_size,
            self.initial_prompt,
            self.translate,
        )
        self.worker.chunk_text.connect(self.on_chunk_text)
        self.worker.segment_done.connect(self.on_segment_done)
        self.worker.model_loaded.connect(self.on_model_loaded)
        self.worker.error.connect(self.on_error)
        self.worker.finished_all.connect(self.on_worker_finished)
        self.worker.start()

        self._buffer = []
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="float32",
            callback=self._audio_callback,
        )
        self.stream.start()
        self.is_recording = True
        self.is_stopped = False
        self.start_time = time.time()

    def _audio_callback(self, indata, frames, time_info, status):
        if self.is_recording:
            with self._lock:
                self._buffer.append(indata.copy())

    def stop_recording(self):
        if not self.is_recording:
            return
        self.is_recording = False
        self.is_stopped = True
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        # финальный flush
        self._try_segment(force=True)
        if self.worker is not None:
            self.worker.request_stop()

    # ----- сегментация -----
    def _try_segment(self, force=False):
        target = int(SAMPLE_RATE * CHUNK_SECONDS)
        with self._lock:
            total = sum(len(c) for c in self._buffer)
            if total == 0:
                return
            if force or total >= target:
                audio = np.concatenate(self._buffer, axis=0).reshape(-1)
                self._buffer = []
            else:
                return
        if self.worker is not None:
            self.worker.enqueue(audio)

    # ----- тикер UI -----
    def _on_tick(self):
        if self.is_recording:
            elapsed = int(time.time() - self.start_time)
            mm, ss = divmod(elapsed, 60)
            self.timer_label.setText(f"{mm:02d}:{ss:02d}")
            self._try_segment()

    # ----- сигналы воркера -----
    def on_model_loaded(self):
        self.status_label.setText("● Запись идёт…")
        self.status_dot.setStyleSheet("color: red; font-size: 20px;")

    def on_chunk_text(self, text):
        cursor = self.text_edit.textCursor()
        cursor.movePosition(cursor.End)
        cursor.insertText(text)
        self.text_edit.setTextCursor(cursor)
        self.text_edit.ensureCursorVisible()

    def on_segment_done(self):
        pass

    def on_error(self, msg):
        self.status_label.setText("Ошибка")
        self.text_edit.append(f"\n[Ошибка] {msg}")

    def on_worker_finished(self):
        if self.is_stopped:
            # После остановки — фокус на копирование
            self.status_label.setText("Запись остановлена")
            self.status_dot.setStyleSheet("color: gray; font-size: 20px;")
            self.copy_btn.setEnabled(True)
            self.copy_btn.setDefault(True)
            self.copy_btn.setAutoDefault(True)
            self.save_btn.setEnabled(True)
            self.copy_btn.setFocus()

    # ----- действия -----
    def copy_text(self):
        cb = QApplication.clipboard()
        cb.setText(self.text_edit.toPlainText())
        self.status_label.setText("Скопировано в буфер обмена ✓")

    def save_text(self):
        from PyQt5.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить транскрипцию",
            f"transcription_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
            "Text Files (*.txt)",
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.text_edit.toPlainText())
            self.status_label.setText(f"Сохранено: {path}")

    # ----- клавиатура -----
    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if self.is_recording:
                self.stop_recording()
            else:
                self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        # остановить всё при закрытии
        self.is_recording = False
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        if self.worker is not None and self.worker.isRunning():
            self.worker.request_stop()
            self.worker.wait(3000)
        event.accept()


def parse_args():
    p = argparse.ArgumentParser(description="Транскрибация на лету")
    p.add_argument("--model", default="small",
                   help="Модель faster-whisper (tiny/base/small/medium/large-v3).")
    p.add_argument("--language", default="ru",
                   help="Код языка. auto — автоопределение.")
    p.add_argument("--temperature", type=float, default=0.2)
    p.add_argument("--beam-size", type=int, default=5)
    p.add_argument("--initial-prompt", default="")
    p.add_argument("--translate", action="store_true",
                   help="Перевод на английский.")
    return p.parse_args()


def main():
    if not FASTER_WHISPER_AVAILABLE:
        print("faster-whisper не установлен. Установите: pip install faster-whisper")
        sys.exit(1)
    args = parse_args()
    app = QApplication(sys.argv)
    win = LiveTranscribeWindow(
        model_name=args.model,
        language=args.language,
        temperature=args.temperature,
        beam_size=args.beam_size,
        initial_prompt=args.initial_prompt,
        translate=args.translate,
    )
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
