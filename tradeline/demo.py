"""One command: python -m tradeline.demo [package folder] [--model file.gguf]. Runs the whole suite and prints the award memo."""
import json
import sys

from .pipeline import render_text, run_package


def main():
    path = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "data/switchgear"
    llm = None
    if "--model" in sys.argv:
        from .llm import LocalLLM
        llm = LocalLLM(sys.argv[sys.argv.index("--model") + 1])
    mem = run_package(path, llm)
    print(render_text(mem))
    if "--json" in sys.argv:
        print(json.dumps(mem, indent=1))


if __name__ == "__main__":
    main()
