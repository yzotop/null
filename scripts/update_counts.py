#!/usr/bin/env python3
"""Recounts site contents and updates the numbers in man.html, index.html and essays/index.html.

Usage:  python3 scripts/update_counts.py [--dry-run]

Reads:  essays/, objects/, visuals/, visuals/charts/, books/, music/
        data/links.json  (nodes / edges of the link graph)
Writes: in-place edits to the three index pages — numbers only

Idempotent: a second run reports every position as unchanged.

Counting rule — by path, not by graph type. Every row in the man-page
CONTENTS table is keyed by a path, so each number is simply "how many
.html pages live at that path", index.html excluded.

One consequence worth knowing: visuals/terminal.html is typed `curious`
in the graph (an object, not a visualisation), so the graph counts 35
visuals where the filesystem has 36. Path-based counting says 36. The
graph is used only for the node/edge totals of map.html.

Also agrees the noun with the number: 1591 ребро, 1592 ребра, 1595 рёбер.
Without this a recount quietly produces broken Russian ("1591 рёбер").
"эссе" is indeclinable and carries no forms.

Fails loudly: if a pattern is not found, the script reports it and exits
non-zero rather than silently leaving a stale number behind.
"""
from __future__ import annotations

from html import unescape
import json
import os
import re
import sys
from urllib.parse import unquote, urljoin, urlsplit

from generate_sitemap import SITE_ORIGIN

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ESSAY_INDEX = "essays/index.html"
ESSAY_HEADER = re.compile(r'<div class="essay-section-header" id="(s\d+)">')
ESSAY_CARD = re.compile(r'<a class="card" href="#(s\d+)">')
ESSAY_ENTRY = re.compile(r'<a class="essay-item" href="([^"]+)"')


def is_redirect(path: str) -> bool:
    """True for a redirect stub — a page whose only job is to forward.

    null keeps a few of these after renames (essays/two-systems.html →
    oshibki-po-pravilam.html). They carry a canonical to the real page and
    must not be counted as content.
    """
    with open(path, encoding="utf-8") as f:
        return 'http-equiv="refresh"' in f.read(1024)


def content_pages(*parts: str, recursive: bool = False):
    """Yield content .html paths, excluding index pages and redirect stubs."""
    root = os.path.join(ROOT, *parts)
    walker = (
        ((dp, fn) for dp, _, fns in os.walk(root) for fn in fns)
        if recursive
        else ((root, fn) for fn in os.listdir(root))
    )
    for directory, filename in walker:
        path = os.path.join(directory, filename)
        if filename.endswith(".html") and filename != "index.html" and not is_redirect(path):
            yield path


def count_pages(*parts: str, recursive: bool = False) -> int:
    return sum(1 for _ in content_pages(*parts, recursive=recursive))


def recount_essay_index(source: str) -> tuple[str, dict[str, int]]:
    """Derive category totals from the links to files in the essay catalogue."""
    essay_paths = {"/essays/" + os.path.basename(path) for path in content_pages("essays")}
    base = SITE_ORIGIN + "/essays/"
    site_host = urlsplit(base).netloc
    sections = ESSAY_HEADER.split(source)
    section_ids = sections[1::2]
    card_ids = ESSAY_CARD.findall(sections[0])
    if not section_ids or sorted(section_ids) != sorted(card_ids) or len(set(section_ids)) != len(section_ids):
        raise ValueError("категории и карточки essays/index.html должны соответствовать друг другу")

    seen = set()
    counts = {}
    for section, body in zip(section_ids, sections[2::2]):
        entries = set()
        for href in ESSAY_ENTRY.findall(body):
            url = urlsplit(urljoin(base, unescape(href)))
            path = unquote(url.path)
            if url.scheme not in {"http", "https"} or url.netloc != site_host or path not in essay_paths:
                continue
            if path in seen:
                raise ValueError(f"эссе несколько раз указано в оглавлении: {path}")
            seen.add(path)
            entries.add(path)
        counts[section] = len(entries)

    if missing := essay_paths - seen:
        raise ValueError("эссе отсутствуют в оглавлении: " + ", ".join(sorted(missing)))

    def with_count(text: str, pattern: str, number: int) -> str:
        def replace(match):
            old = match[2]
            digits = str(number).zfill(len(old)) if old.startswith("0") and len(old) > 1 else str(number)
            return match[1] + digits + match[3]

        result, matches = re.subn(pattern, replace, text, flags=re.S)
        if matches != 1:
            raise ValueError("счётчик секции или карточки essays/index.html должен встречаться ровно один раз")
        return result

    prefix = sections[0]
    result = []
    for section, body in zip(section_ids, sections[2::2]):
        count = counts[section]
        prefix = with_count(
            prefix,
            rf'(<a class="card" href="#{section}">(?:(?!</a>).)*?<div class="card-num">)(\d+)( эссе</div>)',
            count,
        )
        header, marker, items = body.partition('<div class="essay-list">')
        if not marker:
            raise ValueError(f"не найден список эссе в секции {section}")
        header = with_count(header, r'(<span class="essay-section-count">)(\d+)(</span>)', count)
        result.extend([f'<div class="essay-section-header" id="{section}">', header, marker, items])

    return prefix + "".join(result), counts


