<p align="center">
  <img src="resources/ZooScanValidator.png" alt="ZooScan Validator icon" width="180">
</p>

<h1 align="center">ZooScan Validator</h1>

<p align="center">
  A fast desktop application for reviewing, validating, and correcting ZooScan image classifications.
</p>

<p align="center">
  <strong>Built with Python, PySide6, SQLite, Pillow, and extensive help from ChatGPT.</strong>
</p>

---

## Overview

ZooScan Validator is a desktop tool for validating image-classification folders produced by a ZooScan workflow. It is designed for large datasets and supports fast batch review, detailed single-image inspection, persistent progress, and correction of previously reviewed images.

The application never modifies the original prediction images. Review decisions and thumbnail caches are stored in a separate sibling folder.

## Main features

- Batch-first workflow with paginated thumbnail grids.
- Finder-style selection:
  - click to select one image;
  - `Shift`-click to select a continuous range across rows;
  - `⌘`-click on macOS or `Ctrl`-click elsewhere to add or remove individual images;
  - drag on empty grid space for rectangle selection;
  - `⌘A` / `Ctrl+A` to select all visible thumbnails.
- Double-click a thumbnail to open single-image review.
- Zoom, pan, brightness, contrast, and gamma controls in single-image mode.
- Validate, reject, skip, reclassify, or remove validation.
- Reviewed images remain visually distinct while still being selectable and editable.
- `⌘Z` on macOS or `Ctrl+Z` elsewhere to undo decisions.
- SQLite-backed autosave and resume.
- Disk-cached thumbnails and paginated database queries for very large folders.
- A native macOS `.app` builder using the included icon.

## Expected folder structure

Select one prediction run containing class folders:

```text
prediction_run/
├── Amphipoda/
├── Amphipoda_99/
├── Copepoda/
├── Copepoda_99/
└── ...
```

ZooScan Validator creates a sibling validation project:

```text
prediction_run_validation/
├── validation.sqlite
└── thumbnail_cache/
```

Original images are never edited, moved, or deleted.

# Installation

## macOS: build the native application

This is the recommended installation method for macOS.

### Requirements

- macOS on Apple Silicon or Intel
- Internet access during the first build
- [`uv`](https://docs.astral.sh/uv/) installed

Install `uv` through Homebrew if needed:

```bash
brew install uv
```

### Build the app

1. Download or clone this repository.
2. Open the project folder in Finder.
3. Control-click **Build ZooScan Validator.command** and choose **Open**.
4. If macOS displays a security warning, choose **Open** or use:
   **System Settings → Privacy & Security → Open Anyway**.
5. Wait while Python, Qt, and the app are bundled. The first build can take several minutes.
6. The finished application is created at:

```text
dist/ZooScan Validator.app
```

7. Drag **ZooScan Validator.app** into your Applications folder if desired.
8. Future launches work by double-clicking the app; Terminal is no longer required.

The builder writes its output to:

```text
~/Desktop/ZooScan-Validator-build.log
```

If the finished application closes unexpectedly, inspect:

```text
~/Library/Logs/ZooScan Validator/startup.log
```

> The `.app` should be built on the Mac where it will be used. PyInstaller cannot build a macOS application from Windows or Linux.

## Run directly from source with `uv`

```bash
git clone https://github.com/YOUR-USERNAME/zooscan-validator.git
cd zooscan-validator
uv run zooscan-validator
```

`uv` automatically creates the local environment and installs the dependencies.

## Install with Conda

```bash
conda env create -f environment.yml
conda activate zooscan-validator
zooscan-validator
```

## Install with pip

Python 3.11–3.13 is supported.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
zooscan-validator
```

To include testing and app-building dependencies:

```bash
pip install -e ".[dev]"
```

# Using the application

1. Launch ZooScan Validator.
2. Choose the prediction-run folder containing the classification subfolders.
3. Select a class in the sidebar.
4. Select one or more thumbnails.
5. Validate, reject, skip, reclassify, or remove validation.
6. Double-click an image for closer inspection.
7. Press `Esc` to return to the batch view.

Every decision is committed immediately to `validation.sqlite`, so work resumes automatically after reopening the same prediction run.

## Selection controls

| Action | Result |
|---|---|
| Click | Select one thumbnail and clear the previous selection |
| `⌘`/`Ctrl` + click | Add or remove an individual thumbnail |
| `Shift` + click | Select the full range from the anchor to the clicked thumbnail |
| Drag on empty grid space | Rectangle-select touched thumbnails |
| `⌘A` / `Ctrl+A` | Select all visible thumbnails |
| `Esc` | Clear selection, or return from single-image mode |
| Double-click | Open single-image review |

## Review shortcuts

| Shortcut | Action |
|---|---|
| `Space` or `Enter` | Accept the predicted class in single-image mode |
| `R` | Reject |
| `S` | Skip |
| `⌘Z` / `Ctrl+Z` | Undo the most recent action |
| `Left` / `Right` | Previous or next image in single-image mode |

Class-specific keyboard shortcuts are displayed inside the application after a project is opened. In batch mode they apply to all selected images; in single-image mode they apply to the current image.

## Performance notes

- The safe default page size is 120 images.
- Switching classes automatically restores the page size to 120.
- Larger page sizes use more memory and take longer to construct.
- Existing projects resume from SQLite without rescanning the entire prediction run.
- Only visible rows and thumbnails are loaded for batch review.
- Single-image navigation uses indexed adjacent-record queries rather than loading an entire class into memory.

# Development

Run the test suite:

```bash
uv run pytest
```

Build the macOS application from Terminal:

```bash
./build_mac.sh
```

## Technology

- Python
- PySide6 / Qt
- SQLite
- Pillow
- PyInstaller
- uv

# AI-assisted development

This application was created by **Maximilian Wagner** with extensive programming, debugging, design, and documentation assistance from **ChatGPT by OpenAI**.

The project is shared openly so others can study it, reuse it, modify it, and build on it. AI-assisted development does not change the license terms: the source code in this repository is available under the MIT License.

# License

This project is licensed under the [MIT License](LICENSE). You may use, copy, modify, merge, publish, distribute, sublicense, and sell copies, subject to the license notice.

# Acknowledgements

- The ZooScan community and researchers working with plankton-image classification.
- Qt and the PySide6 project.
- OpenAI ChatGPT for extensive assistance throughout development.
