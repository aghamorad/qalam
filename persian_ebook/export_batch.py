"""Stage one conversion beside its destination; never replace reviewed user files."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import tempfile


class ExportBatch:
    def __init__(self, targets: list[Path]):
        if not targets or any(p.parent != targets[0].parent for p in targets):
            raise ValueError("An export needs a single destination folder.")
        self.targets = targets
        for path in targets:
            if os.path.lexists(path):
                raise FileExistsError(f"Output already exists: {path.name}. Choose a new name or folder.")
        self.parent = targets[0].parent
        self.parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='.qalam-export-', dir=self.parent)
        self.root = Path(self.temp.name)

    def staged(self, path: Path) -> Path:
        return self.root / path.name

    def close(self):
        self.temp.cleanup()

    def publish(self):
        # Darwin's RENAME_EXCL works for files *and folders* without exposing a
        # partially copied book or overwriting a file created since preflight.
        lib = ctypes.CDLL(None, use_errno=True)
        move = lib.renamex_np
        move.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        move.restype = ctypes.c_int
        published = []
        try:
            for dst in self.targets:
                src = self.staged(dst)
                st = src.lstat()
                if not src.is_dir() and not st.st_size:
                    raise ValueError(f"Writer produced an empty file: {dst.name}")
                if move(os.fsencode(src), os.fsencode(dst), 4) != 0:  # RENAME_EXCL
                    err = ctypes.get_errno()
                    raise OSError(err, os.strerror(err), dst.name)
                published.append((dst, src, (st.st_dev, st.st_ino)))
        except BaseException:
            for dst, src, identity in reversed(published):
                try:
                    st = dst.lstat()
                    if (st.st_dev, st.st_ino) == identity:
                        # Keep an intervening replacement at the user's destination.
                        os.rename(dst, src)
                except OSError:
                    pass
            raise
