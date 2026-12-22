#!/usr/bin/env python3
"""Validate MilkDrop (.milk) preset files.

Checks structure only — it does not render or lint the expressions. Usage:

    python3 tools/presets/validate.py [path ...]

Each path may be a `.milk` file or a directory (searched recursively).
Exit status is 0 if no errors were found, 1 otherwise.
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

# Keys whose value is an equation/script list. Empty values are legal for
# these: MilkDrop uses empty slots as spacers, e.g. "per_frame_4=".
EQUATION_KEYS = {"per_frame", "per_frame_init", "per_vertex", "per_pixel", "warp", "comp"}


# Custom wave/shape equations are numbered without an underscore before the
# number (wave_0_per_point5, shape_1_per_frame3, wave_2_init1) and may also be blank.
WAVE_SHAPE_EQ = re.compile(r"^((?:wave|shape)_\d+_(?:init|per_frame|per_point))(\d+)$")


def equation_slot(key: str):
    """(series, number) for a numbered equation/shader key, else None."""
    m = WAVE_SHAPE_EQ.match(key)
    if m:
        return m.group(1), int(m.group(2))
    base, _, num = key.rpartition("_")
    if base in EQUATION_KEYS and num.isdigit():
        return base, int(num)
    return None


def is_equation_key(key: str) -> bool:
    return equation_slot(key) is not None


def validate(path: Path) -> int:
    errors: list[str] = []
    warnings: list[str] = []
    sections: list[tuple[str, int]] = []
    numbers: dict[str, list[int]] = defaultdict(list)

    text = path.read_text(encoding="utf-8", errors="replace")
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith((";", "//", "#")):
            continue  # comment
        if line.startswith("[") and line.endswith("]"):
            sections.append((line[1:-1], lineno))
            continue
        if "=" not in line:
            errors.append(f"{lineno}: not a section, comment, or key=value: {raw[:60]!r}")
            continue

        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not key:
            errors.append(f"{lineno}: empty key: {raw[:60]!r}")
            continue
        if not value and not is_equation_key(key):
            errors.append(f"{lineno}: empty value for {key!r}")
            continue

        slot = equation_slot(key)
        if slot:
            numbers[slot[0]].append(slot[1])

    # Gaps in numbered keys: MilkDrop reads them in order and stops at the
    # first missing number, so a gap silently drops every later line.
    for base, nums in numbers.items():
        nums = sorted(set(nums))
        if nums != list(range(1, len(nums) + 1)):
            missing = [n for n in range(1, max(nums) + 1) if n not in nums]
            warnings.append(f"{base}: numbered slots have gaps; missing {missing} (later entries ignored)")

    if not sections:
        errors.append("no [presetNN] section found")
    else:
        for name, lineno in sections:
            if not name.lower().startswith("preset"):
                warnings.append(f"{lineno}: section {name!r} does not look like a preset")

    print(f"{path}:")
    for e in errors:
        print(f"  ERROR   {e}")
    for w in warnings:
        print(f"  WARN    {w}")
    if not errors and not warnings:
        print("  OK")
    return 1 if errors else 0


def main(argv: list[str]) -> int:
    paths = argv or ["presets"]
    status = 0
    files: list[Path] = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files.extend(sorted(p.rglob("*.milk")))
        elif p.is_file():
            files.append(p)
        else:
            print(f"not found: {p}", file=sys.stderr)
            status = 1
    if not files:
        print("no .milk files found", file=sys.stderr)
        return 1
    for f in files:
        if validate(f):
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
