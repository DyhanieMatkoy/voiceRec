"""Запускаем bot.__main__-подобную логику из чужой cwd, чтобы убедиться,
что sys.path-патч отрабатывает и `handlers`/`services`/`config` импортируются."""
import runpy
import sys
import os

# Симуляция: cwd = родительский каталог, а не tg_transcribe_bot.
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
print("cwd:", os.getcwd())

# Импортируем bot.py как модуль — сработает sys.path-инъекция на первом шаге.
import importlib.util
spec = importlib.util.spec_from_file_location(
    "bot", os.path.join(os.getcwd(), "tg_transcribe_bot", "bot.py")
)
mod = importlib.util.module_from_spec(spec)
# Достаточно выполнить верхний уровень (импорты), не вызывая main().
try:
    spec.loader.exec_module(mod)
except SystemExit:
    pass

# Если дошли сюда без ModuleNotFoundError — импорты пакетов прошли.
print("OK: bot module imported, packages resolved")
print("has main:", hasattr(mod, "main"))
print("has _log_runtime_info:", hasattr(mod, "_log_runtime_info"))
sys.exit(0)
