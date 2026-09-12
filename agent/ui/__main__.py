"""Entry point for the SmartLab Guardian Interactive UI.

Usage:
    python -m agent.ui

The service (Process A) must be running before starting the UI.
"""

from .app import launch

if __name__ == "__main__":
    launch()
