#!/bin/sh
# hassnvr acceptance test, part 1 (local). See SPEC.md.  Examples:  ./run.sh   ./run.sh -k "d3 or e1"
set -e
cd "$(dirname "$0")/../.."
python3 -m pip show playwright >/dev/null 2>&1 || python3 -m pip install --break-system-packages -q playwright pytest pillow aiohttp
python3 -m pytest -q -p no:cacheprovider tests/acceptance "$@"
status=$?
echo "Report: tests/acceptance/out/report.md"
exit $status
