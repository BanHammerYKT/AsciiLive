#!/usr/bin/env python3
"""
AsciiLive – export a wallpaper as a web wallpaper for Wallpaper Engine / linux-wallpaperengine.
License: CC BY-NC-SA 4.0

    python tools/we_export.py teich                -> dist/we/teich/
    python tools/we_export.py teich musik -o build -> build/teich/, build/musik/
    python tools/we_export.py --all                -> all gallery wallpapers

What happens per wallpaper:
  1. The wallpaper folder is copied whole to <out>/<name>/ (entry page, main.js, …)
  2. wallpapers/_shared/ is copied to <out>/<name>/_shared/ – linux-wallpaperengine
     loads the page as wp<id>://root/index.html, where "../.." would point outside
  3. All ../_shared/ references in HTML/JS/CSS are rewritten to _shared/
  4. <script src="_shared/we-adapter.js"> is appended after ascii.js – the adapter
     translates the WE events (properties, audio, pause) into engine calls
  5. project.json: title/type=web/file + general.properties
     (slider/bool/color/select->combo/text->textinput) + supportsaudioprocessing
  6. wallpaper.json stays in place: the engine fetches the default values itself
     (works under wp:// too); under linux-wallpaperengine the adapter is a
     no-op, and exactly those default values run.

Start:   linux-wallpaperengine <out>/<name>/   (or import it into WE itself)
"""

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WALLPAPERS = ROOT / "wallpapers"
SHARED = WALLPAPERS / "_shared"
ASCII_TAG = '<script src="_shared/ascii.js"></script>'
ADAPTER_TAG = '<script src="_shared/we-adapter.js"></script>'


def precision_for(step):
    """WE 'precision' = decimal places + 1 (step 1 -> 1, 0.1 -> 2, 0.05 -> 3)."""
    text = str(step)
    decimals = len(text.split(".", 1)[1]) if "." in text else 0
    return max(1, min(4, decimals + 1))


def we_color(default):
    """'#rrggbb' -> 'r g b' with 0..1 – this is how WE stores it in project.json."""
    text = str(default or "").strip()
    match = re.fullmatch(r"#?([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})", text)
    if not match:
        return None
    parts = []
    for group in match.groups():
        value = int(group, 16) / 255
        parts.append(f"{value:.3f}".rstrip("0").rstrip("."))
    return " ".join(parts)


def build_properties(manifest):
    """wallpaper.json properties -> WE general.properties. Returns (props, notes)."""
    props, notes = {}, []
    for order, (key, prop) in enumerate((manifest.get("properties") or {}).items()):
        kind = prop.get("type")
        default = prop.get("default")
        base = {"order": order, "text": prop.get("label", "")}
        if kind == "slider":
            base.update({"type": "slider", "value": default,
                         "min": prop.get("min", 0), "max": prop.get("max", 0)})
            if prop.get("step") is not None:
                base["precision"] = precision_for(prop["step"])
        elif kind == "bool":
            base.update({"type": "bool", "value": bool(default)})
        elif kind == "select":
            options = []
            for option in prop.get("options") or []:
                if isinstance(option, dict):
                    value = option.get("value")
                    options.append({"value": value, "label": option.get("label", value)})
                else:
                    options.append({"value": option, "label": str(option)})
            values = [o["value"] for o in options]
            if default in values:
                base.update({"type": "combo", "value": default, "options": options})
            elif options:
                base.update({"type": "combo", "value": options[0]["value"], "options": options})
                notes.append(f"'{key}': default {default!r} is not an option – using the first option")
            else:
                notes.append(f"'{key}': no options – skipped")
                continue
        elif kind == "color":
            color = we_color(default)
            if color is None:
                notes.append(f"'{key}': color default {default!r} is not #rrggbb – using '0 0 0'")
                color = "0 0 0"
            base.update({"type": "color", "value": color})
        elif kind == "text":
            base.update({"type": "textinput", "value": default if isinstance(default, str) else ""})
        else:
            # e.g. kacheln 'layout' (JSON from the gallery editor) – WE cannot handle it
            notes.append(f"'{key}': type '{kind}' does not exist in WE – skipped (default stays)")
            continue
        props[key] = base
    return props, notes


