#!/bin/sh
# hassnvr acceptance test, part 1 (local). See SPEC.md.  Examples:  ./run.sh   ./run.sh -k "d3 or e1"
set -e
cd "$(dirname "$0")/../.."
python3 -m pip show playwright >/dev/null 2>&1 || python3 -m pip install --break-system-packages -q playwright pytest pillow aiohttp
# the detector app needs its own Python packages (openvino)
V=tests/acceptance/out/detektor-venv
if [ -z "$DETEKTOR_PY" ] && ! "$V/bin/python" -c 'import openvino, cv2, yaml' 2>/dev/null; then
  python3 -m venv "$V"
  "$V/bin/pip" install -q "openvino==2025.2.0" "opencv-python-headless>=4.9,<5" "numpy<2.3" pyyaml
fi
python3 -m pytest -q -p no:cacheprovider tests/acceptance "$@"
status=$?
echo "Report: tests/acceptance/out/report.md"
exit $status
