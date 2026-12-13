"""``python -m plexcache``: ``python -m dionysus``, by the name it had before the app was renamed."""

import runpy

runpy.run_module("dionysus", run_name="__main__", alter_sys=True)
