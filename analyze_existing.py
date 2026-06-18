"""
Analyze existing transcriptions and generate a report with suggested titles.
Uses local keyword analysis (no API required).
"""

import os
import glob
import json
from datetime import datetime

DIRECTORY = r"E:\pyLearn\voiceRec"

def analyze_transcription(text):
    """Analyze transcription and extract topic keywords."""
    text_lower = text.lower()
    
    # Topic detection patterns
    topics = {
        "Юридические вопросы": ["суд", "адвокат", "иск", "заявление", "ходатайство", "обжаловать", "инстанция", "решение суда"],
        "Алименты": ["алимент", "ребенок", "бывш", "развод", "отец", "мать", "содержание"],
        "Финансы/Деньги": ["деньг", "заработ", "оплат", "стоимост", "цена", "бюджет", "расход", "доход"],
        "Работа": ["работ", "заказ", "клиент", "услуг", "проект", "сделк", "договор"],
        "Недвижимость": ["квартир", "дом", "жиль", "съем", "аренд", "покупк", "продаж"],
        "Техника": ["техник", "ремонт", "android", "телефон", "компьютер", "прошивк"],
        "Бизнес/Маркетинг": ["бизнес", "клиент", "раскрут", "подписчик", "youtube", "канал", "маркетинг"],
        "Психология": ["психолог", "чувств", "эмоци", "пережив", "обид", "прощен"],
        "Семья": ["семь", "муж", "жен", "дет", "родител", "бабушк", "дедушк"],
        "Здоровье": ["здоровь", "болезн", "боль", "больниц", "лечен"],
        "Управление": ["управлен", "тимлид", "менеджмент", "руковод", "команд"],
    }
    
    detected = []
    for topic, keywords in topics.items():
        score = sum(1 for kw in keywords if kw in text_lower)
        if score >= 2:
            detected.append((topic, score))
    
    # Sort by score
    detected.sort(key=lambda x: x[1], reverse=True)
    
    return [t[0] for t in detected[:3]] if detected else ["Общие разговоры"]

def generate_title_from_topics(topics, text):
    """Generate a filename from detected topics."""
    if not topics:
        return "Разговор"
    
    main_topic = topics[0]
    
    # Create short title
    title_map = {
        "Юридические вопросы": "Юридические_вопросы",
        "Алименты": "Алименты_суд",
        "Финансы/Деньги": "Финансы",
        "Работа": "Рабочие_вопросы",
        "Недвижимость": "Жилищные_вопросы",
        "Техника": "Техника",
        "Бизнес/Маркетинг": "Бизнес_маркетинг",
        "Психология": "Психология",
        "Семья": "Семейные_разговоры",
        "Здоровье": "Здоровье",
        "Управление": "Управление",
        "Общие разговоры": "Разговоры",
    }
    
    return title_map.get(main_topic, main_topic.replace("/", "_"))

def get_file_info(filename):
    """Extract date from filename."""
    try:
        # Format: recording_YYYYMMDD_HHMMSS_...
        parts = filename.replace("recording_", "").split("_")
        if len(parts) >= 2:
            date_str = parts[0]  # YYYYMMDD
            time_str = parts[1]  # HHMMSS
            dt = datetime.strptime(f"{date_str}_{time_str}", "%Y%m%d_%H%M%S")
            return dt.strftime("%Y-%m-%d %H:%M")
    except:
        pass
    return "Unknown date"

