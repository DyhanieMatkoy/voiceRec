"""
Rename audio files based on generated titles.
Uses the rename_data.json file created by analyze_and_rename.py
"""

import os
import json
import shutil

DIRECTORY = r"E:\pyLearn\voiceRec"

def main():
    json_path = os.path.join(DIRECTORY, "rename_data.json")
    
    if not os.path.exists(json_path):
        print("Файл rename_data.json не найден!")
        print("Сначала запустите analyze_and_rename.py для анализа файлов.")
        return
    
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    print("=" * 60)
    print("ПЕРЕИМЕНОВАНИЕ ФАЙЛОВ")
    print("=" * 60)
    print(f"\nВсего файлов для переименования: {len(data)}")
    print("\nПРЕДПРОСМОТР ИЗМЕНЕНИЙ:")
    print("-" * 60)
    
    for item in data:
        old_name = item["original_filename"]
        new_name = item["new_filename"]
        print(f"\n{old_name}")
        print(f"  -> {new_name}")
    
    print("\n" + "-" * 60)
    answer = input("\nВыполнить переименование? (y/n): ").strip().lower()
    
    if answer != "y":
        print("Отменено.")
        return
    
    # Perform renaming
    renamed = 0
    errors = []
    
    for item in data:
        old_path = os.path.join(DIRECTORY, item["original_filename"])
        new_path = os.path.join(DIRECTORY, item["new_filename"])
        
        # Also rename .txt and .mp3 files
        extensions = [".wav", ".mp3", ".txt"]
        
        for ext in extensions:
            old_file = os.path.splitext(old_path)[0] + ext
            new_file = os.path.splitext(new_path)[0] + ext
            
            if os.path.exists(old_file):
                try:
                    # Rename the file
                    os.rename(old_file, new_file)
                    print(f"✓ {os.path.basename(old_file)} -> {os.path.basename(new_file)}")
                    renamed += 1
                except Exception as e:
                    errors.append(f"{old_file}: {e}")
    
    print(f"\nПереименовано файлов: {renamed}")
    if errors:
        print(f"\nОшибки:")
        for e in errors:
            print(f"  - {e}")

if __name__ == "__main__":
    main()
