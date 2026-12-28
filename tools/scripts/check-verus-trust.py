#!/usr/bin/env python3
"""Keep every trusted Verus construct in the reviewed src/trusted.rs."""
import os
import re
import sys
from pathlib import Path


TRUSTED = re.compile(
    r"\b(?:assume|admit)\s*\(|external_(?:body|type_specification|fn_specification)|\bassume_[a-z_]+"
)


def check(src):
    """Read all Rust sources, including nested modules, or fail the check."""
    if not (src / "lib.rs").is_file():
        raise ValueError(f"missing {src / 'lib.rs'}")

    def unreadable(exc):
        raise exc

    bad = []
    for folder, _, files in os.walk(src, onerror=unreadable):
        for name in files:
            path = Path(folder, name)
            if path == src / "trusted.rs" or not name.endswith(".rs"):
                continue
            text = path.read_text()
            for match in TRUSTED.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                bad.append(f"{path}:{line}: {match.group().strip()}")
    return sorted(bad)


if __name__ == "__main__":
    try:
        problems = check(Path(sys.argv[1]))
    except (OSError, UnicodeError, ValueError) as exc:
        sys.exit(f"cannot check trusted constructs: {exc}")
    for problem in problems:
        print(problem)
    sys.exit(bool(problems))
