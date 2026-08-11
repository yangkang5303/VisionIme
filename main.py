#!/usr/bin/env python3
"""CLI entry point for VisionIme."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from visionime.daemon import main

if __name__ == "__main__":
    raise SystemExit(main())