def collect_counts() -> dict[str, int]:
    with open(os.path.join(ROOT, "data", "links.json"), encoding="utf-8") as f:
        graph = json.load(f)
    return {
        "essays": count_pages("essays"),
        "objects": count_pages("objects", recursive=True),
        "visuals": count_pages("visuals"),
        "charts": count_pages("visuals", "charts"),
        "books": count_pages("books"),
        "music": count_pages("music"),
        "nodes": len(graph["nodes"]),
        "edges": len(graph["edges"]),
    }


def plural(n: int, forms: tuple[str, str, str]) -> str:
    """Russian numeral agreement: (1 ребро, 2 ребра, 5 рёбер)."""
    one, few, many = forms
    if n % 100 in range(11, 15):
        return many
    last = n % 10
    if last == 1:
        return one
    if last in (2, 3, 4):
        return few
    return many


# Each rule: (file, label, regex, key in counts, forms or None).
# Group 1 is context kept verbatim, group 2 is the number, group 3 is the
# noun that follows. With forms=None group 3 is also kept verbatim, so
# nothing but the digits can change.
def build_rules(c: dict[str, int]) -> list[tuple]:
    man = "man.html"
    idx = "index.html"

    def card(section: str) -> str:
        # <a class="section-card" href="essays/"> ... <div class="card-count-num">39</div>
        return (
            r'(<a class="section-card" href="' + section + r'/">'
            r'(?:(?!</a>).)*?<div class="card-count-num">)(\d+)(</div>)'
        )

    OBJ = ("объект", "объекта", "объектов")
    VIS = ("визуализация", "визуализации", "визуализаций")
    TOOL = ("инструмент", "инструмента", "инструментов")
    BOOK = ("книга", "книги", "книг")
    ALBUM = ("альбом", "альбома", "альбомов")
    NODE = ("узел", "узла", "узлов")
    EDGE = ("ребро", "ребра", "рёбер")
    LINK = ("связь", "связи", "связей")

    def alt(forms: tuple[str, str, str]) -> str:
        return "(?:" + "|".join(sorted(set(forms), key=len, reverse=True)) + ")"

    return [
        # ─── man.html · CONTENTS ───
        (man, "man · objects",  r'(/objects/</td><td class="v">)(\d+)( ' + alt(OBJ) + r')', "objects", OBJ),
        (man, "man · essays",   r'(/essays/</td><td class="v">)(\d+)( эссе)', "essays", None),
        (man, "man · visuals",  r'(/visuals/</td><td class="v">)(\d+)( ' + alt(VIS) + r')', "visuals", VIS),
        (man, "man · charts",   r'(/visuals/charts/</td><td class="v">)(\d+)( ' + alt(TOOL) + r')', "charts", TOOL),
        (man, "man · books",    r'(/books/</td><td class="v">)(\d+)( ' + alt(BOOK) + r')', "books", BOOK),
        (man, "man · music",    r'(/music/</td><td class="v">)(\d+)( ' + alt(ALBUM) + r')', "music", ALBUM),
        (man, "man · nodes",    r'(граф связей · )(\d+)( ' + alt(NODE) + r')', "nodes", NODE),
        (man, "man · edges",    r'(граф связей · \d+ \S+ · )(\d+)( ' + alt(EDGE) + r')', "edges", EDGE),
        # ─── index.html · карточки разделов ───
        # книги намеренно показывают ∞ в card-count-num — не трогаем
        (idx, "index · objects",     card("objects"), "objects", None),
        (idx, "index · essays",      card("essays"), "essays", None),
        (idx, "index · visuals",     card("visuals"), "visuals", None),
        (idx, "index · music",       card("music"), "music", None),
        (idx, "index · music (tag)", r'(<div class="card-tag">suno · sonic pi · )(\d+)( ' + alt(ALBUM) + r')', "music", ALBUM),
        (idx, "index · books (meta)", r'(<div class="card-meta">)(\d+)( ' + alt(BOOK) + r')', "books", BOOK),
        # ─── index.html · плашка графа ───
        (idx, "index · nodes", r'(<span class="left">)(\d+)( ' + alt(NODE) + r')', "nodes", NODE),
        (idx, "index · edges", r'(<span class="left">\d+ \S+ · )(\d+)( ' + alt(LINK) + r')', "edges", LINK),
    ]


