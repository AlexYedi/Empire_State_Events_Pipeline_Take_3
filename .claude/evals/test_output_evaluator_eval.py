#!/usr/bin/env python3
"""Runs the scorer's offline selftest in CI, which only picks up test_*.py here (YED-610). No model calls."""
import sys

import output_evaluator_eval

sys.exit(output_evaluator_eval.selftest())
