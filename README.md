# RemoteRender

Send the scene you have open in 3ds Max to a render PC and have it rendered there through Pulze Scene Manager, without logging in to that PC.

Several artists share a few render PCs. Each opens the panel, sees which PCs are free and who holds the busy ones, picks one and presses Render.

## How it fits together

| Part | Runs on | What it does |
|---|---|---|
| `src/remote_render.py` | the artist's 3ds Max | panel: list of render PCs with live status, Render and Stop buttons |
| `src/agent.py` | each render PC | small HTTP service: takes a render request, reports status, one job at a time |
| `src/Render-Scene.ps1` + `src/bootstrap.ms` | each render PC | opens its own minimized 3ds Max, presses Batch Render in Scene Manager, waits, closes 3ds Max |

The scene and its assets are expected at the same path on every machine (a shared Dropbox folder with the same drive letter). The panel sends the path plus a fingerprint of the saved file; the render PC waits until its copy matches before it opens the scene, so a render never starts on the previous version.

Which setups are rendered is decided in the scene: Scene Manager renders the setups whose render switch (the teapot) is on. Nothing here changes that choice.

## The panel

Install: drag `RemoteRender_<version>.mzp` onto a 3ds Max viewport, then Customize > Customize User Interface > Toolbars, category "AD Tools", and drag "Remote Render" onto a toolbar. The package is built with `pwsh tools\build_mzp.ps1` into `dist\`.

Or run it without installing, from the MAXScript Listener:

```
python.ExecuteFile @"C:\path\to\RemoteRender\src\remote_render.py"
```

- **Render PCs** — the pencil button opens the list, one `name = address` per line. The address is the PC's IP or name on the network both machines share (for PCs in different places: a mesh VPN such as Tailscale). Port 47800 unless given as `address:port`.
- **Shared list** — in the same dialog, name a text file in a folder everybody syncs (Dropbox). From then on the panel takes the render PCs from that file, an edit made in any panel is written to it, and a change made by somebody else shows up at the next refresh. Each artist names the file once. When the file cannot be reached the panel shows its last copy and says so.
- Each row shows a light and a line: free, waiting for the scene, opening the scene, rendering 3 / 10 with the scene and who started it, or offline. Rows refresh every 3 seconds.
- A row turns red with "Needs you on the server" when Scene Manager there shows something else than the setups, usually its request to log in; the render waits up to 30 minutes and goes on once somebody logs in on that PC. The artist who started that render also gets a Windows notification from the panel, repeated every 5 minutes while the PC still waits.
- Hovering a row shows the last lines of the render's log on that PC.
- **Render on …** saves the scene if it has unsaved changes (after asking) and sends it to the PC picked.
- **Stop the render on …** appears for a busy PC and asks before stopping, naming the scene and its owner.
- Dark and light theme, interface in English, Ukrainian and Russian.

## The render PC

Download this repository to the render PC and run `installer\Install-Agent.cmd` (it asks for administrator rights). To give the PC a name of your own: `installer\Install-Agent.cmd Render-01`.

The installer:

1. copies the agent to `C:\ProgramData\RemoteRender\app`;
2. registers a scheduled task that starts it when the user logs in to Windows;
3. opens port 47800 in Windows Firewall, only for the Tailscale address range (100.64.0.0/10) and the local subnet;
4. starts the agent, checks that it answers and prints the line to add to the panel.

With a second argument the installer also puts the PC into the shared list, so it appears in everybody's panel: `installer\Install-Agent.cmd Render-01 "D:\Shared\remote_render_nodes.txt"`. The address written is the PC's Tailscale address; without Tailscale pass it yourself with `Install-Agent.ps1 -Address`.

Run it again to update. `powershell -ExecutionPolicy Bypass -File installer\Install-Agent.ps1 -Uninstall` (elevated) removes everything. Other options of `Install-Agent.ps1`: `-Port`, `-MaxVersion`, `-AllowFrom`, `-Address`, `-SharedList`.

The agent runs on the Python that ships with 3ds Max; nothing else to install. It has to run in the session of a logged-in user, because 3ds Max needs a desktop even when minimized, so set Windows to log that user in by itself after a restart. Its log is `%LOCALAPPDATA%\RemoteRender\agent.log`.

There is no password on the agent by default: whoever can reach the port can start and stop renders. The firewall rule is what limits that to your own network.

To run the agent by hand instead:

```
"C:\Program Files\Autodesk\3ds Max 2024\Python\python.exe" src\agent.py --name Render-01
```

Options: `--port` (47800), `--bind` (0.0.0.0), `--max-version` (2024), `--log <file>`, `--token` (a shared secret the panel must send; optional).

`Render-Scene.ps1` also works by itself, for a render on the machine you are at:

```
powershell -ExecutionPolicy Bypass -File src\Render-Scene.ps1 -ScenePath "D:\Projects\scene.max"
```

The script waits 60 seconds between the scene being open and pressing Batch Render (`-SettleSeconds`): on one render PC a render started the second the scene opened aborted in Corona, and the same render started a minute later went through.

Every run writes `run.log` and `result.json` to `%LOCALAPPDATA%\RemoteRender\runs\<time>\`.

| Exit code | Meaning |
|---|---|
| 0 | rendered |
| 2 | bad arguments (scene or 3ds Max not found) |
| 3 | 3ds Max or the scene did not open |
| 4 | Scene Manager window not ready (not installed, not signed in) |
| 5 | no setup is switched on for render |
| 6 | render did not start |
| 7 | 3ds Max closed during the render |
| 8 | timed out |
| 9 | rendered, but the frames were not saved to files |

Before every render the script notes where 3ds Max is about to save the frame, and after the batch it checks that those files are there and new. A batch that ends without its frames is an error, not a success.

## Requirements

- 3ds Max 2024 on the render PCs (other versions: `--max-version`), 3ds Max 2021+ for the panel
- Pulze Scene Manager 2.6.3, signed in, on the render PCs
- the render PCs reachable from the workstations over a network

## How the render is started

Scene Manager 2.6.3 has no documented scripting interface for starting a batch render. Its window is a WebView2 page, so `Render-Scene.ps1` starts 3ds Max with WebView2 remote debugging on a local port and talks to the page over the DevTools protocol: it reads the setup rows, clicks the Batch Render button and watches the progress dialog. No mouse or keyboard input is simulated, so it works with 3ds Max minimized.

This depends on the layout of the Scene Manager 2.6.3 window. Scene Manager 3 has a real local API; the plan is to switch to it once version 3 is released as stable.

## Tests

```
pwsh tests\run_tests.ps1 -Years 2024,2026
```

Runs the panel inside 3dsmaxbatch against two real agents whose render step is replaced by a stand-in, and writes pictures of the panel to `tests\out`.

## Status

Tested on one machine: the panel in 3ds Max 2024 and 2026 (headless), the agent and the render with 3ds Max 2024, Corona and Scene Manager 2.6.3.

The agent installer was tried on that machine without its two elevated steps (the scheduled task and the firewall rule), which are so far untested.

The installer of the panel (`installer\panel\install.ms`) is the one of the other AD Tools panels with the names changed; it was built into the .mzp but not run yet.

Not done yet: a first run across two real machines, a queue per render PC.
