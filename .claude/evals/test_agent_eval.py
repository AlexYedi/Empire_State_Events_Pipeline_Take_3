#!/usr/bin/env python3
"""test_agent_eval: offline selftest of agent_eval.py (YED-689). No model call: it pins the checks, and that no case
can be passed by an empty answer or by repeating the input.

Usage:  python3 .claude/evals/test_agent_eval.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_eval  # noqa: E402

if __name__ == "__main__":
    sys.exit(agent_eval.selftest())
