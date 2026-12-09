#!/usr/bin/env python3
"""Run sdcheck from a checkout: sudo ./sdcheck.py /dev/mmcblk0"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sdcheck.cli import main  # noqa: E402

raise SystemExit(main())
