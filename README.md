# OptiTrack Motive Blender Plugin

Official-compatible OptiTrack Motive add-on for **Blender 3.6 – 5.3**, enabling low-latency NatNet motion capture streaming, live action recording, and real-time / offline motion retargeting onto custom humanoid rigs.

## Key Features

- **Real-Time NatNet Streaming**:
  - Streams skeletons (including multi-skeleton setups), rigid bodies, cameras, and empty objects directly from OptiTrack Motive.
  - Robust scene synchronization (`app_handlers.py`, `repository/skeleton.py`) that handles deleted objects, frame queue batching, and Motive model changes without dropping active streams or wiping custom object properties.
  - Live keyframe recording supporting both legacy Blender Actions (3.6–4.3) and Blender 4.4+/5.x **Slotted Actions / Channelbags** (`repository/action.py`).
- **Real-Time Parent-Relative FK Retargeting (`Object Properties > Motive: Assign Assets`)**:
  - Streams Motive skeletons directly onto third-party humanoid rigs (Mixamo, Unreal Engine Mannequin, Rigify, VRM, custom rigs) without compound rotation artifacts.
  - One-click **Auto Detect** bone mapping with support for custom naming schemes (save/import/export JSON) and optional **Set as T-Pose** calibration.
- **Offline FBX / BVH Motion Retargeting (`3D Viewport > N-Panel > Motive > Retargeting`)**:
  - **Offset-Independent (`Keep Target Position` & `Align Target Facing`)**: Retarget onto characters standing beside, behind, or rotated relative to the source armature without orbital swing or origin snapping.
  - **Blender Library Override Support**: Retarget directly onto linked character collections overridden in the active scene while filtering out read-only linked datablocks.
  - **Bulletproof Motive Bone Detection**: Handles arbitrary user skeleton prefixes and special characters (including quotes `"` and backslashes) in FBX/BVH bone names.
  - **Clean 1-Click Bake (`Retarget Animation`)**: Automatically scales root motion (`Auto Scale`) and cleans up all temporary helper objects and constraints after baking.

## Compatibility

- **Blender**: `3.6 LTS`, `4.x` (tested on `4.5.6 LTS`), and `5.x` (tested on `5.3.0`).
- **OptiTrack Motive**: NatNet UDP Multicast streaming.

## How to Install

### Option A: From Release ZIP (Recommended)
1. Download the plugin ZIP archive (e.g., `optitrack_blender_v1.2.3.zip`).
2. Open Blender and go to **Edit > Preferences > Add-ons > Install from Disk...** (or drag and drop the ZIP into Blender 4.2+).
3. Search for **Motive Blender Plugin** and enable the checkbox.
4. Press **N** in the 3D Viewport to open the **Motive** sidebar panel.

### Option B: From Git Source (Development)
1. Clone or link this repository into your Blender user add-ons directory:
   - **Windows**: `%APPDATA%\Blender Foundation\Blender\<version>\scripts\addons\optitrack-blender`
   - **Linux**: `~/.config/blender/<version>/scripts/addons/optitrack-blender`
   - **macOS**: `~/Library/Application Support/Blender/<version>/scripts/addons/optitrack-blender`
2. Open Blender -> **Edit > Preferences > Add-ons**, search for **Motive Blender Plugin**, and enable it.

## Video Demos

- **Real-Time Streaming Demo** (Bahasa Indonesia): https://www.youtube.com/watch?v=_1a6NvEJTcY
- **Motion Retargeting Workflow Demo (v1.2.3)** (English): https://www.youtube.com/watch?v=3nFdy6vD8eg

## Architecture & Technical Documentation

For mathematical formulations (coordinate conversions, Parent-Relative FK, zero-lever-arm anchor alignment), module architecture, and test verification details, see:
- **[Technical Specification & Retargeting Architecture](RETARGETING_SYSTEM.md)**
