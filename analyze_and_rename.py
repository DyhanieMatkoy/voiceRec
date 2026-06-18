"""
Transcribe WAV files and generate meaningful titles using Whisper and DeepSeek API.
Creates a report of all recordings with suggested new filenames.
"""

import os
import glob
import json
import whisper
from openai import OpenAI

# Configuration
DIRECTORY = r"E:\pyLearn\voiceRec"
WHISPER_MODEL = "large-v3"  # Better quality than "base"
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")

def get_wav_files():
    """Get all WAV files in directory."""
    return glob.glob(os.path.join(DIRECTORY, "*.wav"))

def get_existing_transcriptions():
    """Get list of files that already have transcriptions."""
    txt_files = glob.glob(os.path.join(DIRECTORY, "recording_*.txt"))
    return {os.path.basename(f).replace(".txt", "") for f in txt_files}

def transcribe_file(wav_path, model):
    """Transcribe a single WAV file."""
    print(f"  Transcribing with {WHISPER_MODEL}...")
    result = model.transcribe(wav_path, language="ru", task="transcribe")
    return result["text"]

def generate_title_with_deepseek(transcription, filename):
    """Use DeepSeek to generate a meaningful title from transcription."""
    if not DEEPSEEK_API_KEY:
        return generate_title_locally(transcription)
    
    client = OpenAI(
        api_key=DEEPSEEK_API_KEY,
        base_url="https://api.deepseek.com/v1"
    )
    
    prompt = f"""Проанализируй транскрипцию аудиозаписи и предложи краткое, содержательное название файла на русском языке.

Имя файла: {filename}

Транскрипция (первые3000 символов):
{transcription[:3000]...

Требования к названию:
1. Отражать основную тему или содержание записи
2. Быть кратким (2-5 слов)
3. Не содержать спецсимволов,不适合 для имени файла
4. На русском языке

Ответь только с предложенным названием, без объяснений."""

    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=50,
            temperature=0.3
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"    DeepSeek error: {e}")
        return generate_title_locally(transcription)

def generate_title_locally(transcription):
    """Generate a simple title based on keywords in transcription."""
    # Simple keyword extraction for basic topics
    keywords = {
        "алимент": "Алименты_юридические_вопросы",
        "суд": "Судебные_разбирательства",
        "работ": "Рабочие_вопросы",
        "деньг": "Финансовые_вопросы",
        "квартир": "Жилищные_вопросы",
        "техник": "Техника_и_ремонт",
        "психолог": "Психология",
        "управлен": "Управление_и_менеджмент",
        "раскрут": "Маркетинг_и_раскрутка",
        "клиент": "Работа_с_клиентами",
        "бизнес": "Бизнес",
        "проект": "Проекты",
        "семь": "Семейные_вопросы",
        "ребен": "Дети_и_воспитание",
        "здоровь": "Здоровье",
        "болезн": "Болезнь",
    }
    
    text_lower = transcription.lower()
    for keyword, title in keywords.items():
        if keyword in text_lower:
            return title
    
    return "Разговор_на_разные_темы"

def format_duration(seconds):
    """Format duration in human-readable format."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if hours > 0:
        return f"{hours}ч {minutes}м {secs}с"
    elif minutes > 0:
        return f"{minutes}м {secs}с"
    else:
        return f"{secs}с"

def get_audio_duration(wav_path):
    """Get audio duration using whisper."""
    try:
        import librosa
        duration = librosa.get_duration(filename=wav_path)
        return duration
    except:
        return0

def main():
    print("=" * 60)
    print("АНАЛИЗ И ПЕРЕИМЕНОВАНИЕ АУДИОЗАПИСЕЙ")
    print("=" * 60)
    
    # Load Whisper model
    print(f"\nЗагрузка модели Whisper {WHISPER_MODEL}...")
    model = whisper.load_model(WHISPER_MODEL, device="cuda" if whisper.torch.cuda.is_available() else "cpu")
    
    # Get files
    wav_files = get_wav_files()
    existing_transcriptions = get_existing_transcriptions()
    
    print(f"\nНайдено WAV файлов: {len(wav_files)}")
    print(f"Уже есть транскрипции: {len(existing_transcriptions)}")
    
    # Analyze each file
    results = []
    
    for i, wav_path in enumerate(wav_files, 1):
        filename = os.path.basename(wav_path)
        base_name = os.path.splitext(filename)[0]
        txt_path = wav_path.replace(".wav", ".txt")
        
        print(f"\n[{i}/{len(wav_files)}] {filename}")
        
        # Check if transcription exists
        if base_name in existing_transcriptions:
            print(f"  Загрузка существующей транскрипции...")
            with open(txt_path, "r", encoding="utf-8") as f:
                transcription = f.read()
        else:
            # Transcribe
            transcription = transcribe_file(wav_path, model)
            # Save transcription
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(transcription)
            print(f"  Транскрипция сохранена")
        
        # Get duration
        duration = get_audio_duration(wav_path)
        duration_str = format_duration(duration)
        
        # Generate title
        print(f"  Генерация названия...")
        suggested_title = generate_title_with_deepseek(transcription, filename)
        
        # Clean title for filename
        clean_title = "".join(c if c.isalnum() or c in " _-" else "_" for c in suggested_title)
        clean_title = clean_title.strip("_ ")[:50]
        
        # Create new filename
        date_part = filename.split("_")[1] if "_" in filename else ""
        new_filename = f"{date_part}_{clean_title}.wav" if date_part else f"{clean_title}.wav"
        
        result = {
            "original_filename": filename,
            "suggested_title": suggested_title,
            "new_filename": new_filename,
            "duration": duration_str,
            "duration_seconds": duration,
            "transcription_preview": transcription[:500] + "..." if len(transcription) > 500 else transcription,
            "transcription_full": transcription,
            "txt_path": txt_path
        }
        results.append(result)
        
        print(f"  Тема: {suggested_title}")
        print(f"  Длительность: {duration_str}")
    
    # Generate report
    print("\n" + "=" * 60)
    print("ОТЧЕТ ПО АУДИОЗАПИСЯМ")
    print("=" * 60)
    
    report_lines = []
    report_lines.append("# Отчет по аудиозаписям\n")
    report_lines.append(f"Всего файлов: {len(results)}\n\n")
    report_lines.append("| # | Оригинальное имя | Тема | Длительность | Предложенное имя |\n")
    report_lines.append("|---|------------------|------|--------------|------------------|\n")
    
    for i, r in enumerate(results, 1):
        report_lines.append(f"| {i} | {r['original_filename'][:40]} | {r['suggested_title']} | {r['duration']} | {r['new_filename']} |\n")
    
    # Add detailed summaries
    report_lines.append("\n\n## Детальное содержание\n\n")
    for r in results:
        report_lines.append(f"### {r['original_filename']}\n\n")
        report_lines.append(f"**Тема:** {r['suggested_title']}\n\n")
        report_lines.append(f"**Длительность:** {r['duration']}\n\n")
        report_lines.append(f"**Фрагмент транскрипции:**\n```\n{r['transcription_preview']}\n```\n\n")
        report_lines.append("---\n\n")
    
    # Save report
    report_path = os.path.join(DIRECTORY, "audio_report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.writelines(report_lines)
    print(f"\nОтчет сохранен: {report_path}")
    
    # Save JSON for renaming script
    json_path = os.path.join(DIRECTORY, "rename_data.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"Данные для переименования: {json_path}")
    
    return results

if __name__ == "__main__":
    main()
