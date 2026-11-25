"""Speech to text for a spoken explanation, on this machine.

The page records in the browser and posts the audio; `Transcriber` turns it
into text. The real one is faster-whisper, an optional install: without it
the page still works, by typing. Nothing leaves the machine.

The routes take the transcriber from the app state, so tests hand in a fake
and no test needs a model file.
"""

from __future__ import annotations

import io
import threading
from typing import Protocol

#: The largest recording accepted, in bytes: about half an hour of speech as
#: a browser encodes it, far past any explanation.
MAX_AUDIO_BYTES = 25 * 1024 * 1024

DEFAULT_MODEL = "small"

NOT_INSTALLED = ("Speech to text is not installed on this machine, so type your explanation instead. "
                 "To add it: pip install faster-whisper")


class TranscribeError(RuntimeError):
    """The recording could not be turned into text; the message is for the owner."""


class Transcriber(Protocol):
    def transcribe(self, audio: bytes) -> str: ...


SAMPLE_RATE = 16000


def decode(audio: bytes):
    """A recording in whatever container the browser made, as the mono
    16 kHz float samples the model takes. Decoded here with PyAV, which the
    speech package brings with it, rather than by the package's own helper:
    that helper passes PyAV an argument newer releases of it no longer take."""
    import av
    import numpy

    pieces = []
    with av.open(io.BytesIO(audio), mode="r") as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                pieces.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):  # what the resampler still holds
            pieces.append(out.to_ndarray().reshape(-1))
    if not pieces:
        return numpy.zeros(0, dtype="float32")
    return numpy.concatenate(pieces).astype("float32") / 32768.0


def _preload_gpu_libraries() -> None:
    """Make the graphics libraries findable when they were installed as
    Python packages (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`) and not
    system-wide: the loader does not look inside site-packages, so each is
    opened by its path first. Harmless, and silent, when they are not there."""
    import ctypes
    import importlib.util
    from pathlib import Path

    for package in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            spec = importlib.util.find_spec(package)
        except (ImportError, ValueError):
            continue
        for base in (spec.submodule_search_locations or []) if spec else []:
            for library in sorted((Path(base) / "lib").glob("*.so*")):
                try:
                    ctypes.CDLL(str(library), mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


class WhisperTranscriber:
    """faster-whisper, loaded on first use and kept: on a graphics card when
    one will take it, else on the processor with 8-bit weights."""

    def __init__(self, model: str = DEFAULT_MODEL):
        self.model_name = model
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise TranscribeError(NOT_INSTALLED) from None
        _preload_gpu_libraries()
        for device, compute in (("cuda", "float16"), ("cpu", "int8")):
            try:
                model = WhisperModel(self.model_name, device=device, compute_type=compute)
                # Loading can succeed where running cannot (a card with no
                # usable libraries): a second of silence settles it now.
                import numpy

                list(model.transcribe(numpy.zeros(16000, dtype="float32"))[0])
                return model
            except Exception:
                continue
        raise TranscribeError("The speech-to-text model could not be loaded. Type your explanation instead.")

    def transcribe(self, audio: bytes) -> str:
        with self._lock:  # one recording at a time: the model is not shared safely
            if self._model is None:
                self._model = self._load()
            try:
                samples = decode(audio)
                if samples.size < SAMPLE_RATE // 4:  # under a quarter of a second: a slip of the key
                    raise TranscribeError("That recording was too short to hear. Try again.")
                segments, _ = self._model.transcribe(samples, vad_filter=True)
                text = " ".join(segment.text.strip() for segment in segments).strip()
            except TranscribeError:
                raise
            except Exception:
                raise TranscribeError("That recording could not be read. Try again, or type your explanation.") from None
        if not text:
            raise TranscribeError("No speech was heard in that recording. Try again, closer to the microphone.")
        return text
