import sys
import numpy as np
import sounddevice as sd
from PyQt5.QtWidgets import (QApplication, QWidget, QPushButton, QVBoxLayout, 
                            QLabel, QSystemTrayIcon, QMenu, QMessageBox, QCheckBox,
                            QSpinBox, QHBoxLayout, QGroupBox, QProgressBar, QTextEdit,
                            QFileDialog, QComboBox, QDoubleSpinBox, QLineEdit)
from PyQt5.QtCore import QTimer, Qt, QDateTime, QThread, pyqtSignal
from PyQt5.QtGui import QIcon
import win32gui  # Для получения заголовка активного окна
from scipy.io import wavfile
import keyboard  # Для глобальных горячих клавиш
import os
import threading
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


class TranscriptionThread(QThread):
    finished = pyqtSignal(str, str)
    error = pyqtSignal(str)

    def __init__(self, filepath, model_name="base", language="ru", temperature=0.2, beam_size=5, initial_prompt="", translate=False):
        super().__init__()
        self.filepath = filepath
        self.model_name = model_name
        self.language = language
        self.temperature = float(temperature)
        self.beam_size = int(beam_size)
        self.initial_prompt = initial_prompt or ""
        self.translate = bool(translate)

    def run(self):
        try:
            whisper_module = get_whisper()
            if whisper_module is None:
                self.error.emit("Whisper не установлен. Установите: pip install openai-whisper")
                return
            model = whisper_module.load_model(self.model_name)
            kwargs = {}
            if self.language and self.language != "auto":
                kwargs["language"] = self.language
            kwargs["temperature"] = self.temperature
            if self.beam_size and self.beam_size > 1:
                kwargs["beam_size"] = self.beam_size
            if self.initial_prompt:
                kwargs["initial_prompt"] = self.initial_prompt
            if self.translate:
                kwargs["task"] = "translate"
            result = model.transcribe(self.filepath, **kwargs)
            self.finished.emit(self.filepath, result["text"])
        except Exception as e:
            self.error.emit(f"Ошибка транскрипции: {str(e)}")

