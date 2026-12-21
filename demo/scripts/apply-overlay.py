from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

root = Path(sys.argv[1]).resolve()
source = Path(__file__).resolve().parents[1]
patch = source / "patches" / "ha-demo.patch"

# Support repeat builds and older checkouts that already contain the demo hooks.
# Check each file's patch before applying any changes.
text = patch.read_text(encoding="utf-8")
patches = re.split(r"(?=^diff --git )", text, flags=re.MULTILINE)[1:]

def apply(args, content, check=False):
    return subprocess.run(
        ["git", "apply", "--ignore-space-change", *args], cwd=root,
        env={**os.environ, "GIT_CEILING_DIRECTORIES": str(root.parent)},
        input=content.encode("utf-8"), capture_output=True, check=check,
    )

pending = []
for item in patches:
    if apply(["--check"], item).returncode == 0:
        pending.append(item)
    elif apply(["--check", "--reverse"], item).returncode != 0:
        sys.exit(f"Cannot apply Home Assistant demo hooks: {item.splitlines()[0]}")
if pending:
    apply([], "".join(pending), check=True)

shutil.copytree(source / "overlay", root / "demo/src/configs/quanyu", dirs_exist_ok=True)
shutil.copytree(source / "static/quanyu", root / "demo/public/quanyu", dirs_exist_ok=True)

def replace(relative, old, new):
    path = root / relative
    text = path.read_text(encoding="utf-8")
    if new in text:
        return
    if old not in text:
        sys.exit(f"Cannot apply Home Assistant build hook: {relative}")
    path.write_text(text.replace(old, new), encoding="utf-8")

# With pnpm's isolated layout these plugins belong to preset-env, not the
# frontend root. Resolve the exact versions already in the upstream lockfile.
for plugin in ("@babel/plugin-transform-class-properties", "@babel/plugin-transform-private-methods"):
    replace(
        "build-scripts/bundle.cjs",
        f'    "{plugin}",',
        f'    require.resolve("{plugin}", {{ paths: [require.resolve("@babel/preset-env")] }}),',
    )

# Babel receives native Windows paths. Match both separators for the CommonJS
# override and its ESM/polyfill exclusions, including scoped package names.
replace("build-scripts/bundle.cjs", r"include: /\/node_modules\//", r"include: /[\\/]node_modules[\\/]/")
replace(
    "build-scripts/bundle.cjs",
    'new RegExp(`/node_modules/${p}/`)',
    r'new RegExp(`/node_modules/${p}/`.replaceAll("/", String.raw`[\\/]`))',
)

# The local modern build does not block boot on Intl locale fetches.
replace("src/resources/polyfills/intl-polyfill.ts", "await polyfillIntl();", 'void polyfillIntl().catch((error) => console.warn("Intl polyfill initialization failed", error));')
replace("demo/src/html/index.html.template", '    <ha-demo></ha-demo>', '    <ha-demo></ha-demo>\n    <script type="module" src="/quanyu/space-card.js"></script>')
