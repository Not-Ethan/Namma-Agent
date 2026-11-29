"""Copy the web UI's diagram and maths renderers into the Android app's assets.

The phone renders ```mermaid diagrams and $…$ / $$…$$ maths the same way the
desktop does, with the same library versions, inside a small WebView
(ui/components/WebRender.kt). The files are committed under
app/src/main/assets/web/, so building the app needs no Node.js; rerun this after
the web UI bumps mermaid or KaTeX:

    cd namma_agent/webui && npm ci
    python mobile/android/tools/vendor_web.py
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NM = ROOT / "namma_agent" / "webui" / "node_modules"
OUT = ROOT / "mobile" / "android" / "app" / "src" / "main" / "assets" / "web"


def version(pkg: str) -> str:
    return json.loads((NM / pkg / "package.json").read_text(encoding="utf-8"))["version"]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "fonts").mkdir(parents=True)
    shutil.copy2(NM / "mermaid" / "dist" / "mermaid.min.js", OUT / "mermaid.min.js")
    shutil.copy2(NM / "mermaid" / "LICENSE", OUT / "LICENSE.mermaid.txt")
    shutil.copy2(NM / "katex" / "dist" / "katex.min.js", OUT / "katex.min.js")
    shutil.copy2(NM / "katex" / "LICENSE", OUT / "LICENSE.katex.txt")
    # Only the woff2 fonts ship: every WebView reads them, and the stylesheet
    # lists woff2 first, so the woff/ttf fallbacks are never requested.
    for f in (NM / "katex" / "dist" / "fonts").glob("*.woff2"):
        shutil.copy2(f, OUT / "fonts" / f.name)
    shutil.copy2(NM / "katex" / "dist" / "katex.min.css", OUT / "katex.min.css")
    (OUT / "VERSIONS.txt").write_text(
        f"mermaid {version('mermaid')}\nkatex {version('katex')}\n", encoding="utf-8")
    print("vendored into", OUT)


if __name__ == "__main__":
    main()
