#!/usr/bin/env python3
"""
Convenience launcher for the cgMLST NiceGUI.

Usage (inside venv in WSL):
    python -m gui.run
    # or
    python gui/run.py
"""
from gui.app import main

if __name__ == "__main__":
    main()
