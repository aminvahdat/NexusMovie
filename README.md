# NexusMovie

**Your movie archive, organised — run it once in a while, not forever.**

NexusMovie is a small, no-install Windows app that collects movies and TV
shows scattered across your folders, recognises them from their file names,
fetches posters and details from TMDB, and — when you ask it to — renames
and files everything into a clean archive:

```
Archive/
  Movies/Weapons (2025)/Weapons (2025) [1080p].mkv
  Series/Silo/Season 03/Silo - S03E08 [1080p].mkv
```

It is built for people whose archive is mostly MKV files with embedded
subtitles and who do not want a heavy media server running all the time.
Open it, tidy up, close it. Your files stay yours, in plain folders, with
posters saved inside each title's own folder.

![NexusMovie](docs/screenshot.png)

## Features

- Scans several source folders and gathers everything in one library
- Recognises movies, series, seasons and episodes from scene-style names
  (`Silo.S03E08.1080p.WEB-DL.mkv`, `Weapons.2025.1080p.mkv`)
- Posters, titles, year, rating and overview from TMDB; posters are saved
  locally next to your files, so the library works offline afterwards
- Manual match correction when TMDB picks the wrong title
- Missing-episode detection per season
- Folder organisation with a full preview before anything moves, duplicate
  protection, and one-click undo
- Folder posters in Windows Explorer (`folder.jpg` + folder icon)
- Optional playback through the bundled mpv with resume position,
  watched marks and automatic Persian subtitle selection
- Persian RTL interface

## Quick start (Windows)

1. Download the release zip and extract it anywhere.
2. Run `start.bat`. The app opens in your browser.
3. In **Settings**, add your movie folders (one per line) and the archive
   destination folder.
4. Get a free TMDB key: register at themoviedb.org, then
   Settings → API. Paste either the API Key (v3) or the Read Access
   Token (v4) into NexusMovie settings.
5. Press **Scan folders**, then **Fetch posters**.
6. Press **Organise folders**, review the preview, confirm.

No installation, no account, no background service. Delete the folder and
it is gone; your organised archive remains.

## Notes

- Files smaller than 20 MB are ignored (samples and extras).
- Organisation never overwrites: if a destination already exists, that
  file is skipped and reported in the preview.
- Undo restores the last organisation run.

## Development

Pure Python 3 standard library — no dependencies. Run locally with
`python app/app.py`. See `AGENTS.md` if you work on the code with an AI
agent.

## Licence

MIT. Posters and metadata are provided by TMDB; this product uses the
TMDB API but is not endorsed or certified by TMDB.
