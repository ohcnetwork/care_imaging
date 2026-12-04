#!/usr/bin/env python3
"""Fail early when the official python-magic native runtime is unavailable."""

import ctypes.util
import json


def main():
    library = ctypes.util.find_library("magic")
    if not library:
        raise RuntimeError(
            "Native libmagic is required; install libmagic1 on Debian/Ubuntu"
        )
    import magic

    detected = magic.from_buffer(
        b"%PDF-1.7\n% synthetic native runtime check\n", mime=True
    )
    if detected != "application/pdf":
        raise RuntimeError("Native MIME detection did not identify the synthetic PDF")
    print(json.dumps({"native_libmagic": library, "synthetic_mime": detected}))


if __name__ == "__main__":
    main()
