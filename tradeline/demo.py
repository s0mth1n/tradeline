"""One command: python -m tradeline.demo [package folder]. Runs the whole suite and prints the award memo."""
import json
import sys

from .pipeline import render_text, run_package


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/switchgear"
    mem = run_package(path)
    print(render_text(mem))
    if "--json" in sys.argv:
        print(json.dumps(mem, indent=1))


if __name__ == "__main__":
    main()
