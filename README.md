# RemoteRender

Start a Pulze Scene Manager batch render in 3ds Max on a machine nobody is sitting at.

The goal is to launch renders on remote render PCs from the workstation, without logging in to them by hand. This first piece is the part that runs on the render PC: one command that takes a scene and renders it.

## What it does

```
powershell -ExecutionPolicy Bypass -File src\Render-Scene.ps1 -ScenePath "D:\Projects\scene.max"
```

1. Starts its own minimized 3ds Max (an already open one is left alone).
2. Opens the scene. Missing-texture and similar dialogs are suppressed.
3. Opens the Scene Manager window and reads the setup list.
4. Presses **Batch Render** in Scene Manager.
5. Follows the progress window until the batch is over.
6. Closes 3ds Max without saving the scene.

Which setups are rendered is decided in the scene itself: Scene Manager renders the setups whose render switch (the teapot) is on. The script does not change that choice.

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

## Requirements

- Windows with Windows PowerShell 5.1 (built in), nothing else to install
- 3ds Max 2024 (other versions: `-MaxVersion 2026` or `-MaxExe <path>`)
- Pulze Scene Manager 2.6.3, signed in
- a user logged in to Windows: 3ds Max needs a desktop, even minimized

## How it works

Scene Manager 2.6.3 has no documented scripting interface for starting a batch render. Its window is a WebView2 page, so the script starts 3ds Max with WebView2 remote debugging on a local port and talks to the page over the DevTools protocol: it reads the setup rows, clicks the Batch Render button and watches the progress dialog. No mouse or keyboard input is simulated, so it works with 3ds Max minimized.

This depends on the layout of the Scene Manager 2.6.3 window. Scene Manager 3 has a real local API; the plan is to switch to it once version 3 is released as stable.

## Status

Tested on one machine with 3ds Max 2024, Corona and Scene Manager 2.6.3.

Not done yet: receiving the command over the network, a queue for several render PCs, a window on the workstation to start and watch renders.
