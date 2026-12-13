"""``python -m plexcache.healthcheck``: ``python -m dionysus.healthcheck``, by the name it had before the app was renamed."""

import runpy

if __name__ == "__main__":
    runpy.run_module("dionysus.healthcheck", run_name="__main__", alter_sys=True)
