import sys
from pathlib import Path


def release_self_test() -> int:
    """Fast, non-GUI verification used by the Windows release builder."""
    try:
        import tkinter  # noqa: F401
        import secrets
        assert 0 <= secrets.randbelow(2**31) < 2**31
        from PIL import Image, ImageTk  # noqa: F401
        from pudstudio.pud_studio import ASSET_DIR, DEFAULT_DIR

        required = (
            ASSET_DIR / "unit_names.json",
            ASSET_DIR / "unit_sprite_index.json",
            DEFAULT_DIR / "blank_template.pud",
        )
        missing = [str(path) for path in required if not Path(path).is_file()]
        return 2 if missing else 0
    except Exception:
        return 3


if __name__ == "__main__" and "--release-self-test" in sys.argv:
    raise SystemExit(release_self_test())

if __name__ == "__main__" and "--release-gui-test" in sys.argv:
    from pudstudio.release_gui_test import run
    raise SystemExit(run())

from pudstudio.pud_studio import main

if __name__ == "__main__":
    main()
