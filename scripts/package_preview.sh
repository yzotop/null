#!/bin/sh
# Build a local preview from the committed site files.
set -eu

if [ "$#" -ne 1 ]; then
  echo "Usage: sh scripts/package_preview.sh NEW_DIRECTORY" >&2
  exit 2
fi

archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
git archive --format=tar --output="$archive" HEAD -- \
  index.html find.html map.html man.html favicon.svg favicon-180.png sitemap.xml \
  assets books charts data/links.json essays fonts music objects styles visuals
mkdir -- "$1"
tar -xf "$archive" -C "$1"
