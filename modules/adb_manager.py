import os
from pathlib import Path
import shutil
import subprocess


def sdk_tool(name, directory):
    sdk_roots = [
        os.environ.get("ANDROID_HOME"),
        os.environ.get("ANDROID_SDK_ROOT"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk",
    ]
    for root in filter(None, sdk_roots):
        for executable in (name + ".exe", name):
            for path in sorted(Path(root).glob(f"{directory}/{executable}"), reverse=True):
                if path.is_file():
                    return str(path)
    path = shutil.which(name)
    if path:
        return path
    raise RuntimeError(f"找不到 Android SDK 工具 {name}")


class ADB:
    def __init__(self, serial=None):
        self.path = sdk_tool("adb", "platform-tools")
        devices = self.run("devices", "-l").decode().splitlines()
        usb = [line.split()[0] for line in devices
               if len(line.split()) >= 2 and line.split()[1] == "device"
               and ":" not in line.split()[0] and not line.startswith("emulator-")]
        if serial is None and len(usb) == 1:
            serial = usb[0]
        if serial not in usb:
            raise RuntimeError("需要一台已授權的 USB ADB 裝置，多台裝置請指定 --serial")
        self.serial = serial

    def run(self, *args, timeout=25):
        return subprocess.run([self.path, *args], capture_output=True, check=True,
                              timeout=timeout).stdout

    def device(self, *args, timeout=25):
        return self.run("-s", self.serial, *args, timeout=timeout)

    def shell(self, *args):
        return self.device("shell", *args).decode("utf-8", errors="replace").strip()
