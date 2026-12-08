"""Local speech-to-text transcription using faster-whisper."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from faster_whisper import WhisperModel

from vox2ai.errors import TranscriptionError

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

_VAD_PARAMS = {"min_silence_duration_ms": 500}


@dataclass(frozen=True)
class TranscriptionResult:
    raw_text: str
    language: str | None = None


@lru_cache(maxsize=2)
def _load_model(model_name: str) -> WhisperModel:
    return WhisperModel(model_name, device="cpu", compute_type="int8")


def transcribe_audio(
    audio_path: Path,
    model_name: str = "small",
    language: str = "auto",
) -> TranscriptionResult:
    """Transcribe a WAV file using faster-whisper."""
    model = _load_model(model_name)
    lang_arg = None if not language or language == "auto" else language

    segments, info = model.transcribe(
        str(audio_path),
        language=lang_arg,
        vad_filter=True,
        vad_parameters=_VAD_PARAMS,
        condition_on_previous_text=False,
        no_speech_threshold=0.65,
        log_prob_threshold=-1.0,
        compression_ratio_threshold=2.4,
    )
    text = " ".join(segment.text.strip() for segment in segments).strip()
    if not text:
        raise TranscriptionError("No speech detected in recording.")

    detected_lang = info.language if info else lang_arg
    return TranscriptionResult(raw_text=text, language=detected_lang)
