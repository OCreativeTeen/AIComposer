from contextlib import contextmanager
import os
import time


@contextmanager
def lock_list(path):
    """Serialize list changes across GUI and CLI processes."""
    with open(os.path.realpath(path) + ".lock", "a+b") as lock:
        if os.name == "nt":
            import msvcrt

            deadline = time.monotonic() + 10
            while True:
                lock.seek(0)
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def find_story_row(rows, *, pid="", row_id="", url=""):
    """Match a unique story by PID, row ID, or legacy source URL.

    A pid matches the story's current project or any project in its ``projects`` list.
    When an older copied row also has that pid, the story row (id == story_id) wins.
    """
    for key, expected in (("pid", pid), ("id", row_id), ("url", url)):
        if not expected:
            continue
        matches = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            if key == "pid":
                from utility.story_projects import row_owns_pid

                if row_owns_pid(row, expected):
                    matches.append(row)
                continue
            if str(row.get(key) or "").strip() == expected:
                matches.append(row)
        if key == "pid":
            from utility.story_projects import _canonical

            story_rows = [row for row in matches if _canonical(row)]
            if len(story_rows) == 1:
                return story_rows[0]
        return matches[0] if len(matches) == 1 else None
    return None
