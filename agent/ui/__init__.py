# SmartLab Guardian — Interactive UI package (Process B)
# Run with: python -m agent.ui

from __future__ import annotations

import os
import sys
from pathlib import Path


def ensure_tcl_tk_env() -> None:
    """Populate TCL_LIBRARY and TK_LIBRARY when running inside a Windows virtualenv."""
    if os.name != "nt":
        return
    tcl_root = Path(sys.base_prefix) / "tcl"
    tcl_dir = tcl_root / "tcl8.6"
    tk_dir = tcl_root / "tk8.6"
    if tcl_dir.is_dir() and not os.environ.get("TCL_LIBRARY"):
        os.environ["TCL_LIBRARY"] = tcl_dir.as_posix()
    if tk_dir.is_dir() and not os.environ.get("TK_LIBRARY"):
        os.environ["TK_LIBRARY"] = tk_dir.as_posix()


ensure_tcl_tk_env()
