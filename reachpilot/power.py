"""On battery a laptop slows down so much that a search takes several times as long. The user should know why."""

from pathlib import Path

SUPPLIES = Path("/sys/class/power_supply")  # Linux; other systems simply get no hint
HINT = "Dein Laptop läuft auf Akku. Mit Netzteil arbeitet die lokale KI deutlich schneller."


def on_battery(folder: Path = SUPPLIES) -> bool:
    def read(file: Path) -> str:
        try:
            return file.read_text().strip()
        except OSError:
            return ""

    batteries = [d for d in folder.glob("*") if read(d / "type") == "Battery" and read(d / "scope") != "Device"]  # a mouse has one too
    return any(read(d / "status") == "Discharging" for d in batteries)
