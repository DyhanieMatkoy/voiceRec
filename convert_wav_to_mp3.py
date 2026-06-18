import os
import subprocess
import glob

# Directory with WAV files
directory = r"E:\pyLearn\voiceRec"

# Find all WAV files
wav_files = glob.glob(os.path.join(directory, "*.wav"))

print(f"Found {len(wav_files)} WAV files to convert")

for wav_file in wav_files:
    mp3_file = wav_file.replace(".wav", ".mp3")
    
    # Skip if MP3 already exists
    if os.path.exists(mp3_file):
        print(f"Skipping (MP3 exists): {os.path.basename(wav_file)}")
        continue
    
    print(f"Converting: {os.path.basename(wav_file)}")
    
    # Convert using ffmpeg
    cmd = [
        "ffmpeg",
        "-i", wav_file,
        "-acodec", "libmp3lame",
        "-q:a", "2",  # High quality VBR
        "-y",  # Overwrite if exists
        mp3_file
    ]
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    
    if result.returncode == 0:
        print(f"  -> Created: {os.path.basename(mp3_file)}")
    else:
        print(f"  -> Error: {result.stderr[:200]}")

print("\nConversion complete!")
