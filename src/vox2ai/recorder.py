"""Streaming microphone recorder with live RMS/peak levels."""

from __future__ import annotations

import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

from vox2ai.audio_input import start_input_stream
from vox2ai.errors import AudioError


@dataclass(frozen=True)
class RecordedAudio:
    path: Path
    duration_seconds: float
    rms: float


@dataclass(frozen=True)
class AudioLevel:
    rms: float
    peak: float


def compute_rms(audio: np.ndarray) -> float:
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))


class StreamingRecorder:
    """Non-blocking microphone recorder emitting live audio levels (~25 Hz)."""

    def __init__(
        self,
        sample_rate: int = 16000,
        min_duration_seconds: float = 0.5,
        min_rms: float = 0.003,
        input_device: str = "",
        on_audio_level: Callable[[AudioLevel], None] | None = None,
    ) -> None:
        self._sample_rate = sample_rate
        self._min_duration = min_duration_seconds
        self._min_rms = min_rms
        self._input_device = input_device
        self._on_audio_level = on_audio_level
        self._frames: list[np.ndarray] = []
        self._level_frames: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._stream is not None:
                raise AudioError("Recording session already active.")
            self._frames.clear()
            self._level_frames.clear()
            try:
                self._stream = start_input_stream(
                    sample_rate=self._sample_rate,
                    channels=1,
                    dtype="float32",
                    callback=self._callback,
                    device=self._input_device,
                )
            except sd.PortAudioError as exc:
                self._stream = None
                raise AudioError(f"Could not open audio input stream: {exc}") from exc

    def _callback(
        self,
        indata: np.ndarray,
        _frames_count: int,
        _time_info: object,
        status: sd.CallbackFlags,
    ) -> None:
        if status:
            print(f"Audio warning: {status}", file=sys.stderr)
        copied = indata.copy()
        self._frames.append(copied)
        self._level_frames.append(copied)
        if len(self._level_frames) >= 3:
            recent = np.concatenate(self._level_frames, axis=0)
            self._level_frames.clear()
            if self._on_audio_level is not None:
                rms_val = float(np.sqrt(np.mean(recent**2)))
                peak_val = float(np.max(np.abs(recent)))
                self._on_audio_level(AudioLevel(rms=rms_val, peak=peak_val))

    def stop(self) -> RecordedAudio:
        with self._lock:
            if self._stream is None:
                raise AudioError("No active recording session to stop.")
            self._stream.stop()
            self._stream.close()
            self._stream = None
            frames = self._frames

        if not frames:
            raise AudioError("No audio was captured during the recording.")

        audio = np.concatenate(frames, axis=0)
        rms = compute_rms(audio)
        duration = audio.shape[0] / self._sample_rate

        if duration < self._min_duration:
            raise AudioError(f"Recording too short ({duration:.2f}s < {self._min_duration}s).")
        if rms < self._min_rms:
            raise AudioError(
                f"Audio too quiet (RMS {rms:.5f}). Speak louder or choose another mic in Settings."
            )

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            tmp_path = Path(f.name)
        sf.write(str(tmp_path), audio, self._sample_rate)
        return RecordedAudio(path=tmp_path, duration_seconds=duration, rms=rms)

    def cancel(self) -> None:
        with self._lock:
            if self._stream is not None:
                self._stream.stop()
                self._stream.close()
                self._stream = None
            self._frames.clear()
            self._level_frames.clear()