class DictaphoneApp(QWidget):
    def __init__(self):
        super().__init__()
        self.init_ui()
        self.setup_hotkeys()
        self.setup_tray_icon()
        
        self.recording = []
        self.is_recording = False
        self.is_paused = False
        self.sample_rate = 44100
        
        # Silence detection
        self.silence_detection_enabled = True
        self.silence_threshold = 0.01  # Amplitude threshold for silence
        self.silence_duration_limit = 3  # seconds
        self.silence_counter = 0
        self.last_filename = None
        
        # Transcription
        self.transcription_thread = None
        
    def init_ui(self):
        self.setWindowTitle('Диктофон Pro')
        self.setGeometry(300, 300, 450, 500)
        
        # Main layout
        main_layout = QVBoxLayout()
        
        # Status
        self.status_label = QLabel('Статус: Готов к записи', self)
        self.status_label.setStyleSheet('font-size: 14px; font-weight: bold;')
        main_layout.addWidget(self.status_label)
        
        # Recording controls
        controls_group = QGroupBox("Управление записью")
        controls_layout = QVBoxLayout()
        
        self.record_btn = QPushButton('Начать запись (Ctrl+Alt+R)', self)
        self.pause_btn = QPushButton('Пауза (Ctrl+Alt+P)', self)
        self.stop_btn = QPushButton('Стоп (Ctrl+Alt+S)', self)
        
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        
        controls_layout.addWidget(self.record_btn)
        controls_layout.addWidget(self.pause_btn)
        controls_layout.addWidget(self.stop_btn)
        controls_group.setLayout(controls_layout)
        main_layout.addWidget(controls_group)
        
        # Silence detection settings
        silence_group = QGroupBox("Детекция тишины")
        silence_layout = QVBoxLayout()
        
        self.silence_checkbox = QCheckBox("Включить детекцию тишины")
        self.silence_checkbox.setChecked(True)
        self.silence_checkbox.stateChanged.connect(self.toggle_silence_detection)
        silence_layout.addWidget(self.silence_checkbox)
        
        silence_duration_layout = QHBoxLayout()
        silence_duration_layout.addWidget(QLabel("Лимит тишины (сек):"))
        self.silence_spinbox = QSpinBox()
        self.silence_spinbox.setRange(1, 30)
        self.silence_spinbox.setValue(3)
        self.silence_spinbox.valueChanged.connect(self.update_silence_duration)
        silence_duration_layout.addWidget(self.silence_spinbox)
        silence_layout.addLayout(silence_duration_layout)

        silence_threshold_layout = QHBoxLayout()
        silence_threshold_layout.addWidget(QLabel("Порог тишины:"))
        self.silence_threshold_spin = QDoubleSpinBox()
        self.silence_threshold_spin.setRange(0.001, 0.100)
        self.silence_threshold_spin.setSingleStep(0.001)
        self.silence_threshold_spin.setValue(0.01)
        self.silence_threshold_spin.valueChanged.connect(self.update_silence_threshold)
        silence_threshold_layout.addWidget(self.silence_threshold_spin)
        silence_layout.addLayout(silence_threshold_layout)
        
        silence_group.setLayout(silence_layout)
        main_layout.addWidget(silence_group)

        recording_group = QGroupBox("Настройки записи")
        recording_layout = QHBoxLayout()
        recording_layout.addWidget(QLabel("Частота (Гц):"))
        self.sample_rate_spin = QSpinBox()
        self.sample_rate_spin.setRange(8000, 48000)
        self.sample_rate_spin.setSingleStep(1000)
        self.sample_rate_spin.setValue(44100)
        self.sample_rate_spin.valueChanged.connect(self.update_sample_rate)
        recording_layout.addWidget(self.sample_rate_spin)
        recording_group.setLayout(recording_layout)
        main_layout.addWidget(recording_group)
        
        # Transcription section
        transcription_group = QGroupBox("Транскрипция")
        transcription_layout = QVBoxLayout()
        stt_controls_layout = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.addItems(["tiny", "base", "small", "medium", "large"])
        self.model_combo.setCurrentText("base")
        stt_controls_layout.addWidget(QLabel("Модель:"))
        stt_controls_layout.addWidget(self.model_combo)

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

        transcription_layout.addLayout(stt_controls_layout)

        prompt_layout = QHBoxLayout()
        prompt_layout.addWidget(QLabel("Подсказка:"))
        self.initial_prompt_edit = QLineEdit()
        self.initial_prompt_edit.setPlaceholderText("Контекст, имена, терминология")
        prompt_layout.addWidget(self.initial_prompt_edit)
        self.translate_checkbox = QCheckBox("Перевод на английский")
        prompt_layout.addWidget(self.translate_checkbox)
        transcription_layout.addLayout(prompt_layout)
        
        self.transcribe_btn = QPushButton('Транскрибировать файл')
        self.transcribe_btn.clicked.connect(self.transcribe_recording)
        transcription_layout.addWidget(self.transcribe_btn)

        self.live_btn = QPushButton('Транскрибация на лету (Ctrl+Alt+L)')
        self.live_btn.clicked.connect(self.open_live_transcribe)
        transcription_layout.addWidget(self.live_btn)
        
        self.transcription_progress = QProgressBar()
        self.transcription_progress.setVisible(False)
        transcription_layout.addWidget(self.transcription_progress)
        
        self.transcription_text = QTextEdit()
        self.transcription_text.setMaximumHeight(150)
        self.transcription_text.setPlaceholderText("Результат транскрипции появится здесь...")
        transcription_layout.addWidget(self.transcription_text)
        
        transcription_group.setLayout(transcription_layout)
        main_layout.addWidget(transcription_group)
        
        # Warning for Whisper (скрыт изначально, проверяется отложенно)
        self.whisper_warning_label = QLabel("⚠️ Для транскрипции установите: pip install openai-whisper")
        self.whisper_warning_label.setStyleSheet("color: orange; font-weight: bold;")
        self.whisper_warning_label.setVisible(False)
        main_layout.addWidget(self.whisper_warning_label)
        
        self.setLayout(main_layout)
        
        # Button connections
        self.record_btn.clicked.connect(self.start_recording)
        self.pause_btn.clicked.connect(self.pause_recording)
        self.stop_btn.clicked.connect(self.stop_recording)
        
        # Timer for UI updates
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_status)
        self.timer.start(500)

        # Проверка доступности Whisper отложена, чтобы не тормозить старт
        QTimer.singleShot(100, self._check_whisper_availability)

    def _check_whisper_availability(self):
        if get_whisper() is None:
            self.whisper_warning_label.setVisible(True)
    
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
    
    def start_recording(self):
        if not self.is_recording:
            self.recording = []
            self.stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                callback=self.audio_callback
            )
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
            self.is_paused = not self.is_paused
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
            self.stream.stop()
            self.stream.close()
            self.is_recording = False
            self.save_recording()
            
            self.update_buttons()
            self.update_status()
            
            self.tray_icon.showMessage(
                "Диктофон", 
                "Запись сохранена", 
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
    
    def update_buttons(self):
        self.record_btn.setEnabled(not self.is_recording)
        self.pause_btn.setEnabled(self.is_recording)
        self.stop_btn.setEnabled(self.is_recording)
        
        if self.is_recording:
            self.pause_btn.setText("Пауза (Ctrl+Alt+P)" if not self.is_paused else "Продолжить (Ctrl+Alt+P)")
    
    def toggle_silence_detection(self, state):
        self.silence_detection_enabled = state == Qt.Checked
        
    def update_silence_duration(self, value):
        self.silence_duration_limit = value
    
    def update_silence_threshold(self, value):
        self.silence_threshold = value
    
    def update_sample_rate(self, value):
        self.sample_rate = int(value)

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
        self.live_window.show()
        self.live_window.raise_()
        self.live_window.activateWindow()

    def transcribe_recording(self):
        if get_whisper() is None:
            QMessageBox.warning(self, "Ошибка", "Whisper не установлен. Установите: pip install openai-whisper")
            return
        
        # Use last recording if available, otherwise open file dialog
        file_to_transcribe = None
        
        if self.last_filename and os.path.exists(self.last_filename):
            reply = QMessageBox.question(
                self, 'Выбор файла', 
                f'Транскрибировать последнюю запись?\n{os.path.basename(self.last_filename)}', 
                QMessageBox.Yes | QMessageBox.No, 
                QMessageBox.Yes
            )
            if reply == QMessageBox.Yes:
                file_to_transcribe = self.last_filename
        
        if not file_to_transcribe:
            # Open file dialog
            file_to_transcribe, _ = QFileDialog.getOpenFileName(
                self,
                "Выберите файл для транскрипции",
                "",
                "Media Files (*.wav *.mp3 *.m4a *.flac *.ogg *.opus *.aac *.mp4 *.mov *.mkv *.webm *.avi);;All Files (*)"
            )
            
        if not file_to_transcribe:
            return
            
        self.transcribe_btn.setEnabled(False)
        self.transcription_progress.setVisible(True)
        self.transcription_progress.setRange(0, 0)  # Indeterminate progress
        self.transcription_text.clear()
        self.transcription_text.setPlaceholderText("Транскрипция в процессе...")
        
        model_name = self.model_combo.currentText()
        language = self.language_combo.currentText()
        temperature = self.temperature_spin.value()
        beam_size = self.beam_spin.value()
        initial_prompt = self.initial_prompt_edit.text()
        translate = self.translate_checkbox.isChecked()
        self.transcription_thread = TranscriptionThread(file_to_transcribe, model_name, language, temperature, beam_size, initial_prompt, translate)
        self.transcription_thread.finished.connect(self.on_transcription_finished)
        self.transcription_thread.error.connect(self.on_transcription_error)
        self.transcription_thread.start()
        
    def on_transcription_finished(self, filepath, transcription):
        self.transcription_progress.setVisible(False)
        self.transcribe_btn.setEnabled(True)
        self.transcription_text.setPlainText(transcription)
        
        # Save transcription to file
        base_name = os.path.splitext(filepath)[0]
        txt_filename = f"{base_name}.txt"
        try:
            with open(txt_filename, "w", encoding="utf-8") as f:
                f.write(transcription)
            self.tray_icon.showMessage(
                "Диктофон", 
                f"Транскрипция сохранена: {txt_filename}", 
                QSystemTrayIcon.Information, 
                3000
            )
        except Exception as e:
            QMessageBox.warning(self, "Ошибка", f"Не удалось сохранить транскрипцию: {str(e)}")
            
    def on_transcription_error(self, error_message):
        self.transcription_progress.setVisible(False)
        self.transcribe_btn.setEnabled(True)
        self.transcription_text.setPlaceholderText("Результат транскрипции появится здесь...")
        QMessageBox.critical(self, "Ошибка транскрипции", error_message)

    def update_status(self):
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
        
        self.status_label.setText(f"Статус: {status}")
        self.status_label.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {color};")
        
        # Обновляем иконку в трее
        tooltip = f"Диктофон Pro - {status}"
        self.tray_icon.setToolTip(tooltip)
    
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
        
        # Stop transcription thread if running
        if self.transcription_thread and self.transcription_thread.isRunning():
            self.transcription_thread.terminate()
            self.transcription_thread.wait()
        
        # Удаляем горячие клавиши перед выходом
        keyboard.unhook_all_hotkeys()
        self.tray_icon.hide()
        QApplication.quit()
    
    def closeEvent(self, event):
        self.close_app()
        event.accept()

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
