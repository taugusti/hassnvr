#!/bin/sh
# hassnvr accepttest, del 1 (lokal). Se SPEC.md.  Eksempler:  ./run.sh   ./run.sh -k "d3 or e1"
set -e
cd "$(dirname "$0")/../.."
python3 -m pip show playwright >/dev/null 2>&1 || python3 -m pip install --break-system-packages -q playwright pytest pillow aiohttp
python3 -m pytest -q -p no:cacheprovider tests/acceptance "$@"
status=$?
echo "Rapport: tests/acceptance/out/report.md"
exit $status
