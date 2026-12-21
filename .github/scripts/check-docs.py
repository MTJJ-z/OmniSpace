"""Check local inline Markdown links, heading anchors and source line ranges."""

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]


def check_link(source, href):
    link = urlsplit(href)
    if link.scheme or link.netloc:
        return
    path = unquote(link.path)
    target = (source.parent / path).resolve() if path else source
    if not target.is_relative_to(ROOT) or not target.exists():
        return "missing path"
    anchor = unquote(link.fragment)
    if not anchor:
        return
    if target.is_dir():
        target = target / "README.md"
    if not target.is_file():
        return "missing file"
    text = target.read_text(encoding="utf-8")
    lines = re.fullmatch(r"L(\d+)(?:-L(\d+))?", anchor)
    if lines:
        first, last = lines.groups()
        if not 1 <= int(first) <= int(last or first) <= len(text.splitlines()):
            return "invalid line range"
        return
    headings = re.findall(r"^#{1,6} +(.+)$", text, re.MULTILINE)
    slugs = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
    if anchor not in slugs:
        return "missing heading"


def main():
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.md"],
        cwd=ROOT,
    ).decode("utf-8").split("\0")
    errors = []
    count = 0
    for path in filter(None, paths):
        source = ROOT / path
        if not source.is_file():
            continue
        fenced = False
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if fenced:
                continue
            for href in re.findall(r"\]\(([^)\s]+)\)", line):
                count += 1
                problem = check_link(source, href)
                if problem:
                    errors.append(f"{path}:{number}: {problem}: {href}")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Scanned {count} links. Local targets OK.")


if __name__ == "__main__":
    main()
