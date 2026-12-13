# AGENTS.md — working on NexusMovie with an AI agent

Read this before changing code. It states what the project is, the rules
that must not be broken, and the limits of what you can verify.

## What this is

NexusMovie is a small, no-install Windows app that organises a personal
movie/TV archive. The user runs it occasionally to tidy up; it is
deliberately **not** a media server and must never become something the
user depends on running all the time. Files stay in plain folders with
posters saved inside each title's own folder.

## Stack and layout

- Pure Python 3 standard library. **No third-party dependencies, ever.**
  The Windows package bundles the embeddable Python and mpv; anything
  needing pip breaks the no-install promise.
- `app/app.py` — HTTP server, JSON API, scanning, TMDB client,
  organisation, playback tracking.
- `app/parser.py` — scene filename parsing. Pure functions, easily tested.
- `app/index.html` — the whole UI, one file, Persian RTL.
- `data/` — runtime state (`config.json`, `library.json`, `undo.json`).
  Never commit real user data or a real TMDB key.

## Hard rules

1. **Never overwrite a user file.** Organisation skips existing
   destinations, reports them in the preview, and records every move so
   undo stays valid even if a run fails halfway.
2. **Preview before moving.** No code path may rename or move files
   without the user seeing the plan first.
3. **Posters live with the files**, not inside the app: `folder.jpg` in a
   title's own folder once organised, `<filename>-poster.jpg` beside the
   file before that. `library.json` stores only the path.
4. **TMDB key handling:** accept both the v3 API key and the v4 Read
   Access Token. Errors must be clear Persian messages that say what is
   wrong and what to do (missing key, invalid key, no connection) —
   never a silent failure or a raw exception.
5. **No background service, no autostart, no telemetry.** The app runs
   when the user opens it and stops when they close it.
6. **Persian RTL UI.** New strings go in Persian; file paths and titles
   stay LTR where they are paths/titles.
7. Playback is optional convenience (bundled mpv, resume, watched).
   Do not grow it into a player project; if it causes trouble, removing
   it is acceptable.

## Limits — what you cannot verify

- The development environment is Linux. Windows-only behaviour
  (`desktop.ini` folder icons, `attrib`, mpv named-pipe IPC,
  `os.startfile`) cannot be executed there. Mark such changes as
  untested on Windows and keep them small and guarded by
  `sys.platform == 'win32'`.
- TMDB responses need a real key; without one, test with fixtures and
  say so. Do not invent TMDB fields — check the API shape first.
- Filename parsing is heuristic. Add a test case for every new pattern
  you support, using realistic scene names, and run the parser tests
  before claiming a fix.

## Testing

- Parser: table-driven cases in the style of
  `Silo.S03E08.1080p.WEB-DL.x265.mkv → episode, Silo, S3, E8`.
- End-to-end: create sparse fake video files (>20 MB), scan, preview,
  organise, undo, and confirm every file is back where it started.
  Include a duplicate-copy case to prove nothing is overwritten.
- UI: screenshot at a desktop size and a short/narrow size; check the
  densest view (series detail with missing episodes), not only the grid.
- Report exactly what you ran and saw. "Should work" is not a result.

## Packaging

The Windows zip contains `app/`, the embeddable Python in `python/`,
`mpv/mpv.exe`, `start.bat`, an empty `data/` and the README files.
Rebuild it after any code change and test the zip's integrity before
handing it over.
