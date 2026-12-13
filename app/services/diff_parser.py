import re
from typing import List, Dict, Optional, Set
from unidiff import PatchSet, PatchedFile, Hunk
from app.config import settings


class FileDiffContext:
    """Encapsulates diff details for a single modified file."""

    def __init__(self, patched_file: PatchedFile):
        self.patched_file = patched_file
        self.path = patched_file.path
        self.is_added = patched_file.is_added_file
        self.is_deleted = patched_file.is_removed_file
        self.is_modified = patched_file.is_modified_file
        self.added_line_numbers: Set[int] = set()
        self.hunks_data: List[Dict] = []
        self._extract_line_mappings()

    def _extract_line_mappings(self):
        """Record all target (new) line numbers that were added or modified in the diff."""
        for hunk in self.patched_file:
            hunk_added = []
            hunk_lines = []
            for line in hunk:
                # line.line_type: '+' for added, '-' for removed, ' ' for context
                hunk_lines.append(f"{line.line_type} {line.value.rstrip()}")
                if line.is_added and line.target_line_no is not None:
                    self.added_line_numbers.add(line.target_line_no)
                    hunk_added.append(line.target_line_no)

            self.hunks_data.append(
                {
                    "source_start": hunk.source_start,
                    "target_start": hunk.target_start,
                    "target_length": hunk.target_length,
                    "added_lines": hunk_added,
                    "diff_text": "\n".join(hunk_lines),
                }
            )

    def is_line_in_diff(self, line_number: int) -> bool:
        """Check if line_number exists in the target file's modified/added lines."""
        if line_number in self.added_line_numbers:
            return True
        # Also allow lines inside any hunk's target range
        for hunk in self.patched_file:
            start = hunk.target_start
            end = hunk.target_start + hunk.target_length
            if start <= line_number <= end:
                return True
        return False

    def get_closest_diff_line(self, desired_line: int) -> int:
        """If LLM suggested a line near the change, snap it to the closest valid diff line."""
        if not self.added_line_numbers:
            for hunk in self.patched_file:
                return hunk.target_start
            return desired_line

        # Find line with minimum absolute difference
        return min(self.added_line_numbers, key=lambda x: abs(x - desired_line))

    def get_annotated_diff(self) -> str:
        """Format the file diff with line numbers for LLM consumption."""
        formatted_hunks = []
        for hunk in self.patched_file:
            formatted_hunks.append(
                f"@@ -{hunk.source_start},{hunk.source_length} +{hunk.target_start},{hunk.target_length} @@"
            )
            for line in hunk:
                line_no = (
                    f"[{line.target_line_no:4d}] "
                    if line.target_line_no
                    else "       "
                )
                formatted_hunks.append(f"{line_no}{line.line_type} {line.value.rstrip()}")
        return "\n".join(formatted_hunks)


class DiffParser:
    """Parses raw unified diff strings, filters out unwanted files, and structures chunks."""

    @staticmethod
    def should_ignore_file(file_path: str) -> bool:
        """Determine if a file should be skipped from AI review."""
        path_lower = file_path.lower()

        # Check path prefixes / directories
        for ignored_path in settings.IGNORED_PATHS:
            if ignored_path in path_lower:
                return True

        # Check file extensions
        for ext in settings.IGNORED_EXTENSIONS:
            if path_lower.endswith(ext):
                return True

        return False

    @classmethod
    def parse_diff(cls, raw_diff: str) -> List[FileDiffContext]:
        """Parse raw unified git diff into a list of FileDiffContext objects."""
        if not raw_diff or not raw_diff.strip():
            return []

        try:
            patch_set = PatchSet.from_string(raw_diff)
        except Exception:
            try:
                clean_diff = raw_diff.replace("\r\n", "\n")
                if not clean_diff.endswith("\n"):
                    clean_diff += "\n"
                patch_set = PatchSet.from_string(clean_diff)
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"Failed to parse git diff: {e}")
                return []

        parsed_files: List[FileDiffContext] = []
        for patched_file in patch_set:
            file_path = patched_file.path

            # Skip deleted files or files matching ignore rules
            if patched_file.is_removed_file:
                continue

            if cls.should_ignore_file(file_path):
                continue

            # Skip if there are no hunks
            if len(patched_file) == 0:
                continue

            parsed_files.append(FileDiffContext(patched_file))

        return parsed_files
