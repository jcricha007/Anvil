"""Qualify harmonic reconstruction from an existing native eigenarchive."""
import argparse
import json
from pathlib import Path
from anvil.harmonic_acceptance import qualify_harmonic_basis


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eigen_directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        source, target = args.eigen_directory.resolve(), args.output.resolve()
        if target == source or source in target.parents:
            parser.error("Write qualification output outside the source archive.")
    report = qualify_harmonic_basis(args.eigen_directory)
    text = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.output:
        # Never overwrite an existing report or archive file.
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(text)
    print(text, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
