#!/usr/bin/env python3
"""Runs output_evaluator_eval.py --selftest in CI (the *_eval.py files themselves are not picked up). Offline, free."""
import pathlib
import subprocess
import sys

sys.exit(subprocess.run([sys.executable, str(pathlib.Path(__file__).with_name("output_evaluator_eval.py")), "--selftest"]).returncode)
