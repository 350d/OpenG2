#!/usr/bin/env python3
"""Run the OpenG2 host tests: the DUML codec's own suite and the project's.

Nothing here touches USB.

    python host/run_tests.py
"""
import os
import sys
import unittest

HOST = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HOST)


def main() -> int:
    suite = unittest.TestSuite()
    for tests in (os.path.join(HOST, "duml", "tests"), os.path.join(HOST, "tests")):
        suite.addTests(unittest.defaultTestLoader.discover(tests))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
