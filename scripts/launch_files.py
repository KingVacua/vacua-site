"""Shared safe file reads and plain arguments for launch check scripts."""
from __future__ import annotations

import argparse
import os
import stat
from pathlib import Path

MAX_CONFIG_BYTES = 1_000_000


class ConfigFileError(Exception):
    """A plain config file refusal with no secret or full path."""


class BadArguments(Exception):
    """A plain command line argument refusal."""


class PlainArgumentParser(argparse.ArgumentParser):
    """Argument parser that never prints usage or raw argument values."""

    def error(self, message):
        raise BadArguments("bad arguments.")


def read_config(path: Path, label: str, allow_empty: bool = False) -> str:
    """Read one config file safely or raise a plain error naming its label."""
    try:
        absolute = Path(os.path.abspath(str(path)))
    except OSError:
        raise ConfigFileError("%s: could not be read" % label) from None
    for part in (absolute, *absolute.parents):
        try:
            if part.is_symlink():
                raise ConfigFileError("%s: path is a symlink" % label)
        except OSError:
            raise ConfigFileError("%s: could not be read" % label) from None
    try:
        info = absolute.lstat()
    except FileNotFoundError:
        raise ConfigFileError("%s: file is missing" % label) from None
    except OSError:
        raise ConfigFileError("%s: could not be read" % label) from None
    if not stat.S_ISREG(info.st_mode):
        raise ConfigFileError("%s: not a file" % label)
    if info.st_size == 0:
        if allow_empty:
            return ""
        raise ConfigFileError("%s: file is empty" % label)
    if info.st_size > MAX_CONFIG_BYTES:
        raise ConfigFileError("%s: file is too large" % label)
    try:
        with open(absolute, "rb") as handle:
            payload = handle.read(MAX_CONFIG_BYTES + 1)
    except OSError:
        raise ConfigFileError("%s: could not be read" % label) from None
    if len(payload) > MAX_CONFIG_BYTES:
        raise ConfigFileError("%s: file is too large" % label)
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigFileError("%s: could not be read" % label) from None
    if not text.strip() and not allow_empty:
        raise ConfigFileError("%s: file is empty" % label)
    return text
