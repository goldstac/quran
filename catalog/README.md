# Provided Nasheeds catalog

When running from source, the app reads `index.json` and assets from this checkout. Packaged builds fetch them from the public `development` branch of this repository. Add the MP3 and cover image to this folder, then add an entry to the `nasheeds` array:

```json
{
  "id": "example-nasheed",
  "title": "Example Nasheed",
  "munshid": "Munshid Name",
  "cover": "covers/example-nasheed.jpg",
  "audio": "audio/example-nasheed.mp3"
}
```

Use a unique lowercase ID made from letters, numbers, and hyphens, up to 55 characters. The cover filename must use that ID and end in `.jpg`, `.jpeg`, `.png`, or `.webp`. The MP3 filename must use that ID and end in `.mp3`. Keep the metadata valid JSON. Packaged builds pick up a change after it is pushed to `development`, within five minutes or immediately after Refresh is clicked. Switch the source branch back to `main` before shipping the catalog to regular app users.

## Lyrics

An entry can carry bilingual lyrics in an optional `lyrics` object:

```json
"lyrics": {
  "ar": "Arabic text as sung",
  "en": "English translation"
}
```

When `lyrics` is present, the row in Provided Nasheeds gets a lyrics button that opens both languages in a modal. Each string is capped at 20000 characters and blank strings are dropped.

To fill the lyrics in, use Groq's whisper models:

- Locally: `GROQ_API_KEY=... python3 transcribe-catalog.py` (add `--id <catalog-id>` for one nasheed, `--force` to redo one that already has lyrics, `--dry-run` to list the targets). It transcribes the Arabic with `whisper-large-v3-turbo`, translates with `whisper-large-v3`, and writes both into `index.json`.
- In Actions: run the **Catalog lyrics** workflow (Run workflow, pick `development`, optional `id` and `force` inputs). It uses the repo's `GROQ_API_KEY` secret and commits the updated `index.json` back to the branch.

Whisper hears sung lyrics imperfectly, so read the result and edit `index.json` by hand before publishing. The audio must be an MP3 under 25 MB in `audio/`.
