# Texture sharing addon for Blender 5.x upwards

[![Latest release](https://img.shields.io/github/v/release/maybites/TextureSharing?label=release&sort=semver)](https://github.com/maybites/TextureSharing/releases/latest)

Blender addon that allows to share textures via [Spout](http://spout.zeal.co/), [Syphon](https://syphon.github.io/), [NDI](https://ndi.video) or [OMT](https://www.openmediatransport.org) from and to blender.

This works for current Windows (Spout, NDI & OMT), Linux (NDI & OMT) and OSX (Syphon, NDI & OMT).

## State of Development

### OSX

- ✅ OSX Syphon Metal Server
- ✅ OSX Syphon OpenGL Server
- ✅ OSX Syphon Server Discovery
- ⚠️ OSX Syphon Metal Client (blender 4.x upwards) 
- ❌ OSX Syphon OpenGL Client (Intel Macs)

### Windows

- ✅ Windows Spout Sender
- ✅ Windows Spout Sender Discovery 
- ⚠️ Windows Spout Receiver 

### Linux, Windows, OSX

- ✅ NDI Sender
- ✅ NDI Sender Discovery
- ⚠️ NDI Receiver

- ✅ OMT Sender
- ✅ OMT Sender Discovery
- ⚠️ OMT Receiver

---

✅ = Works | ⚠️ = Performance issues. See below. | ❌ = not implemented.

## Installation

Please make sure you have the most current Blender installed.

1. Download the latest release zip from the [**Releases** page](https://github.com/maybites/TextureSharing/releases/latest) (`TextureSharing-vX.Y.Z.zip`).
   (Alternatively, the bleeding-edge [master as a zip](https://github.com/maybites/TextureSharing/archive/refs/heads/master.zip) — note this is unpackaged source, not a release build.)

2. In Blender > Menu > Preferences > Add-ons > install the downloaded zip via *Install from Disk*, then search for and enable the 'TextureSharing' add-on.

3. Press the buttons to install the NDI (cyndilib) and OMT (cyomtlib) libraries. On Linux, OMT needs Avahi for discovery, see [OMT on Linux](#omt-on-linux).

4. If available, press the button to install the SpoutGL or syphon-python library via pip.

5. Once the library is installed, disable and reenable the addon.

6. If the addon doesn't show a successfully loaded python-library, then try restarting blender.

7. Save and close preferences.

## Usage

See the current limitation above under **State of Development**

### Sharing Textures

For sharing you need a **Camera** object.

The plugin adds a panel to the **Camera** properties called **Share Texture** (along with a **Performance** sub-panel). The following properties are available:

![Panel](./documentation/panel.png)

* **Streaming Type:** choose between Spout / Syphon, NDI, or OMT.
* **Sender name:** defaults to the camera datablock name.
* **Transparency:** render transparent background. (⚠️ depends on scene `Film > Transparent` and shading mode)
* **Apply color management (recommended):** applies Blender's active View Transform (`AgX`, `Filmic`, `Standard`, etc.), Look, Exposure, Gamma, and Display Device so the stream matches the 3D Viewport.
* **Linear to sRGB (when CM off):** optional GPU linear-to-sRGB pass (`RGBA16F` → `RGBA8`), only active when *Apply color management* is turned off (disabled automatically when color management is on to avoid double gamma).
* **Flip texture:** vertical flip of the output texture (handled on the GPU by Spout's `bInvert`).
* **Show Preview:** draw a small preview of the outgoing texture inside the 3D Viewport.
* **Steady stream (NDI and OMT only):** keep resending the last frame at the scene frame rate while the viewport is idle. Otherwise a frame is only sent when the viewport redraws.
* **Capture width / height:** capture/streaming resolution in pixels.
* **Shading:** choose a workspace with the desired 3D Viewport shading preferences (automatically falls back to the active screen if unavailable). Scene and View Layer are resolved automatically from the camera's active/owning scene.

#### Performance Sub-Panel (editable while streaming)

* **Target FPS (Spout):** target frame rate maintained by an absolute-clock redraw timer while the viewport is idle (`0` = use scene FPS).
* **Viewport Stats:** toggles a bottom-left HUD overlay showing live FPS vs target, per-stage timings (`render` / `read` / `send`), frame budget, worst frame, resolution, and total frames sent.
* **Console Log:** opt-in periodic timing log printed to the system console every 2 seconds.
* **Live Mode:** one-click toggle that applies a lightweight EEVEE & playback preset (`FRAME_DROP`, simplified subdivisions/particles/volumes, reduced TAA/shadow samples) and stores the original scene settings so they can be restored when turned off.

You should be able to create as many **Cameras** and share textures as you wish.

## Improvements & Fixes (Custom Fork)

Recent improvements and bug fixes added on top of upstream `maybites/TextureSharing`:

* **Fixed EEVEE Light Clipping & Camera Scale Bug:** Stripped scale and shear from the camera world matrix (`decompose()` → `Matrix.LocRotScale(loc, rot, None).inverted()`) and passed render pixel aspect to `calc_matrix_camera`. Previously, cameras parented to scaled rigs/empties scaled view-space depth and broke EEVEE light culling, shadows, DOF focus distance, and Subsurface Scattering radius.
* **Fixed Color Space / Double-Gamma Washout:** Removed double sRGB encoding when `Apply color management` is enabled. Color-managed captures now render directly to `RGBA8` (matching Blender's viewport with zero extra GPU pass), while `SrgbEncoder` (`RGBA16F` → `RGBA8`) is only used when capturing linear (`Apply color management` OFF + `Linear to sRGB` ON).
* **Safe Cross-Scene & Workspace Switching:** Automatically resolves the camera's active/owning Scene, View Layer, and 3D Viewport fallback instead of crashing with `KeyError('Scene')` on renamed scenes or workspaces without a 3D View. Toggling `enable` also works safely from Python/OSC scripts.
* **Spout Performance & Low-Latency Pipeline:**
  * Renders only once per redraw cycle (in the target 3D view) instead of once per open viewport.
  * Added an absolute-clock redraw timer so Spout keeps streaming steadily at target/scene FPS while idle.
  * Offloaded vertical flip to Spout's `bInvert`, eliminating redundant NumPy flip/flatten/copy overhead.
* **Performance Sub-Panel, Viewport Stats Overlay & Live Mode:** Added live FPS/timing HUD overlay, editable `Target FPS`, opt-in console logging, and restorable `Live Mode` EEVEE preset.
* **Stability & GPU Resource Cleanup:**
  * Resolved Camera/Object/Scene/ViewLayer by name each frame (`CaptureRefs`) to eliminate `ReferenceError` spam after undo, file reload, or object deletion.
  * Explicitly `.free()` `GPUOffScreen` and `SrgbEncoder` GPU targets on sender stop/addon unregister, and fixed `dbID = "off"` reset typo.

### Receiving Shared Textures

The plugin adds a panel to the UV-Editor Tools 'Share texture'.

![Panel](./documentation/receivePanel.png)

* create a new image and name it accordingly (in the above case 'Spout')
* press update to get all available shared textures.
* select a sender/server
* press 'create'
* select the image inside the pane.
* enable the receiver

The receiver will automatically adjust the image size to the size of the received texture. 

## Issues

### Receiver

With the current implementation the update speed is very low (a few frames a second). 
Thats because the received texture needs to be copied into an image buffer on the CPU.

-> https://docs.blender.org/api/current/bpy.types.Image.html#bpy.types.Image.pixels

If anybody knows a more efficient way to do this, please let me know.

### OMT on Linux

OMT finds senders through Avahi. Install `libavahi-client3` (Debian/Ubuntu) or `avahi-libs` (Fedora/RHEL) and make sure `avahi-daemon` is running.

Without Avahi, Blender can still send over OMT, but no sources are discovered: the receiver list in Blender stays empty, and other applications have to connect to Blender's sender by its `omt://host:port` address.

### deinstallation

When desinstalling a package, blender needs to be restarted to reflect the missing package in the userinterface.

## Releasing a new version

Releases are built automatically by GitHub Actions when a version tag is pushed. To cut a release:

1. Bump `bl_info["version"]` in `__init__.py`, e.g. `"version": (9, 1, 0)`.
2. Commit the change:

   ```bash
   git commit -am "Release v9.1.0"
   ```

3. Tag with a matching `vMAJOR.MINOR.PATCH` tag and push:

   ```bash
   git tag v9.1.0
   git push origin master --tags
   ```

The workflow verifies the tag matches `bl_info["version"]` (and fails otherwise), packages the addon as `TextureSharing-vX.Y.Z.zip`, and publishes it on the [Releases page](https://github.com/maybites/TextureSharing/releases) with auto-generated release notes.

## Credits

Blender Plugin by Martin Froehlich.

### Special Thanks:

* Lyn Jarvis for developing [Spout](http://spout.zeal.co/)
* Tom Butterworth and Anton Marini for developing [Syphon](https://syphon.github.io/)
* Jason for the python wrappper [SpoutGL for Python](https://github.com/jlai/Python-SpoutGL) 
* Florian Bruggisser for the python wrappper [syphon-python](https://github.com/cansik/syphon-python)
* The [Open Media Transport](https://www.openmediatransport.org) project and the [cyomtlib](https://pypi.org/project/cyomtlib/) python wrapper for OMT
* Without the valuable [hint](https://docs.blender.org/api/master/gpu.html#rendering-the-3d-view-into-a-texture) from Jonas Dichelle I would still dab in darkness...
* [CAD_Sketcher](https://github.com/hlorus/CAD_Sketcher) showed me how to dynamically install the needed libraries. Hurray to Opensource!

### Very Special Thanks

* Python support by Florian Bruggisser - without him, the flawless working of spyhon in blender would still be a dream.
* Spout Directory/Receiver implemented by Jonathan Chemla 
