#!/usr/bin/env python3
"""Install and verify the PDF dependencies for D3 extraction."""

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


POPPLER_COMMANDS = ("pdftotext", "pdfinfo", "pdftoppm")
SCRIPT = Path(__file__).resolve()
REQUIREMENTS = SCRIPT.parents[1] / "requirements-pdf.txt"


def pdf_bin():
    if sys.prefix != sys.base_prefix:
        return Path(sys.executable).parent
    return Path.home() / ".local" / "bin"


def check_pdf_tools():
    report = {"python": sys.executable, "pypdf": None, "poppler": {}}
    issues = []
    try:
        from pypdf import __version__
    except (ImportError, OSError) as error:
        issues.append(f"Cannot import pypdf in {sys.executable} ({error}).")
    else:
        report["pypdf"] = __version__

    path = os.pathsep.join((str(pdf_bin()), os.environ.get("PATH", os.defpath)))
    for command in POPPLER_COMMANDS:
        executable = shutil.which(command, path=path)
        if executable is None:
            issues.append(f"{command} is missing.")
            continue
        try:
            result = subprocess.run(
                [executable, "-v"], capture_output=True, text=True, errors="replace", timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            issues.append(f"Cannot run {executable} ({error}).")
            continue
        banner = (result.stderr + result.stdout).strip()
        if result.returncode != 0:
            detail = banner.splitlines()[0] if banner else "no diagnostic output"
            issues.append(f"{executable} exited {result.returncode} ({detail}).")
        elif "poppler" not in banner.lower():
            issues.append(f"{executable} did not report a Poppler version.")
        else:
            report["poppler"][command] = {"path": executable, "version": banner.splitlines()[0]}
    return report, issues


def require_pdf_tools():
    report, issues = check_pdf_tools()
    if issues:
        command = shlex.join((sys.executable, str(SCRIPT)))
        details = "\n".join(f"- {issue}" for issue in issues)
        raise ValueError(f"D3 PDF preflight failed.\n{details}\nRun the PDF installer.\n  {command}")
    return report


def expose_poppler(source):
    for command in POPPLER_COMMANDS:
        if not shutil.which(command, path=str(source)):
            raise ValueError(f"Cannot find {command} in {source}.")
    destination = pdf_bin()
    destination.mkdir(parents=True, exist_ok=True)
    for command in POPPLER_COMMANDS:
        try:
            (destination / command).symlink_to(source / command)
        except FileExistsError:
            continue


def install_poppler():
    if sys.platform == "darwin":
        # The Codex runtime may ship the full suite without exposing every command on PATH.
        bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/poppler/bin"
        if all(shutil.which(command, path=str(bundled)) for command in POPPLER_COMMANDS):
            expose_poppler(bundled)
            return

        path = os.pathsep.join((os.environ.get("PATH", os.defpath), "/opt/homebrew/bin", "/usr/local/bin"))
        brew = shutil.which("brew", path=path)
        if brew is None:
            raise ValueError("Install Homebrew or make an existing Poppler installation available on PATH, then rerun.")
        subprocess.run([brew, "install", "poppler"], check=True)
        prefix = subprocess.check_output([brew, "--prefix", "poppler"], text=True).strip()
        expose_poppler(Path(prefix) / "bin")
        return

    apt = shutil.which("apt-get")
    if sys.platform.startswith("linux") and apt:
        command = [apt, "install", "-y", "poppler-utils"]
        if os.geteuid() != 0:
            sudo = shutil.which("sudo")
            if sudo is None:
                raise ValueError("Ask the administrator to run apt-get install -y poppler-utils, then rerun.")
            command.insert(0, sudo)
        subprocess.run(command, check=True)
        return

    raise ValueError("Install Poppler utilities with the host package manager and put them on PATH, then rerun.")


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    report, _ = check_pdf_tools()
    try:
        if len(report["poppler"]) < len(POPPLER_COMMANDS):
            install_poppler()
        if report["pypdf"] is None:
            subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)], check=True)
        require_pdf_tools()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"PDF setup failed. {error}", file=sys.stderr)
        return 2
    print("PDF dependencies are ready. Run doctor --pdf with this Python.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