def wants_audio(folder):
    """True if the wallpaper reads audio data (AW.audio/hasAudio) or the manifest says so."""
    manifest_path = folder / "wallpaper.json"
    if manifest_path.is_file():
        try:
            if json.loads(manifest_path.read_text(encoding="utf-8")).get("audio"):
                return True
        except (OSError, ValueError):
            pass
    for js in folder.rglob("*.js"):
        try:
            if re.search(r"AW\.audio|hasAudio", js.read_text(encoding="utf-8")):
                return True
        except (OSError, UnicodeDecodeError):
            pass
    return False


def inject_adapter(entry_path):
    """Append the adapter after ascii.js so that it starts after the engine."""
    content = entry_path.read_text(encoding="utf-8")
    if "we-adapter.js" in content:
        return
    if ASCII_TAG in content:
        content = content.replace(ASCII_TAG, ASCII_TAG + "\n  " + ADAPTER_TAG, 1)
    elif "</body>" in content:
        content = content.replace("</body>", "  " + ADAPTER_TAG + "\n</body>", 1)
    else:
        content += "\n" + ADAPTER_TAG
    entry_path.write_text(content, encoding="utf-8")


def convert(name, out_root):
    folder = WALLPAPERS / name
    if not folder.is_dir():
        raise SystemExit(f"[error] '{name}' is not a folder under wallpapers/")

    manifest = {}
    manifest_path = folder / "wallpaper.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError as error:
            print(f"[warn] {name}: invalid wallpaper.json ({error}) – without properties")
    else:
        print(f"[warn] {name}: no wallpaper.json – without properties")

    audio = wants_audio(folder)
    out = out_root / name
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(folder, out)
    shutil.copytree(SHARED, out / "_shared")

    # ../_shared/ -> _shared/: under wp://, ".." points beyond the project root
    for text_file in out.rglob("*"):
        if not text_file.is_file() or text_file.suffix not in (".html", ".js", ".css"):
            continue
        try:
            content = text_file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if "../_shared/" in content:
            text_file.write_text(content.replace("../_shared/", "_shared/"), encoding="utf-8")

    inject_adapter(out / (manifest.get("entry") or "index.html"))

    props, notes = build_properties(manifest)
    project = {
        "title": manifest.get("name") or name,
        "description": manifest.get("description") or "",
        "type": "web",
        "file": manifest.get("entry") or "index.html",
        "general": {"properties": props, "supportsaudioprocessing": audio},
    }
    (out / "project.json").write_text(
        json.dumps(project, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for note in notes:
        print(f"[warnung] {name}: {note}")
    return out


def validate(project, name):
    """Make sure project.json contains the fields that WE and lwe require."""
    problems = []
    for field in ("title", "type", "file"):
        if not project.get(field):
            problems.append(f"{field} is missing")
    for key, prop in project.get("general", {}).get("properties", {}).items():
        kind = prop.get("type")
        if kind in ("slider", "color", "combo", "textinput") and "value" not in prop:
            problems.append(f"{key}: {kind} needs 'value'")
        if kind == "combo" and not prop.get("options"):
            problems.append(f"{key}: combo needs 'options'")
        if kind == "slider" and ("min" not in prop or "max" not in prop):
            problems.append(f"{key}: slider needs min/max")
    if problems:
        raise SystemExit(f"[error] {name}: " + "; ".join(problems))


def main():
    parser = argparse.ArgumentParser(
        description="Export AsciiLive wallpapers for Wallpaper Engine")
    parser.add_argument("names", nargs="*", help="wallpaper folder (without 'wallpapers/')")
    parser.add_argument("--all", action="store_true", help="export all gallery wallpapers")
    parser.add_argument("-o", "--out", default="dist/we", help="target folder (default: dist/we)")
    args = parser.parse_args()

    if args.all:
        names = sorted(d.name for d in WALLPAPERS.iterdir()
                       if d.is_dir() and not d.name.startswith("_")
                       and (d / "wallpaper.json").is_file())
    elif args.names:
        names = args.names
    else:
        parser.error("give wallpaper names or use --all")

    out_root = Path(args.out)
    if not out_root.is_absolute():
        out_root = ROOT / out_root
    out_root.mkdir(parents=True, exist_ok=True)

    for name in names:
        out = convert(name, out_root)
        project = json.loads((out / "project.json").read_text(encoding="utf-8"))
        validate(project, name)
        try:
            shown = out.relative_to(ROOT)
        except ValueError:
            shown = out
        print(f"[ok] {name} -> {shown}   run: linux-wallpaperengine {out}")


if __name__ == "__main__":
    main()