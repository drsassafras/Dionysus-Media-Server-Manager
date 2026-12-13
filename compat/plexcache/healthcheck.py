"""``python -m plexcache.healthcheck``: ``python -m dionysus.healthcheck``, by the name it had before the app was renamed."""

import os
import runpy
import sys

if __name__ == "__main__":
    root = os.path.dirname(os.path.abspath(__file__))
    while not os.path.isfile(os.path.join(root, "dionysus", "__init__.py")) and root != os.path.dirname(root):
        root = os.path.dirname(root)   # (the folder dionysus is in: /app in the image, the project's own here)
    if root not in sys.path:
        sys.path.insert(0, root)
    runpy.run_module("dionysus.healthcheck", run_name="__main__", alter_sys=True)
