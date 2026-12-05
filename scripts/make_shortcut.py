"""Create the J.A.R.V.I.S. icon and a "Jarvis" shortcut on the Desktop (Bureau) that opens the big window.

Run: .venv\Scripts\python.exe scripts\make_shortcut.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ICON = ROOT / "assets" / "jarvis.ico"


def draw_icon(size: int = 256) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c, s = size / 2, size / 256
    d.ellipse([4 * s, 4 * s, size - 4 * s, size - 4 * s], fill=(5, 11, 16, 255), outline=(14, 116, 144, 255),
              width=int(6 * s))
    for r, w, col in ((96, 14, (34, 211, 238, 200)), (66, 6, (34, 211, 238, 255))):
        for k in range(12):  # dashed ring
            a0 = k * 30 + 4
            d.arc([c - r * s, c - r * s, c + r * s, c + r * s], a0, a0 + 20, fill=col, width=int(w * s))
    d.ellipse([c - 34 * s, c - 34 * s, c + 34 * s, c + 34 * s], fill=(34, 211, 238, 90), outline=(186, 230, 253, 255),
              width=int(4 * s))
    d.ellipse([c - 14 * s, c - 14 * s, c + 14 * s, c + 14 * s], fill=(224, 250, 255, 255))
    return img


def main() -> None:
    ICON.parent.mkdir(exist_ok=True)
    draw_icon().save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    desktop = Path(shell.SpecialFolders("Desktop"))
    lnk = shell.CreateShortcut(str(desktop / "Jarvis.lnk"))
    lnk.TargetPath = str(ROOT / ".venv" / "Scripts" / "pythonw.exe")
    lnk.Arguments = "-m jarvis --show"
    lnk.WorkingDirectory = str(ROOT)
    lnk.IconLocation = f"{ICON},0"
    lnk.Description = "J.A.R.V.I.S. - open the window (chat by typing or voice)"
    lnk.Save()
    print(f"shortcut: {desktop / 'Jarvis.lnk'}")


if __name__ == "__main__":
    main()
