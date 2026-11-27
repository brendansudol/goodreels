#!/bin/zsh
cd -- "${0:A:h}" || exit 1
exec env PYTHONDONTWRITEBYTECODE=1 python3 serve.py --open
