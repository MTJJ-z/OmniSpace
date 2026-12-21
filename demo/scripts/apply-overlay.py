from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

root = Path(sys.argv[1]).resolve()
source = Path(__file__).resolve().parents[1]
patch = source / "patches" / "ha-demo.patch"
workspace = source.parent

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

shutil.copytree(
    source / "overlay", root / "demo/src/configs/quanyu",
    dirs_exist_ok=True, ignore=shutil.ignore_patterns("home-layout.ts"),
)
shutil.copytree(source / "static/quanyu", root / "demo/public/quanyu", dirs_exist_ok=True)
component = workspace / "ha-dev/custom_components/quanyu_zhilian"
shutil.copytree(
    component / "frontend/spatial",
    root / "demo/public/quanyu/spatial",
    dirs_exist_ok=True,
    ignore=shutil.ignore_patterns("three.module.js"),
)
# All spatial imports, including the GLTF loader, share the demo's Three.js instance.
(root / "demo/public/quanyu/spatial/three.module.js").write_text(
    'export * from "../vendor/three.module.js";\n', encoding="utf-8"
)
shutil.copy2(
    component / "data/spatial-model.fixture.json",
    root / "demo/public/quanyu/spatial-model.fixture.json",
)
shutil.copy2(
    component / "data/residential-approval.fixture.json",
    root / "demo/public/quanyu/residential-approval.fixture.json",
)
reference_output = root / "demo/public/quanyu/residential-reference"
reference_output.mkdir(parents=True, exist_ok=True)
reference_source = source / "residential-reference"
for reference in (
    "floorplan-type-a-original.png",
    "generated-reference/whole-home.png",
    "generated-reference/public-zone.png",
    "generated-reference/bedrooms.png",
    "generated-reference/service-rooms.png",
):
    shutil.copy2(reference_source / reference, reference_output / Path(reference).name)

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

template = root / "demo/src/html/index.html.template"
template_text = template.read_text(encoding="utf-8")
old_twin_script = '    <script type="module" src="/quanyu/space-twin-view.js"></script>\n'
new_twin_script = '    <script type="module" src="/quanyu/spatial/space-twin-view.js"></script>'
if new_twin_script not in template_text and 'src="/quanyu/space-card.js"' in template_text:
    template.write_text(
        template_text.replace(old_twin_script, "").replace(
            '    <script type="module" src="/quanyu/space-card.js"></script>',
            '    <script type="module" src="/quanyu/space-card.js"></script>\n'
            + new_twin_script,
            1,
        ),
        encoding="utf-8",
    )

# The local modern build does not block boot on Intl locale fetches.
replace("src/resources/polyfills/intl-polyfill.ts", "await polyfillIntl();", 'void polyfillIntl().catch((error) => console.warn("Intl polyfill initialization failed", error));')
replace(
    "demo/src/html/index.html.template",
    '    <ha-demo></ha-demo>',
    '    <ha-demo></ha-demo>\n'
    '    <script type="module" src="/quanyu/space-card.js"></script>\n'
    + new_twin_script,
)

# Keep the scoped home presentation beside the pinned demo overlay. Use idempotent
# anchors in the two Lit renderers so the native HA sections and dialogs stay intact.
ui = 'src/panels/lovelace'
shutil.copy2(source / 'overlay/home-layout.ts', root / ui / 'quanyu-home.ts')
sections = f'{ui}/views/hui-sections-view.ts'
replace(sections, 'import { ResizeController }',
        'import { homeHeader, homeStyles } from "../quanyu-home";\nimport { ResizeController }')
replace(sections, '  private _maxColumns = 0;',
        '  @state() private _qyFilter = "all";\n  private _maxColumns = 0;')
replace(sections, '    this._updateMaxColumnCount();',
        '''    this.toggleAttribute("data-qy-home", this._config?.path === "home" &&
      !this.lovelace?.editMode && Boolean(this.lovelace?.config.views.some(
        view => view.path === "residential-approval")));
    this._updateMaxColumnCount();''')
replace(sections, '    const editMode = this.lovelace.editMode;',
        '''    const editMode = this.lovelace.editMode;
    const qyHome = !editMode && this._config?.path === "home" &&
      this.lovelace.config.views.some(view => view.path === "residential-approval");''')
replace(sections, '          "top-margin": Boolean(this._config?.top_margin),',
        '          "qy-home": qyHome,\n          "top-margin": Boolean(this._config?.top_margin),')
replace(sections, '        <hui-view-header\n',
        '''        ${qyHome ? homeHeader(this._qyFilter, (v: string) => {this._qyFilter = v;}) : nothing}
        <hui-view-header
''')
replace(sections, '                      class="section"\n',
        '''                      class="section"
                      ?hidden=${qyHome && this._qyFilter !== "all" &&
                        (section.config as {qyGroup?: string}).qyGroup !== this._qyFilter}
''')
replace(sections, '  static styles = css`\n    :host {',
        '  static styles = css`\n    ${homeStyles}\n    :host {')
nav = f'{ui}/hui-root.ts'
replace(nav, '    const hasTabViews = views.filter',
        '''    const qyNav = !this._editMode && views.some(view => view.path === "residential-approval");
    const hasTabViews = views.filter''')
replace(nav, '        <div class="header">\n          <slot name="toolbar">',
        '        <div class="header" ?data-qy-nav=${qyNav}>\n          <slot name="toolbar">')
replace(nav, '                          : hasTabViews\n                            ? tabs',
        '''                          : hasTabViews
                            ? qyNav ? html`<span class="qy-brand"><svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="10" fill="#12695c"/><path fill="none" stroke="white" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" d="M7 16 16 8 25 16 M10 15v9h12v-9 M16 24v-6"/><circle cx="16" cy="17" r="2.3" fill="#d5ea95"/></svg>全域智联</span>${tabs}` : tabs''')
replace(nav, '      haStyle,\n      css`\n        :host {\n          user-select: none;',
        '''      haStyle,
      css`
        .header[data-qy-nav] {
          --app-header-text-color: var(--primary-text-color);
          --app-header-selection-bar-color: transparent;
          --app-header-background-color: var(--card-background-color);
          --app-header-border-bottom: 1px solid rgba(102,128,121,.15);
          --bar-box-shadow: 0 4px 15px #1f554410;
        }
        .qy-brand { display:flex; align-items:center; gap:9px; white-space:nowrap; margin:0 36px 0 10px; font-size:18px; font-weight:700; letter-spacing:1px; }
        .qy-brand svg {width:31px;height:31px}
        [data-qy-nav] ha-tab-group-tab::part(base) {font-size:14px; font-weight:500; letter-spacing:.2px}
        [data-qy-nav] ha-tab-group-tab[aria-selected="true"]::part(base) { color:#147162; font-weight:700; background: #e6f4ee; border-radius:12px; height:36px; margin-block:10px; padding-block:0; align-items:center; }
        [data-qy-nav] ha-tab-group-tab:hover::part(base) {color:#208b78}
        @media(max-width:1050px){.qy-brand {display:none}}
        :host {
          user-select: none;''')
