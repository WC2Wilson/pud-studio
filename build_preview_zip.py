"""Build and verify the portable Windows distribution from a tested EXE."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile, ZIP_DEFLATED
import struct

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "preview-dist"
EXE = DIST / "PUDStudio.exe"
ARCHIVE = DIST / "PUDStudio-v0.42.0-preview-Windows-x86.zip"

def digest(data):
    return sha256(data).hexdigest()

def main():
    exe = EXE.read_bytes()
    pe = struct.unpack_from("<I", exe, 0x3c)[0]
    if exe[:2] != b"MZ" or exe[pe:pe+4] != b"PE\0\0" or struct.unpack_from("<H", exe, pe+4)[0] != 0x14c:
        raise ValueError("Expected a Windows x86 executable")
    files = {
        "PUDStudio.exe": exe,
        "README.txt": (ROOT / "README.txt").read_bytes(),
        "README.md": (ROOT / "README.md").read_bytes(),
        "CHANGELOG_0_42.txt": (ROOT / "CHANGELOG_0_42.txt").read_bytes(),
        "NOTICE.txt": (ROOT / "NOTICE.txt").read_bytes(),
        "START_HERE.txt": (
            "PUD Studio 0.42 Development Preview - Portable Windows x86\r\n"
            "Extract ALL files into a writable folder. Double-click PUDStudio.exe.\r\n"
            "No Python installation is required. Press F1 for offline help.\r\n"
            "For HD graphics, configure your installed Warcraft II Remastered x86 game folder.\r\n"
            "Keep the Help folder beside the executable. Game artwork is not bundled.\r\n"
        ).encode("utf-8"),
        "Launch PUD Studio.bat": b'@echo off\r\nstart "" "%~dp0PUDStudio.exe"\r\n',
    }
    for path in sorted((ROOT / "Help").rglob("*")):
        if path.is_file():
            files[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    if "Help/PUD_Studio_Help.html" not in files:
        raise FileNotFoundError("Offline help is missing")
    files["SHA256SUMS.txt"] = "".join(
        f"{digest(data)}  {name}\n" for name, data in sorted(files.items())
    ).encode("utf-8")
    with ZipFile(ARCHIVE, "w", ZIP_DEFLATED, compresslevel=6) as z:
        for name, data in files.items():
            z.writestr(name, data)
    with ZipFile(ARCHIVE) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == set(files)
        for name, data in files.items():
            assert digest(z.read(name)) == digest(data)
    checksum = digest(ARCHIVE.read_bytes())
    ARCHIVE.with_suffix(".zip.sha256").write_text(f"{checksum}  {ARCHIVE.name}\n", encoding="ascii")
    print(f"Verified {len(files)} entries: {ARCHIVE} ({ARCHIVE.stat().st_size} bytes)")
    print(f"SHA256: {checksum}")

if __name__ == "__main__":
    main()