def main():
    print("=" * 70)
    print("АНАЛИЗ СУЩЕСТВУЮЩИХ ТРАНСКРИПЦИЙ")
    print("=" * 70)
    
    # Get all transcription files
    txt_files = glob.glob(os.path.join(DIRECTORY, "recording_*.txt"))
    
    if not txt_files:
        print("\nТранскрипции не найдены!")
        return
    
    print(f"\nНайдено транскрипций: {len(txt_files)}")
    
    results = []
    
    for txt_path in sorted(txt_files):
        filename = os.path.basename(txt_path)
        base_name = filename.replace(".txt", "")
        
        print(f"\nАнализ: {filename}")
        
        # Read transcription
        with open(txt_path, "r", encoding="utf-8") as f:
            text = f.read()
        
        # Analyze
        topics = analyze_transcription(text)
        title = generate_title_from_topics(topics, text)
        date_info = get_file_info(filename)
        
        # Check for WAV file size
        wav_path = txt_path.replace(".txt", ".wav")
        mp3_path = txt_path.replace(".txt", ".mp3")
        
        file_size = 0
        audio_file = ""
        if os.path.exists(wav_path):
            file_size = os.path.getsize(wav_path)
            audio_file = "WAV"
        elif os.path.exists(mp3_path):
            file_size = os.path.getsize(mp3_path)
            audio_file = "MP3"
        
        size_mb = file_size / (1024 * 1024)
        
        # Estimate duration (rough: ~1MB per minute for MP3)
        duration_est = f"~{int(size_mb)} мин" if audio_file == "MP3" else f"~{int(size_mb/10)} мин"
        
        result = {
            "original_filename": base_name,
            "txt_filename": filename,
            "date": date_info,
            "topics": topics,
            "suggested_title": title,
            "new_filename": f"{title}_{base_name.replace('Диктофон_Pro_', '')}.wav",
            "size_mb": round(size_mb, 2),
            "duration_estimate": duration_est,
            "transcription_length": len(text),
            "transcription_preview": text[:500] + "..." if len(text) > 500 else text
        }
        results.append(result)
        
        print(f"  Дата: {date_info}")
        print(f"  Темы: {', '.join(topics)}")
        print(f"  Предложенное название: {title}")
        print(f"  Размер: {size_mb:.2f} MB ({audio_file})")
    
    # Generate report
    print("\n" + "=" * 70)
    print("ОТЧЕТ")
    print("=" * 70)
    
    report_lines = []
    report_lines.append("# Отчет по аудиозаписям\n\n")
    report_lines.append(f"Дата анализа: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")
    report_lines.append(f"Всего записей: {len(results)}\n\n")
    
    # Summary table
    report_lines.append("## Сводная таблица\n\n")
    report_lines.append("| # | Дата | Темы | Название | Размер |\n")
    report_lines.append("|---|------|------|----------|--------|\n")
    
    for i, r in enumerate(results, 1):
        topics_str = ", ".join(r["topics"][:2])
        report_lines.append(f"| {i} | {r['date']} | {topics_str} | {r['suggested_title']} | {r['size_mb']} MB |\n")
    
    # Detailed info
    report_lines.append("\n\n## Детальная информация\n\n")
    
    for r in results:
        report_lines.append(f"### {r['original_filename']}\n\n")
        report_lines.append(f"- **Дата записи:** {r['date']}\n")
        report_lines.append(f"- **Темы:** {', '.join(r['topics'])}\n")
        report_lines.append(f"- **Предложенное название:** `{r['suggested_title']}`\n")
        report_lines.append(f"- **Новое имя файла:** `{r['new_filename']}`\n")
        report_lines.append(f"- **Размер:** {r['size_mb']} MB\n")
        report_lines.append(f"- **Длина транскрипции:** {r['transcription_length']} символов\n\n")
        report_lines.append(f"**Фрагмент транскрипции:**\n```\n{r['transcription_preview']}\n```\n\n")
        report_lines.append("---\n\n")
    
    # Quality assessment
    report_lines.append("## Оценка качества транскрипции\n\n")
    
    poor_quality = []
    for r in results:
        # Check for common transcription errors
        text = r["transcription_preview"]
        error_indicators = [
            text.count("что ты хочешь") > 3,  # Repetition error
            "шестая," in text and text.count("шестая") > 5,  # Loop error
            len(text) < 50,  # Too short
        ]
        if any(error_indicators):
            poor_quality.append(r["original_filename"])
    
    if poor_quality:
        report_lines.append("### Файлы с возможными проблемами качества:\n\n")
        for f in poor_quality:
            report_lines.append(f"- `{f}`\n")
        report_lines.append("\n**Рекомендации по улучшению:**\n")
        report_lines.append("1. Использовать модель Whisper `large-v3` вместо `base`\n")
        report_lines.append("2. Проверить качество исходного аудио\n")
        report_lines.append("3. Разделить длинные файлы на части\n")
    
    # Save report
    report_path = os.path.join(DIRECTORY, "audio_report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.writelines(report_lines)
    print(f"\nОтчет сохранен: {report_path}")
    
    # Save JSON for renaming
    json_path = os.path.join(DIRECTORY, "rename_data.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"Данные для переименования: {json_path}")
    
    # Print summary
    print("\n" + "=" * 70)
    print("КРАТКАЯ СВОДКА ПО ТЕМАМ")
    print("=" * 70)
    
    topic_counts = {}
    for r in results:
        for t in r["topics"]:
            topic_counts[t] = topic_counts.get(t, 0) + 1
    
    for topic, count in sorted(topic_counts.items(), key=lambda x: x[1], reverse=True):
        print(f"  {topic}: {count} записей")

if __name__ == "__main__":
    main()
