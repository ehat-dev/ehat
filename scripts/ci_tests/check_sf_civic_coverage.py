"""Check that the SF Civic tests don't run fewer of ehat's lines than before a change.

This counts the lines that the tests don't run, for the current directory and for a directory with the code before the
change, e.g. from `git worktree add <directory> main`. It fails if there are more than before, which happens if:

- new code has no test in `tests_ehat/sf_civic/`, or
- a test was removed that was the only one to run some lines.

It only compares the totals, so moving code is fine, and so is a fix in lines that no test runs yet.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

# This test only checks that queries compile. Lines that only run there have no check of their result.
_LEFT_OUT_TEST = "tests_ehat/sf_civic/test_sf_civic_compiles.py::test_everything_compiles"


def _get_lines_not_run(directory: Path, config_file: Path) -> Optional[Mapping[str, Sequence[int]]]:
    """Return the line numbers for each file, or None if the tests fail."""
    with tempfile.TemporaryDirectory() as output_directory:
        data_option = f"--data-file={output_directory}/data"
        report_path = Path(output_directory) / "report.json"
        coverage_command = (sys.executable, "-m", "coverage")
        environment = {**os.environ, "PYTHONPATH": str(directory)}
        test_command = ("-m", "pytest", "-q", "tests_ehat/sf_civic", f"--deselect={_LEFT_OUT_TEST}")
        result = subprocess.run(
            (*coverage_command, "run", data_option, f"--rcfile={config_file}", *test_command),
            cwd=directory,
            env=environment,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print(f"In {directory}:\n{result.stdout}\n{result.stderr}")
            return None
        subprocess.run(
            (*coverage_command, "json", "-q", data_option, f"--rcfile={config_file}", "-o", str(report_path)),
            cwd=directory,
            env=environment,
            check=True,
        )
        report = json.loads(report_path.read_text())
    return {file_name: file["missing_lines"] for file_name, file in report["files"].items()}


def _get_line_texts(directory: Path, file_name: str, line_numbers: Sequence[int]) -> Mapping[int, str]:
    lines = (directory / file_name).read_text().splitlines() if line_numbers else ()
    return {number: lines[number - 1].strip() for number in line_numbers}


def main() -> None:  # noqa: D103
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory_before", type=Path, help="A directory with the code before the change.")
    before = parser.parse_args().directory_before.resolve()
    after = Path.cwd()
    config_file = after / "pyproject.toml"

    with ThreadPoolExecutor() as executor:
        lines_before, lines_after = executor.map(lambda item: _get_lines_not_run(item, config_file), (before, after))
    if lines_after is None:
        sys.exit("The SF Civic tests fail.")
    if lines_before is None:
        # Don't fail, since this change could be the one that fixes the tests.
        print("::warning::Nothing to compare with, because the SF Civic tests already fail without this change.")
        return

    count_before, count_after = (sum(map(len, lines.values())) for lines in (lines_before, lines_after))
    print(f"Lines that the SF Civic tests don't run: {count_before} before, {count_after} now")
    if count_after <= count_before:
        return
    for file_name, line_numbers in lines_after.items():
        previous_line_numbers = lines_before.get(file_name, ())
        if len(line_numbers) <= len(previous_line_numbers):
            continue
        # Line numbers change, so find the lines by their text.
        remaining_texts = Counter(_get_line_texts(before, file_name, previous_line_numbers).values())
        for number, text in _get_line_texts(after, file_name, line_numbers).items():
            if remaining_texts[text] > 0:
                remaining_texts[text] -= 1
            else:
                print(f"{file_name}:{number}: {text}")
    sys.exit("Add a case to tests_ehat/sf_civic/cases/ that runs these lines. See CONTRIBUTING.md.")


if __name__ == "__main__":
    main()
