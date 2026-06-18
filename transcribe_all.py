"""
Transcribe all WAV files using Whisper large-v3 model.
"""

import whisper
import os
import glob
import sys
from datetime import datetime

DIRECTORY = r"E:\pyLearn\voiceRec"

def main():
    print("=" * 60)
    print("ТРАНСКРИБАЦИЯ WAV ФАЙЛОВ (Whisper large-v3)")
    print("=" * 60)
    
    # Load model
    print("\nЗагрузка модели Whisper large-v3...")
    print("Это может занять несколько минут при первом запуске...")
    
    device = "cuda" if whisper.torch.cuda.is_available() else "cpu"
    print(f"Устройство: {device}")
    
    model = whisper.load_model("large-v3", device=device)
    print("Модель загружена!")
    
    # Get WAV files
    wav_files = sorted(glob.glob(os.path.join(DIRECTORY, "*.wav")))
    print(f"\nНайдено WAV файлов: {len(wav_files)}")
    
    if not wav_files:
        print("WAV файлы не найдены!")
        return
    
    # Process each file
    for i, wav_path in enumerate(wav_files, 1):
        filename = os.path.basename(wav_path)
        txt_path = wav_path.replace(".wav", ".txt")
        
        print(f"\n[{i}/{len(wav_files)}] {filename}")
        print(f"  Начало: {datetime.now().strftime('%H:%M:%S')}")
        
        # Get file size
        size_mb = os.path.getsize(wav_path) / (1024 * 1024)
        print(f"  Размер: {size_mb:.1f} MB")
        
        # Transcribe
        try:
            result = model.transcribe(
                wav_path,
                language="ru",
                task="transcribe",
                verbose=False
            )
            
            text = result["text"]
            
            # Save transcription
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(text)
            
            print(f"  Готово: {datetime.now().strftime('%H:%M:%S')}")
            print(f"  Сохранено: {os.path.basename(txt_path)}")
            print(f"  Символов: {len(text)}")
            
        except Exception as e:
            print(f"  ОШИБКА: {e}")
            continue
    
    print("\n" + "=" * 60)
    print("ТРАНСКРИБАЦИЯ ЗАВЕРШЕНА!")
    print("=" * 60)

if __name__ == "__main__":
    main()
