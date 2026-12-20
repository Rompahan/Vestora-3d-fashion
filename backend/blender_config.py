import os
import sys
import shutil
from pathlib import Path


def get_blender_executable() -> Path:
    """
    Resolve the Blender executable across platforms.

    Priority:
    1. BLENDER_EXECUTABLE environment variable.
    2. Default platform-specific installation.
    3. Blender available in system PATH.
    """

    custom_path = os.environ.get("BLENDER_EXECUTABLE")

    if custom_path:
        return Path(custom_path).expanduser()

    if sys.platform == "darwin":
        default_path = Path(
            "/Applications/Blender.app/Contents/MacOS/Blender"
        )

    elif sys.platform == "win32":
        default_path = Path(
            r"C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
        )

    else:
        default_path = Path("/usr/bin/blender")

    if default_path.is_file():
        return default_path

    system_blender = shutil.which("blender")

    if system_blender:
        return Path(system_blender)

    return default_path