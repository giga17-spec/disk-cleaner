#!/bin/bash
# Mac-ზე ორჯერ დააკლიკე ამ ფაილს Finder-ში და აპი გაიხსნება ბრაუზერში.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 ვერ ვიპოვე. დააყენე Command Line Tools:  xcode-select --install"
  exit 1
fi
exec python3 -m sivrtse "$@"
