# -*- coding: utf-8 -*-

"""
spike
~~~~~

Debugging and testing extension for discord.py.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import importlib
import inspect
import pathlib
from typing import TYPE_CHECKING, Literal, NamedTuple

from discord.ext import commands

from spike.plugins import *
from spike.root import *

if TYPE_CHECKING:
    from spike.types import Bot


__all__ = ("Component", "Spike", "Plugin", "UnhookedComponent", "component")

__title__ = "spike"
__author__ = "Lee"
__license__ = "MIT"
__copyright__ = "Copyright 2022-present Lee (Lee-matod)"
__version__ = "3.0.0a"


class VersionInfo(NamedTuple):
    major: int
    minor: int
    micro: int
    releaselevel: Literal["alpha", "beta", "candidate", "final"]
    serial: int


version_info = VersionInfo(major=3, minor=0, micro=0, releaselevel="alpha", serial=0)


def __create_extension() -> type[commands.Cog]:
    root = pathlib.Path(__file__).parent
    plugins_dir = root / "plugins"
    plugins: list[type[commands.Cog]] = []
    for pkg in plugins_dir.iterdir():
        if pkg.suffix != ".py":
            continue
        module = importlib.import_module(".".join((root.stem, "plugins", pkg.stem)))
        for _, cls in inspect.getmembers(
            module, lambda obj: inspect.isclass(obj) and issubclass(obj, Plugin) and not obj.__name__.startswith("_")
        ):
            plugins.append(cls)
    return type("Spike", tuple(plugins), {"__doc__": "Extension that aids with bot development."})


Spike = __create_extension()


async def setup(bot: Bot) -> None:
    await bot.add_cog(Spike(bot))
