"""Build Russian pages with their own navigation, search index and translations."""

from pathlib import Path
from runpy import run_path

shared = run_path(str(Path(__file__).resolve().parents[1] / "conf.py"))
for key in (
    "project",
    "author",
    "copyright",
    "release",
    "version",
    "extensions",
    "root_doc",
    "source_suffix",
    "myst_enable_extensions",
    "myst_substitutions",
    "nitpicky",
    "autodoc_member_order",
    "html_theme",
    "html_title",
    "html_theme_options",
):
    globals()[key] = shared[key]

language = "ru"
templates_path = ["../_templates"]
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]
base_url = shared["html_baseurl"]
html_baseurl = base_url.rstrip("/") + "/ru/" if base_url else ""
