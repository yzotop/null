#!/usr/bin/env python3
"""Проверяет внутренние ссылки и ресурсы статического сайта."""

from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
import re
import subprocess
from urllib.parse import unquote, urljoin, urlsplit

from generate_sitemap import SITE_ORIGIN


ROOT = Path(__file__).resolve().parents[1]
SITE_HOST = urlsplit(SITE_ORIGIN).netloc
CSS_URL = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.IGNORECASE)
REFRESH = re.compile(r";\s*url\s*=\s*(.+)", re.IGNORECASE)


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.anchors = set()
        self.references = []
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.anchors.add(attrs["id"])
        if tag == "a" and attrs.get("name"):
            self.anchors.add(attrs["name"])

        line, _ = self.getpos()
        self.references.extend(
            (line, attrs[key]) for key in ("href", "src", "poster") if attrs.get(key)
        )
        self.references.extend(css_references(attrs.get("style") or "", line))
        if tag == "meta" and (attrs.get("http-equiv") or "").lower() == "refresh":
            match = REFRESH.search(attrs.get("content") or "")
            if match:
                self.references.append((line, match[1].strip(" \"'")))
        if tag == "style":
            self.in_style = True

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            line, _ = self.getpos()
            self.references.extend(css_references(data, line))


def css_references(source, start_line=1):
    for match in CSS_URL.finditer(source):
        if match[2] and not match[2].startswith("#"):
            yield start_line + source.count("\n", 0, match.start()), match[2]


def load_sources(files):
    pages, styles = {}, {}
    for path in sorted(files):
        suffix = PurePosixPath(path).suffix
        if suffix == ".html":
            page = Page()
            page.feed((ROOT / path).read_text(encoding="utf-8"))
            page.close()
            pages[path] = page
        elif suffix == ".css":
            styles[path] = list(css_references((ROOT / path).read_text(encoding="utf-8")))
    return pages, styles


def link_error(source, raw, files, pages):
    base = "/" + source
    if base.endswith("/index.html"):
        base = base.removesuffix("index.html")
    try:
        url = urlsplit(urljoin(SITE_ORIGIN + base, raw.strip()))
    except ValueError:
        return "некорректный URL"
    if url.scheme not in {"http", "https"} or url.netloc != SITE_HOST:
        return None
    path = unquote(url.path).lstrip("/")
    if path not in files:
        path = str(PurePosixPath(path) / "index.html")
    if path not in files:
        return "файл не найден"

    anchor = unquote(url.fragment).partition(":~:")[0]
    if anchor and path in pages and anchor not in pages[path].anchors and anchor.lower() != "top":
        return "якорь не найден"
    return None


def main():
    listing = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT
    )
    files = {path for path in listing.decode().split("\0") if path and (ROOT / path).is_file()}
    pages, styles = load_sources(files)
    references = {path: page.references for path, page in pages.items()} | styles
    errors = 0
    for path, links in references.items():
        for line, url in links:
            error = link_error(path, url, files, pages)
            if error:
                print(f"{path}:{line}: {error}: {url}")
                errors += 1

    print(f"Проверено страниц: {len(pages)}, таблиц стилей: {len(styles)}, ошибок: {errors}")
    return int(errors > 0)


if __name__ == "__main__":
    raise SystemExit(main())
