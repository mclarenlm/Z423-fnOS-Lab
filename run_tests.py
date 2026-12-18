"""Run the four isolated simulations using only Python's standard library."""
from pathlib import Path
import os
import runpy
import subprocess
import sys

LAB = Path(__file__).resolve().parent / "lab"
TESTS = ("test_z423_ups.py", "test_casefan.py", "test_led.py", "test_power.py")


def windows_file_io():
    # Small single-threaded simulations use regular temporary files only.
    def at_offset(func, fd, value, offset):
        pos = os.lseek(fd, 0, os.SEEK_CUR)
        try:
            os.lseek(fd, offset, os.SEEK_SET)
            return func(fd, value)
        finally:
            os.lseek(fd, pos, os.SEEK_SET)
    os.pread = lambda fd, n, off: at_offset(os.read, fd, n, off)
    os.pwrite = lambda fd, b, off: at_offset(os.write, fd, b, off)


def audit(event, args):
    if event in ("subprocess.Popen", "os.system", "os.exec", "socket.connect"):
        raise RuntimeError("External commands and network access are disabled")
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).as_posix()
        if path.startswith(("/sys/", "/proc/", "/run/z423-", "/var/lib/z423-")):
            raise RuntimeError("Host hardware and service paths are disabled")


if __name__ == "__main__":
    if sys.version_info < (3, 11) or not __debug__:
        raise SystemExit("Use Python 3.11+ without -O")
    if len(sys.argv) == 1:
        for test in TESTS:
            print(f"\n--- {test} ---", flush=True)
            subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), test],
                           check=True)
        print("\nAll four simulation suites passed.")
    elif len(sys.argv) == 2 and sys.argv[1] in TESTS:
        test = sys.argv[1]
        sys.argv[:] = [str(LAB / test)]
        if os.name == "nt":
            windows_file_io()
        sys.addaudithook(audit)
        runpy.run_path(str(LAB / test), run_name="__main__")
    else:
        raise SystemExit("Run python -B run_tests.py")
