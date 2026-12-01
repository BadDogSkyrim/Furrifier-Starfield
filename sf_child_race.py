"""Add a child race for each furry race to FSF.esm. See fsftools/child_race.py.

    python sf_child_race.py --out DIR [--races DIR] [--data DIR]
"""
import sys

from fsftools.child_race import main

if __name__ == '__main__':
    sys.exit(main())
