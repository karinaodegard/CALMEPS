"""Startpunkt for PyInstaller (og for `python run_calmeps.py`)."""
import multiprocessing as mp
import sys

if __name__ == "__main__":
    mp.freeze_support()
    from calmeps.cli import entry

    sys.exit(entry())
