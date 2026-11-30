from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image

from modules.app_icons import icon_path
from modules.oneui_controller import bounds, nodes, unique


@lru_cache(maxsize=1)
def icon_mask():
    mask = Image.new("L", (104, 104))
    mask.putdata([255 if abs((x - 51.5) / 52) ** 3.1 + abs((y - 51.5) / 52) ** 3.1 <= 1 else 0
                  for y in range(104) for x in range(104)])
    return mask.resize((26, 26), Image.Resampling.LANCZOS)


def icon_crop(image, cell, in_folder):
    left, top, right, bottom = cell
    height = bottom - top
    size = round(min(height * .676, (right - left) * .90))
    left_edge = round((left + right - size) / 2)
    top_edge = top + round(height * (.04 if in_folder else .07))
    if size < 12 or left_edge < 0 or top_edge < 0 or (
        left_edge + size > image.width or top_edge + size > image.height
    ):
        return None
    result = image.crop((left_edge, top_edge, left_edge + size, top_edge + size))
    result = result.resize((26, 26), Image.Resampling.LANCZOS).convert("RGBA")
    # Suppress the wallpaper in the rounded corners of One UI icons.
    result.putalpha(icon_mask())
    return result


def build_icon_cache(root, inventory, drawer_grid):
    evidence = Path(inventory["evidence"])
    folder_indexes = defaultdict(list)
    for folder in inventory["folders"]:
        folder_indexes[(folder["drawer_page"], folder["name"])].append(folder["position"])
    sources = defaultdict(list)
    for app in inventory["apps"]:
        path = icon_path(root, app.get("package_name"))
        if not path:
            continue
        page = app["drawer_page"]
        folder = app["folder"]
        if folder:
            indexes = folder_indexes[(page, folder)]
            if len(indexes) != 1:
                continue
            name = f"drawer-{page:02d}-folder-{indexes[0]:02d}-{app['folder_page']:02d}"
        else:
            name = f"drawer-{page:02d}"
        sources[(name, bool(folder))].append((app, path))

    count = 0
    for (name, in_folder), entries in sources.items():
        xml = evidence / f"{name}.xml"
        png = evidence / f"{name}.png"
        if not xml.is_file() or not png.is_file():
            continue
        try:
            tree = ET.parse(xml).getroot()
            grid = unique(tree, "open_folder_cell_layout") if in_folder else drawer_grid(tree)
            cells = nodes(grid, "icon_container")
            with Image.open(png) as screenshot:
                for app, path in entries:
                    index = app["position"] - 1
                    if not 0 <= index < len(cells):
                        continue
                    cell = cells[index]
                    if unique(cell, "icon").get("text") != app["name"]:
                        continue
                    cropped = icon_crop(screenshot, bounds(cell), in_folder)
                    if cropped:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        temporary = path.with_suffix(".tmp")
                        cropped.save(temporary, format="PNG")
                        temporary.replace(path)
                        count += 1
        except (OSError, RuntimeError, ET.ParseError):
            continue
    return count
