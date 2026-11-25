#!/bin/sh
# macOS: double-click to open the local bookgen WebUI.
cd "$(dirname "$0")" || exit 1
exec ./bookgen serve
