"""``python -m plexcache.optimize``: ``python -m dionysus.optimize``, by the name it had before the app was renamed."""

import runpy

runpy.run_module("dionysus.optimize", run_name="__main__", alter_sys=True)
