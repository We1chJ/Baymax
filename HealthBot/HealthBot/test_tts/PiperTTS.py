import wave
from piper_tts import PiperVoice

# Download: pip3 install --break-system-packages piper-tts
# Use: python3 -m piper_tts.download_voices en_US-lessac-medium

voice = PiperVoice.load("en_US-lessac-medium.onnx")
with wave.open("test.wav", "wb") as wav_file:
    voice.synthesize_wav("Welcome to the world of speech synthesis!", wav_file)