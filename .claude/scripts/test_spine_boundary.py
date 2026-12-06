#!/usr/bin/env python3
"""YED-595: the repo passes its own Supabase boundary check (factory-tests runs every test_*.py).

Fails when a tracked code file reaches Supabase without an allowlist entry, when an entry is stale, or when an
allowlisted file is not T2. The rules and fixtures live in spine_boundary.py (--selftest).
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spine_boundary  # noqa: E402

if __name__ == "__main__":
    sys.exit(spine_boundary.main([]))
