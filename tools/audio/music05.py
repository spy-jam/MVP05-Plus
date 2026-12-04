"""Turn a song into one of MVP 2005's music files: python music05.py song.wav menu1.asf

Reads a .wav itself (16-bit PCM, any rate, mono or stereo); anything else (mp3, wma, flac, m4a...) through FFmpeg if
it's on the PATH, until the Launcher's own decoding is in. Resamples to 48000 Hz and writes EA-XA (eaxa.py).
"""
import os
import shutil
import subprocess
import sys
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eaxa  # noqa: E402


def load(path):
    """-> (int16 array (samples, channels), rate)"""
    if path.lower().endswith(".wav"):
        with wave.open(path) as w:
            if w.getsampwidth() != 2:
                raise ValueError("only 16-bit .wav files")
            x = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, w.getnchannels())
            return x, w.getframerate()
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("this file type needs FFmpeg on the PATH (or convert it to .wav first)")
    raw = subprocess.run([ff, "-v", "error", "-i", path, "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "2",
                          "-ar", "48000", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).reshape(-1, 2), 48000


def convert(src, dst):
    x, rate = load(src)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, 1)
    x = x[:, :2]
    y = eaxa.from_float(eaxa.resample(x, rate)) if rate != eaxa.RATE else x
    data = eaxa.encode(y)
    with open(dst, "wb") as f:
        f.write(data)
    return len(y) / eaxa.RATE, len(data)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    secs, size = convert(sys.argv[1], sys.argv[2])
    print(f"{sys.argv[2]}: {int(secs // 60)}:{int(secs % 60):02d}, {size / 1e6:.1f} MB")
