# -*- coding: utf-8 -*-

"""
spike.plugins.entrypoint
~~~~~~~~~~~~~~~~~~~~~~~~

Root command of the extension.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import math
import os
import sys
import time
from importlib import metadata as import_meta
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

from spike import root

try:
    import psutil  # type: ignore
except ImportError:
    psutil = None

if TYPE_CHECKING:
    from spike.types import Bot, Context


def _as_readable(percent: float, bytes_size: int) -> str:
    if bytes_size == 0:
        return "0B"
    units = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")
    power = math.floor(math.log(abs(bytes_size), 1024))
    return f"{round(bytes_size / (1024 ** power), 2)} {units[power]} ({percent:.2f}%)"


class RootPlugin(root.Plugin):
    """Show extension, runtime, and bot status."""

    def __init__(self, bot: Bot) -> None:
        super().__init__(bot)
        self.load_time: int = int(time.time())

    @root.component("spike", aliases=("spk",), ignore_extra=False, invoke_without_command=True)
    async def root_(self, ctx: Context):
        """Display extension, runtime, process, and bot status."""
        version = sys.version.replace("\n", "")
        load_time = f"<t:{self.load_time}:R>"

        try:
            discord_version = import_meta.version("discord.py")
        except import_meta.PackageNotFoundError:
            discord_version = discord.__version__

        try:
            spike_version = import_meta.version("dpy-spike")
        except import_meta.PackageNotFoundError:
            import spike

            spike_version = spike.__version__

        brief = [f"spike {spike_version} was loaded {load_time} with a total of {len(self.bot.commands)} command(s).", ""]
        if psutil is not None:
            process = psutil.Process()
            with process.oneshot():
                process.cpu_percent()
                brief.append(
                    f"Process `{process.name()}` started <t:{round(process.create_time())}:R> "
                    f"on `Python {version}` with discord.py v{discord_version}."
                )
                brief.append(
                    f"Running on PID {process.pid} with {process.num_threads()} thread(s) "
                    f"on a `{sys.platform}` machine."
                )
                brief.append("")

                cpu_percent = process.cpu_percent()
                cpu_count = psutil.cpu_count()
                mem = process.memory_full_info()

                physical = _as_readable(process.memory_percent(), mem.rss)
                virtual = _as_readable(process.memory_percent("vms"), mem.vms)
                unique = _as_readable(process.memory_percent("uss"), mem.uss)
                brief.append(
                    f"Using {cpu_percent:.2f}% of total CPU power with {cpu_count or 'unknown'} "
                    f"logical {cpu_count or 2} CPU(s), {physical} of physical memory and "
                    f"{virtual} of virtual memory, {unique} of which is unique to this process."
                )
            brief.append("")
        else:
            brief.append(
                f"Process `{os.getpid()}` is running `Python {version}` on a "
                f"`{sys.platform}` machine with discord.py v{discord_version}."
            )
            brief.append("")

        if isinstance(self.bot, commands.AutoShardedBot):
            bot_summary = (
                f"This bot is automatically sharded with {len(self.bot.shards)} out of {self.bot.shard_count}, "
            )
        elif self.bot.shard_count:
            bot_summary = f"This bot is manually sharded with shard {self.bot.shard_id} of {self.bot.shard_count}, "
        else:
            bot_summary = f"This bot is not sharded, "
        brief.append(
            bot_summary + f"and can see {len(self.bot.guilds)} guild(s) and {len(self.bot.users)} user(s). "
            f"Average websocket latency is {round(self.bot.latency, 2) * 1000}ms."
        )
        translator = {True: "enabled", False: "disabled", None: "unknown"}
        intent_info: list[str] = []
        for intent in ("Members", "Message_content", "Presences"):
            is_enabled = getattr(self.bot.intents, intent.lower(), None)
            intent_info.append(f"{intent.replace('_', ' ')} intent is {translator[is_enabled]}")
        brief.append(". ".join(intent_info) + ".")
        return "\n".join(brief)
