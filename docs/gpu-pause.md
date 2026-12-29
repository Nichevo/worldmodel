# Pausing the app's local AI from another program (such as Forge)

Another program can tell the app to keep off the graphics card and give it back when it is done.
It works with one small file: nothing to install, no port and no password. It is the same format
Newsdesk uses, so a tool that pauses Newsdesk pauses this app too, with a different folder.

- **Pause:** write `%LOCALAPPDATA%\Worldmodel\gpu-pause.json`
- **Resume:** delete that file (or let its `until` time pass)
- **Watch:** read `%LOCALAPPDATA%\Worldmodel\gpu-state.json`

The program has to run as the same Windows user as the app's API window. The environment variable
`WORLDMODEL_GPU_DIR` moves the folder; without `LOCALAPPDATA` it is `<user folder>/state`
(`var/user/state`). Settings > Local AI > "Let other programs pause the local AI" off makes the app
ignore the file.

## What stops and what goes on

Pausing stops every call the app makes to models in Ollama: Ask AI answers and their search query,
the AI forecaster, Draft from a link on Predictions, the AI part of the query builder, satellite
area scans and checks, and the AI note on watched-zone reports. Pages, maps, refresh, satellite
pictures and everything else carry on.

- A question asked by hand (Ask AI, the forecaster, Draft) says the AI is paused, by whom, why and
  until when, and is not tried again by itself: ask again once the pause ends.
- Satellite scans wait on the square they were at ("Waiting, then carrying on" on the Satellite
  page) and carry on by themselves after the pause.
- A watched-zone check made during a pause has no AI note; its pictures and figures are kept.
- The query builder reads plain words only.

## Less memory while paused

With Settings > Local AI > "Use less memory while paused" on (the default), a pause also shrinks the app's
ordinary memory (about 8 GB in all while idle on the PC it was measured on, 28 Dec 2026):

- the helper program's idle workers stop (about 1.6 GB); a job started during the pause starts them, and they
  stop again once it is done;
- all but one of the extra reading processes stop (about 0.45 GB each; "Reading processes kept while paused");
  their calls go to the ones left;
- the main process lets go of the answers and map layers it kept read from disk, holds its database to 1 GB, and
  hands the freed memory back to Windows.

Pages, the ship, plane and camera collectors and refreshes keep going; some pages are slower the first time they
are opened. When the pause ends the readers start again, the database gets its usual room back, and the rest fills
up again as pages are opened. A database rebuild (after a refresh finds new data) is a program of its own and can
use far more memory; it is not held back by a pause.

`memorySlim` in the state file is true while this holds.

## Pause file `gpu-pause.json` (the other program writes it)

The app is paused while this file exists, or until its `until` time. It can be empty. If it isn't,
it's a JSON object, and every field is optional:

| Field | Default | Meaning |
|---|---|---|
| `by` | `"another program"` | Who asked, shown in the app (max 40 characters) |
| `reason` | none | Why, shown in the app (max 200 characters) |
| `until` | none | When the pause ends by itself: ISO 8601 time, or epoch seconds or milliseconds |
| `now` | `true` | `true` stops running calls at their next streamed piece (well under a second once a model is answering, longer while it is still loading). `false` lets running calls finish |
| `unload` | `true` | Ask Ollama to unload the models the app used (`keep_alive: 0`). Models anything else loaded are left alone |

UTF-8 with or without a BOM. If the file doesn't parse as JSON, it still counts as a pause with the
defaults. Overwrite it to change the pause. The app checks every 2 seconds, and a running call
checks every second by itself.

## State file `gpu-state.json` (the app writes it)

Rewritten whenever the app's model use or pause state changes, and at least once a minute while the
API runs. It is written to a temp file and renamed, so a reader never sees half a file.

```json
{"v": 1, "helper": "0.1.0", "app": "worldmodel", "pid": 12345, "busy": false, "busySince": null,
 "provider": null, "model": null, "models": [], "calls": 0, "paused": true, "pausedBy": "Forge",
 "pausedSince": "2026-12-28T00:20:00.000Z", "pausedUntil": null, "pauseFileExpired": false,
 "pauseIgnored": false, "memorySlim": true, "ts": "2026-12-28T00:20:01.000Z"}
```

The fields Newsdesk writes mean the same here. Four are extra: `models` and `calls` (the app can
run more than one call at once, for example two models side by side; `model` is the newest),
`pauseIgnored` (the setting above is off, so the pause file is there but not obeyed) and
`memorySlim` (the app is using less memory for the pause, see above).

- **GPU free:** `paused` is true and `busy` is false, or about 3 seconds after the pause file is
  written.
- **Not running:** `ts` is more than about 2 minutes old (the API window is closed).
- **Expired pause:** `pauseFileExpired` true means the file is still there but its `until` has
  passed. Tidy it away.

`GET http://127.0.0.1:8000/api/v1/gpu` shows both files as the app reads them.

## PowerShell

```powershell
$dir = Join-Path $env:LOCALAPPDATA 'Worldmodel'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$until = (Get-Date).ToUniversalTime().AddHours(2).ToString('o')
@{ by = 'Forge'; reason = 'Render job'; until = $until } | ConvertTo-Json |
  Set-Content -Path (Join-Path $dir 'gpu-pause.json') -Encoding UTF8
# ... GPU work ...
Remove-Item (Join-Path $dir 'gpu-pause.json') -ErrorAction SilentlyContinue
```
