#!/usr/bin/env python3
# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""Run id-voice-gate without installing it: python SKILL_DIR/scripts/idgate.py check FILE"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


def _main():
    # This file and the package share the name "idgate": the folder must come first on the
    # path, where the package (a directory) wins over this module.
    if sys.path[:1] != [_HERE]:
        sys.path.insert(0, _HERE)
    from idgate.cli import main
    return main()


if __name__ == "__main__":
    sys.exit(_main())
