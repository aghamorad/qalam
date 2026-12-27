# Third-Party Licenses & Dependency Provenance — Qalam

All Python build and runtime dependencies for `Qalam.app` are hash-pinned in `requirements-build.lock` (`--require-hashes --no-deps`, resolved from official PyPI metadata on 2026-12-27).

## Qalam Source Code
- **License:** MIT License (see `LICENSE`).

## Bundled Fonts
- **Vazirmatn (`Vazirmatn-Regular.ttf`, `Vazirmatn-Bold.ttf`):** SIL Open Font License 1.1 (`persian_ebook/data/fonts/OFL.txt`).

## OCR Engine & Runtime Libraries
- **`ketab-ocr==1.8.1` & ONNX Models (`iw4p/ketab-ocr`, commit `0ba393d07de65852f465f76abdf794e17837456a`, 8 pinned model files verified by SHA-256/ETag):** Apache License 2.0. Models are downloaded on demand into `~/Library/Application Support/Qalam/models/ketab-ocr/` and are not embedded in the app binary.
- **`PySide6==6.12.1`, `PySide6_Essentials==6.12.1`, `PySide6_Addons==6.12.1`, `PySide6_Pdf==6.12.1.140`, `PySide6_WebEngine==6.12.1.140`, `shiboken6==6.12.1` (Qt for Python):** GNU Lesser General Public License v3.0 (`LGPL-3.0-only`). Qt/PySide6 libraries are shipped dynamically inside `Qalam.app/Contents/Frameworks` so users can relink/replace LGPLv3 shared libraries; Qt source code is available from `https://download.qt.io/official_releases/qt/` and PySide6 sdist from PyPI.
- **`onnxruntime==1.32.0`, `fonttools==4.69.1`, `python-docx==1.2.0`, `pyobjc-*==13.1`, `pyclipper==1.4.0`, `PyYAML==6.0.5`, `altgraph==0.17.5`, `macholib==1.16.4`, `setuptools==84.2.1`, `truststore==0.10.5`, `tqdm==4.70.2`, `anyio==4.16.0`, `h11==0.16.0`, `iniconfig==2.3.1`, `pluggy==1.7.0`, `pytest==9.2.0`:** MIT License.
- **`huggingface_hub==2.8.0`, `hf-xet==1.8.2`, `flatbuffers==26.12.11`, `pypdfium2==5.16.1`, `opencv-python-headless==5.1.0.95`, `packaging==26.4`:** Apache License 2.0 (or Apache-2.0 / BSD dual).
- **`pikepdf==10.19.0`:** Mozilla Public License 2.0 (`MPL-2.0`).
- **`pillow==13.0.0`:** MIT-CMU License.
- **`numpy==2.5.5`, `lxml==6.2.1`, `protobuf==7.37.1`, `click==8.5.1`, `idna==3.22`, `httpx2==2.18.2`, `httpcore2==2.18.2`, `fsspec==2026.9.0`, `Pygments==2.21.1`:** BSD License.
- **`filelock==4.7.0`:** The Unlicense.
- **`typing_extensions==4.16.0`:** PSF License Version 2.
- **`pyinstaller==6.22.3`:** GPL-2.0-or-later with the PyInstaller Bootloader Exception; **`pyinstaller-hooks-contrib==2026.11`:** Apache-2.0 / GPL-2.0-or-later.
