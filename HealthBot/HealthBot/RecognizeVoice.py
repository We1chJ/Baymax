#!/usr/bin/env python3
from faster_whisper import WhisperModel

# Choose your hardware configuration:

# For CPU:
model = WhisperModel("base", device="cpu", compute_type="int8")

# For NVIDIA GPU (uncomment below and comment out the CPU line above):
# model = WhisperModel("large-v3-turbo", device="cuda", compute_type="float16")

segments, info = model.transcribe("/home/detch/ros2_ws/src/rPPG/HealthBot/HealthBot/Fish.mp3", beam_size=5)

print(
    f"Detected language '{info.language}' with probability"
    f" {info.language_probability:.2f}"
)

for segment in segments:
  print(
    f"[{segment.start:.2f}s -> {segment.end:.2f}s] {segment.text}"
    )
  if "Good" in segment.text:
    break