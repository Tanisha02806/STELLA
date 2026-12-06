import numpy as np
import sounddevice as sd

print("Default input device:", sd.default.device[0])
print()
print("All input devices:")
for i, d in enumerate(sd.query_devices()):
    if d["max_input_channels"] > 0:
        mark = "  <-- default" if i == sd.default.device[0] else ""
        print(f"  [{i}] {d['name']} ({d['hostapi']}){mark}")

print()
print("Recording 6 seconds. Stay quiet for 2 seconds, then say 'Hey Stella, what time is it' clearly.")
audio = sd.rec(int(6 * 16000), samplerate=16000, channels=1, dtype="float32")
sd.wait()
audio = audio[:, 0]

print()
for second in range(6):
    chunk = audio[second * 16000:(second + 1) * 16000]
    rms = float(np.sqrt(np.mean(chunk ** 2)))
    peak = float(np.max(np.abs(chunk)))
    bar = "#" * min(60, int(rms * 3000))
    print(f"second {second + 1}: loudness {rms:.4f}  peak {peak:.3f}  {bar}")

overall = float(np.max(np.abs(audio)))
print()
if overall == 0.0:
    print("RESULT: pure silence. Windows is blocking or muting this microphone for Python.")
elif overall < 0.02:
    print("RESULT: the mic is working but very quiet. Raise the input volume in Windows, or speak closer.")
else:
    print("RESULT: the mic hears you fine. The problem is in Stella's settings, not the mic.")