def main() -> int:
    dry_run = "--dry-run" in sys.argv[1:]
    counts = collect_counts()

    print("посчитано по файлам:")
    for k, v in counts.items():
        print(f"   {k:<8} {v}")
    print()

    with open(os.path.join(ROOT, ESSAY_INDEX), encoding="utf-8") as f:
        essay_index = f.read()
    try:
        updated_essays, sections = recount_essay_index(essay_index)
    except ValueError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    essay_changed = updated_essays != essay_index
    print(f"оглавление эссе: {len(sections)} секций, {sum(sections.values())} эссе")
    if essay_changed:
        print(f"   → {ESSAY_INDEX}: обновление счётчиков секций и карточек")

    files: dict[str, str] = {}
    changed_files: set[str] = set()
    changed = 0
    failed: list[str] = []

    for fname, label, pattern, key, forms in build_rules(counts):
        if fname not in files:
            with open(os.path.join(ROOT, fname), encoding="utf-8") as f:
                files[fname] = f.read()

        rx = re.compile(pattern, re.S)
        m = rx.search(files[fname])
        if not m:
            print(f"   ✗ {label:<22} шаблон не найден")
            failed.append(label)
            continue

        was, now = int(m.group(2)), counts[key]
        tail_was = m.group(3)
        tail_now = (" " + plural(now, forms)) if forms else tail_was

        if was == now and tail_was == tail_now:
            print(f"   = {label:<22} {was}{tail_was} (без изменений)")
            continue

        files[fname] = rx.sub(lambda mm: mm.group(1) + str(now) + tail_now, files[fname], count=1)
        changed_files.add(fname)
        print(f"   → {label:<22} {was}{tail_was} → {now}{tail_now}")
        changed += 1

    print()
    if failed:
        print(f"ОШИБКА: шаблонов не найдено — {len(failed)}: {', '.join(failed)}")
        print("Ничего не записано.")
        return 1

    if dry_run:
        print(f"--dry-run: позиций в основных индексах — {changed}, оглавление эссе: "
              f"{'обновилось бы' if essay_changed else 'актуально'}. Файлы не тронуты.")
        return 0

    if essay_changed:
        files[ESSAY_INDEX] = updated_essays
        changed_files.add(ESSAY_INDEX)
    if not changed_files:
        print("Всё уже актуально, записывать нечего.")
        return 0

    for fname in sorted(changed_files):
        with open(os.path.join(ROOT, fname), "w", encoding="utf-8") as f:
            f.write(files[fname])
    print(f"обновлено файлов: {len(changed_files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
