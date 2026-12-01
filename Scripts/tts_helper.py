"""
tts_helper.py - text-to-speech for the English Shorts generators (edge-tts).

Put this file in the Scripts folder, next to english_short_generator.py.

What it does
  * turns a sentence into an MP3 with Microsoft's neural voices (edge-tts: free, needs internet)
  * caches every file on disk, so a sentence is only generated once (re-runs are instant and offline)
  * uses the Hindi voice for Devanagari text and the English voice for everything else
  * never crashes a batch: if the network or edge-tts fails it returns None and the
    generator carries on without that voice line

Install:
    python -m pip install edge-tts

Quick test from the project folder:
    python Scripts\\tts_helper.py "Choose the correct sentence."
    python Scripts\\tts_helper.py "इस शब्द का मतलब है बहुत खुश"
"""
import asyncio
import copy
import hashlib
import os
import random
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, ".."))

# Every value can be overridden in config.json -> "tts" (shared) or -> "<script>" -> "tts" (one script).
TTS_DEFAULTS = {
    "enabled": True,
    "cache_dir": "Audio/TTS",
    "voice_en": "en-IN-NeerjaNeural",
    "voice_hi": "hi-IN-SwaraNeural",
    "rate": "-5%",                    # speaking speed: "-10%" slower, "+10%" faster
    "pitch": "+0Hz",
    "volume": "+0%",
    "retries": 3,
    "phrases": {},
}

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_LATIN = re.compile(r"[A-Za-z]")
_WARNED = set()


def _warn_once(message):
    if message not in _WARNED:
        _WARNED.add(message)
        print(f"Note: {message}")


def _merge(base, extra):
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def settings(config, script_key=None):
    """TTS settings: built-in defaults, then config["tts"], then config[script_key]["tts"]."""
    merged = copy.deepcopy(TTS_DEFAULTS)
    if isinstance(config, dict):
        if isinstance(config.get("tts"), dict):
            _merge(merged, copy.deepcopy(config["tts"]))
        block = config.get(script_key) if script_key else None
        if isinstance(block, dict) and isinstance(block.get("tts"), dict):
            _merge(merged, copy.deepcopy(block["tts"]))
    return merged


def for_video(s):
    """Choose one configured voice for each language and reuse it for a video's speech."""
    selected = copy.deepcopy(s)
    for key in ("voice_en", "voice_hi"):
        voices = selected.get(key)
        if isinstance(voices, (list, tuple)):
            choices = [str(voice).strip() for voice in voices if str(voice).strip()]
            if not choices:
                raise ValueError(f"TTS setting '{key}' must contain at least one voice ID.")
            selected[key] = random.choice(choices)
    return selected


def clean_text(text):
    """Remove the *star* marks used for highlighting and collapse whitespace."""
    text = re.sub(r"\*", "", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()


def detect_lang(text):
    """'hi' when the text is mostly Devanagari, otherwise 'en'."""
    return "hi" if len(_DEVANAGARI.findall(text)) > len(_LATIN.findall(text)) else "en"


def _resolve(folder):
    return folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))


async def _save(text, voice, rate, pitch, volume, path):
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume).save(path)


def _synthesize(text, voice, s, path):
    """Download the speech to path (through a .part file so a crash never leaves a broken MP3)."""
    tmp = path + ".part"
    for attempt in range(1, max(1, int(s.get("retries", 3))) + 1):
        try:
            asyncio.run(_save(text, voice, s["rate"], s["pitch"], s["volume"], tmp))
            if os.path.isfile(tmp) and os.path.getsize(tmp) > 1000:
                os.replace(tmp, path)
                return True
        except ImportError:
            _warn_once("edge-tts is not installed. Run: python -m pip install edge-tts")
            return False
        except Exception as err:                      # network down, service hiccup, no audio returned...
            print(f"   TTS attempt {attempt} failed: {err}")
        time.sleep(1.5 * attempt)
    if os.path.exists(tmp):
        os.remove(tmp)
    return False


def speak(text, s, lang=None, dest=None):
    """Path of an MP3 that reads `text`, or None if it could not be created.

    Without `dest` the file goes into the cache folder under a name made from the text and the voice
    settings, so changing the text, voice or speed automatically creates a new file.
    With `dest` the file is written exactly there (and left alone if it already exists).
    """
    if not s.get("enabled", True):
        return None
    text = clean_text(text)
    if not text:
        return None
    lang = lang or detect_lang(text)
    voice = s["voice_hi"] if lang == "hi" else s["voice_en"]
    if isinstance(voice, (list, tuple)):
        choices = [str(item).strip() for item in voice if str(item).strip()]
        if not choices:
            raise ValueError(f"TTS setting 'voice_{lang}' must contain at least one voice ID.")
        voice = random.choice(choices)

    if dest:
        path = dest
        if os.path.isfile(path):
            return path
    else:
        key = hashlib.sha1("|".join([voice, s["rate"], s["pitch"], s["volume"], text]).encode("utf-8")).hexdigest()[:16]
        words = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30]
        name = f"{lang}_{words}_{key}.mp3" if words else f"{lang}_{key}.mp3"
        path = os.path.join(_resolve(s["cache_dir"]), name)
        if os.path.isfile(path) and os.path.getsize(path) > 1000:
            return path

    os.makedirs(os.path.dirname(path), exist_ok=True)
    print(f"   TTS ({voice}): {text[:60]}")
    return path if _synthesize(text, voice, s, path) else None


def synthesize_phrases(s, phrases):
    """Return phrase audio paths keyed by file stem, using this video's selected voice."""
    if not s.get("enabled", True):
        return {}
    return {
        os.path.splitext(os.path.basename(str(name)))[0]: speak(text, s)
        for name, text in (phrases or {}).items()
    }


def apply_phrase_audio(voice, phrase_audio):
    """Replace configured fixed-phrase files with this video's synthesized audio paths."""
    selected = copy.deepcopy(voice)
    for clip in selected.get("clips", []):
        if not isinstance(clip, dict) or not clip.get("file"):
            continue
        name = os.path.splitext(os.path.basename(str(clip["file"])))[0]
        if name in phrase_audio:
            clip["_tts_phrase_key"] = name
            clip["file"] = phrase_audio[name]
    return selected


if __name__ == "__main__":
    sample = " ".join(sys.argv[1:]) or "Choose the correct sentence."
    result = speak(sample, settings({}))
    print(result or "Could not create the voice file (check your internet connection and that edge-tts is installed).")