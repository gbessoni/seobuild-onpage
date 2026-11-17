"""Makes `python3 -m unittest discover tests/` collect the suite.

The test files are plain scripts with module-level test_* functions (each also
runs standalone with `python3 tests/test_<name>.py`). unittest only collects
TestCase classes, so without this loader discovery finds zero tests. This
wraps every test_* function in every tests/test_*.py file as a FunctionTestCase.
"""

import importlib
import inspect
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for path in sorted(HERE.glob("test_*.py")):
        if path.stem == "test_all":
            continue
        module = importlib.import_module(path.stem)
        for name, fn in inspect.getmembers(module, inspect.isfunction):
            if name.startswith("test_") and fn.__module__ == module.__name__:
                suite.addTest(unittest.FunctionTestCase(fn, description=f"{path.stem}.{name}"))
    return suite
