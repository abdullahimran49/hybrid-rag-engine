"""Download and load the GitLab Handbook markdown subset.

The handbook now lives in https://gitlab.com/gitlab-com/content-sites/handbook
(the old www-gitlab-com/source/handbook path was retired). Markdown pages sit
under content/handbook/<section>/.

Scope is controlled by HANDBOOK_SECTIONS (comma-separated section dirs) and
HANDBOOK_DIR in .env — see .env.example. To scale up, add sections (e.g.
"engineering") and re-run:

    python -m ingest.load_docs          # download the configured subset
    python -m ingest.embed_and_store    # re-ingest

Only the targeted subdirectories are downloaded (via the GitLab archive API
with a path filter), never the whole repo.
"""

from __future__ import annotations

import io
import os
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GITLAB_PROJECT = "gitlab-com%2Fcontent-sites%2Fhandbook"
ARCHIVE_URL = (
    "https://gitlab.com/api/v4/projects/{project}/repository/archive.zip?path={path}"
)

DEFAULT_SECTIONS = "total-rewards,communication,people-policies,values"


def handbook_dir() -> Path:
    d = Path(os.getenv("HANDBOOK_DIR", "docs/handbook"))
    return d if d.is_absolute() else PROJECT_ROOT / d


def configured_sections() -> list[str]:
    raw = os.getenv("HANDBOOK_SECTIONS", DEFAULT_SECTIONS)
    return [s.strip().strip("/") for s in raw.split(",") if s.strip()]


@dataclass
class HandbookDoc:
    """One markdown page, frontmatter stripped."""

    document: str  # relative path, e.g. "total-rewards/benefits/_index.md"
    title: str     # from YAML frontmatter, falls back to filename
    text: str


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------

def download_sections(sections: list[str] | None = None, dest: Path | None = None) -> int:
    """Fetch each configured section subtree as a zip archive and extract the
    markdown files into HANDBOOK_DIR/<section>/. Returns number of files written."""
    sections = sections or configured_sections()
    dest = dest or handbook_dir()
    written = 0
    for section in sections:
        repo_path = f"content/handbook/{section}"
        url = ARCHIVE_URL.format(project=GITLAB_PROJECT, path=repo_path.replace("/", "%2F"))
        print(f"downloading {repo_path} ...")
        with urlopen(url) as resp:
            data = resp.read()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if info.is_dir() or not info.filename.endswith(".md"):
                    continue
                # archive paths look like <repo>-<sha>/content/handbook/<section>/...
                rel = re.sub(r"^[^/]+/content/handbook/", "", info.filename)
                out = dest / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(zf.read(info))
                written += 1
    print(f"downloaded {written} markdown files to {dest}")
    return written


# ---------------------------------------------------------------------------
# Load from disk
# ---------------------------------------------------------------------------

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_TITLE_RE = re.compile(r"^title:\s*[\"']?(.+?)[\"']?\s*$", re.MULTILINE)
# Hugo shortcodes like {{% panel %}} / {{< tableau ... >}} render to nothing
# useful for RAG — drop them.
_SHORTCODE_RE = re.compile(r"\{\{[%<].*?[%>]\}\}", re.DOTALL)


def _parse_page(path: Path, root: Path) -> HandbookDoc:
    raw = path.read_text(encoding="utf-8", errors="replace")
    title = path.stem
    m = _FRONTMATTER_RE.match(raw)
    if m:
        tm = _TITLE_RE.search(m.group(1))
        if tm:
            title = tm.group(1).strip()
        raw = raw[m.end():]
    text = _SHORTCODE_RE.sub("", raw).strip()
    return HandbookDoc(document=path.relative_to(root).as_posix(), title=title, text=text)


def load_documents(root: Path | None = None) -> list[HandbookDoc]:
    """Load all markdown pages from HANDBOOK_DIR. Skips empty pages."""
    root = root or handbook_dir()
    if not root.exists():
        raise FileNotFoundError(
            f"{root} does not exist — run `python -m ingest.load_docs` to download the subset first."
        )
    docs = []
    for path in sorted(root.rglob("*.md")):
        doc = _parse_page(path, root)
        if doc.text:
            docs.append(doc)
    return docs


if __name__ == "__main__":
    download_sections()
