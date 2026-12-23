"""Root-level convenience shim for FreshGuard's Django management commands.

The real management script lives in ``backend\\manage.py``. Running
``python manage.py ...`` from the project root used to fail with:

    python: can't open file 'C:\\...\\full project\\manage.py': No such file

This shim makes that command work from either directory and prints exactly where
the command is being delegated, so the working directory is never a mystery.

Examples (from the project root):

    python manage.py runserver 127.0.0.1:8000
    python manage.py migrate
    python manage.py seed_demo

Prefer ``start-backend.cmd`` for a full launch: it also applies migrations and
starts/supervises the AI service.
"""

from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND_MANAGE = ROOT / "backend" / "manage.py"

if not BACKEND_MANAGE.is_file():
    raise SystemExit(
        "[FreshGuard ERROR] backend\\manage.py was not found next to this file.\n"
        f"  Expected: {BACKEND_MANAGE}\n"
        "  Restore the backend folder, or run start-backend.cmd from the project root."
    )

# Django resolves settings and relative data paths from the backend directory.
# Python keeps the *shim's* directory at sys.path[0], so add backend explicitly
# or imports such as ``config.settings`` would fail after the chdir.
os.chdir(BACKEND_MANAGE.parent)
sys.path.insert(0, str(BACKEND_MANAGE.parent))
sys.argv[0] = str(BACKEND_MANAGE)
print(
    "[FreshGuard] Django lives in backend\\; running "
    f"{' '.join(sys.argv[1:]) or 'management command'} from {BACKEND_MANAGE.parent}."
)
runpy.run_path(str(BACKEND_MANAGE), run_name="__main__")
