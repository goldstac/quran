#!/usr/bin/env python3
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATALOG_DIR = ROOT / "catalog"
INDEX_FILE = CATALOG_DIR / "index.json"

API_BASE = os.environ.get("GROQ_API_BASE", "https://api.groq.com/openai/v1").rstrip("/")
TRANSCRIBE_MODEL = "whisper-large-v3-turbo"
TRANSLATE_MODEL = "whisper-large-v3"
MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_TEXT_CHARS = 20000
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def multipart_body(fields, file_data):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"nasheed.mp3\"\r\n"
        f"Content-Type: audio/mpeg\r\n\r\n".encode()
        + file_data
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def call_groq(path, api_key, fields, file_data):
    body, content_type = multipart_body(fields, file_data)
    req = urllib.request.Request(
        API_BASE + path,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": content_type,
            "User-Agent": "quran-catalog",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"groq answered {e.code}: {detail}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"could not reach groq: {e.reason}") from None
    text = str(payload.get("text", "")).strip()
    if not text:
        raise RuntimeError("groq returned no text")
    return text[:MAX_TEXT_CHARS]


def transcribe(audio_path, api_key):
    data = audio_path.read_bytes()
    ar = call_groq(
        "/audio/transcriptions",
        api_key,
        {"model": TRANSCRIBE_MODEL, "language": "ar", "response_format": "json", "temperature": "0"},
        data,
    )
    en = call_groq(
        "/audio/translations",
        api_key,
        {"model": TRANSLATE_MODEL, "response_format": "json", "temperature": "0"},
        data,
    )
    return {"ar": ar, "en": en}


def main():
    parser = argparse.ArgumentParser(
        description="Transcribe and translate provided nasheeds into catalog/index.json"
    )
    parser.add_argument("--id", help="only this catalog id")
    parser.add_argument("--force", action="store_true", help="redo entries that already have lyrics")
    parser.add_argument("--dry-run", action="store_true", help="list the targets, call nothing")
    args = parser.parse_args()

    if args.id is not None and not ID_RE.fullmatch(args.id):
        print(f"bad id: {args.id}", file=sys.stderr)
        return 2

    api_key = os.environ.get("GROQ_API_KEY", "")
    if not api_key and not args.dry_run:
        print("GROQ_API_KEY is not set", file=sys.stderr)
        return 2

    try:
        index = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"could not read {INDEX_FILE}: {e}", file=sys.stderr)
        return 2

    entries = index.get("nasheeds", [])
    if not isinstance(entries, list):
        print("catalog index has no nasheeds list", file=sys.stderr)
        return 2

    targets = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if args.id is not None and entry.get("id") != args.id:
            continue
        existing = entry.get("lyrics")
        if not args.force and isinstance(existing, dict) and str(existing.get("ar", "")).strip():
            continue
        targets.append(entry)

    if not targets:
        print("nothing to do, every target already has lyrics")
        return 0

    failures = 0
    changed = False
    for entry in targets:
        sid = str(entry.get("id", ""))
        if not ID_RE.fullmatch(sid):
            print(f"skipping entry with bad id {sid!r}", file=sys.stderr)
            failures += 1
            continue
        audio_path = CATALOG_DIR / "audio" / f"{sid}.mp3"
        if not audio_path.is_file():
            print(f"{sid}: audio file missing, skipped")
            continue
        if audio_path.stat().st_size > MAX_AUDIO_BYTES:
            print(f"{sid}: audio file is over the 25 MB groq limit, skipped", file=sys.stderr)
            failures += 1
            continue
        if args.dry_run:
            print(f"{sid}: would transcribe {audio_path.name}")
            continue
        print(f"{sid}: transcribing...", flush=True)
        try:
            lyrics = transcribe(audio_path, api_key)
        except RuntimeError as e:
            print(f"{sid}: {e}", file=sys.stderr)
            failures += 1
            continue
        entry["lyrics"] = lyrics
        changed = True
        print(f"{sid}: {len(lyrics['ar'])} arabic chars, {len(lyrics['en'])} english chars", flush=True)

    if changed and not args.dry_run:
        INDEX_FILE.write_text(
            json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"wrote {INDEX_FILE}")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
