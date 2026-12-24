"""Build the Lucide icon font of DocMind with only the icons the app uses (make icons).

The app writes an icon as a class ``li-<name>`` (for example ``<i class="li-folder">``), or as a
bare name in quotes that a macro or a script turns into the class (``ui.icon('folder')``, the
tables in the Python modules). This script finds the names in the templates, the scripts and the
Python modules, and writes a subset of the font plus its CSS to static/vendor/lucide/.

A ``li-<name>`` that is not in Lucide stops the build. A bare quoted word is an icon only when
Lucide has an icon with that name, so a typo in a bare name is not found: look at the page.

Usage: python scripts/build_icons.py <path to the lucide-static package>
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from fontTools import subset

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "docmind"
OUT = SRC / "static" / "vendor" / "lucide"
NAME = re.compile(r"(?<![\w-])li-([a-z0-9]+(?:-[a-z0-9]+)*)")
QUOTED = re.compile(r"""(['"])([a-z0-9]+(?:-[a-z0-9]+)*)\1""")
SCANNED = ("*.html", "*.js", "*.py")
SKIP = {OUT}

CSS_HEAD = """/* Lucide {version} (https://lucide.dev), ISC License: see LICENSE.
   A subset with the {count} icons DocMind uses, built by scripts/build_icons.py (make icons).
   Do not edit. */
@font-face {{
  font-family: "lucide";
  src: url("lucide.woff2?v={version}") format("woff2");
  font-display: block;
}}
/* In the layer "base" of Tailwind: the rules of app.css (layer "components") must win, for example
   .when-busy {{ display: none }}. A rule outside a layer wins over every rule in a layer. */
@layer base {{
  [class^="li-"], [class*=" li-"] {{
    display: inline-block;
    font-family: "lucide" !important;
    font-style: normal;
    font-weight: normal;
    line-height: 1;
    vertical-align: -0.125em;
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
  }}
}}
"""


def source_files() -> list[Path]:
    files: list[Path] = []
    for pattern in SCANNED:
        for path in SRC.rglob(pattern):
            if any(parent in SKIP for parent in path.parents) or "vendor" in path.parts:
                continue
            files.append(path)
    return files


def used_names(codepoints: dict[str, int]) -> dict[str, list[str]]:
    """Icon name -> files that use it. The ``li-`` names are all kept (unknown ones too, so that
    main() can report them); a bare quoted name is kept only when Lucide has it."""
    found: dict[str, list[str]] = {}
    for path in source_files():
        text = path.read_text(encoding="utf-8")
        where = str(path.relative_to(ROOT))
        names = set(NAME.findall(text))
        names |= {n for _, n in QUOTED.findall(text) if n in codepoints}
        for name in names:
            found.setdefault(name, []).append(where)
    return found


def main(package: Path) -> int:
    codepoints: dict[str, int] = json.loads((package / "font" / "codepoints.json").read_text())
    version = json.loads((package / "package.json").read_text())["version"]
    names = used_names(codepoints)
    unknown = {n: files for n, files in names.items() if n not in codepoints}
    if unknown:
        for name, files in sorted(unknown.items()):
            print(f"unknown icon li-{name} in {', '.join(sorted(set(files)))}", file=sys.stderr)
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = []
    options.name_IDs = []
    options.notdef_outline = True
    font = subset.load_font(str(package / "font" / "lucide.ttf"), options)
    # The font has ligatures for the icon names (GSUB), which the app does not use. fontTools
    # cannot read that table of this font, so remove it before the subset reads it.
    for table in ("GSUB", "GPOS"):
        if table in font:
            del font[table]
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=[codepoints[n] for n in names])
    subsetter.subset(font)
    subset.save_font(font, str(OUT / "lucide.woff2"), options)

    rules = [f'.li-{n}::before {{ content: "\\{codepoints[n]:x}"; }}' for n in sorted(names)]
    css = CSS_HEAD.format(version=version, count=len(names)) + "\n".join(rules) + "\n"
    (OUT / "lucide.css").write_text(css, encoding="utf-8")
    (OUT / "LICENSE").write_text((package / "LICENSE").read_text(encoding="utf-8"))
    size = (OUT / "lucide.woff2").stat().st_size
    print(f"{len(names)} icons, lucide.woff2 {size / 1024:.1f} KiB")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(main(Path(sys.argv[1])))
