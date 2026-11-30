from pathlib import Path
import re


def icon_path(root, package):
    if package and re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*", package):
        return Path(root) / "data" / "app_icons" / f"{package}.png"
    return None
