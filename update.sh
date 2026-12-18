#!/usr/bin/env bash
set -e
echo "=== Update SI RKM RT.06 dari GitHub Release ==="
git fetch https://github.com/antounba/sirkm-release.git main
git reset --hard FETCH_HEAD
if [ -d "backend/.venv" ]; then
  backend/.venv/bin/pip install -r backend/requirements.txt --quiet
fi
echo "Update selesai! Database backend/data/rt06.db dan logo upload tetap aman."
echo "Silakan restart Python App di aaPanel jika ada pembaruan backend."
