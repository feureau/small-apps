# 🛠 Small Apps

A collection of small, single-purpose desktop utilities built with Python.

![Python](https://img.shields.io/badge/Python-3.8+-blue?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
![License](https://img.shields.io/badge/License-GPLv3-blue)

---

## Apps

### ✂ Image Cropper
[`image_cropper.py`](image_cropper.py)

Crop multiple regions from an image simultaneously. Draw rectangles over the parts you want, press Enter, and get each region saved as a separate PNG file.

**Features:**
- Open via file picker, clipboard paste, or drag & drop
- Draw multiple crop rectangles on the image at once
- Each rectangle is saved as a separate PNG — original is never modified
- Crops from opened files save next to the source; pasted images save to `~/Pictures/`

**Requirements:**
```bash
pip install PyQt6 Pillow
```

**Run:**
```bash
python image_cropper.py
```

**Controls:**

| Action | How |
|---|---|
| Open a file | `📂 Open` or `Ctrl+O` |
| Paste from clipboard | `📋 Paste` or `Ctrl+V` |
| Drag & drop | Drop an image file onto the canvas |
| Draw a crop region | Click and drag on the image |
| Crop & save all regions | `✂ Crop` or `Enter` |
| Undo last rectangle | `↩ Undo` or `Ctrl+Z` |
| Clear all rectangles | `🗑 Clear` or `Esc` |

---

<!-- Add new apps above this line in the same format -->

## Building Executables

All apps can be packaged into a standalone executable using [PyInstaller](https://pyinstaller.org):

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name "AppName" script_name.py
```

Output will be in the `dist/` folder.

> **Note:** If an executable crashes on launch, try adding `--collect-all PyQt6` to the build command.

## License

This project is licensed under the [GNU General Public License v3.0](LICENSE).
