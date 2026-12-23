# -*- coding: utf-8 -*-

"""
spike.plugins.shell
~~~~~~~~~~~~~~~~~~~

Run shell commands.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, ClassVar

import discord

from spike import root
from spike.interpreters import Process
from spike.paginators import StreamedPaginator
from spike.tasks import TaskInterface

if TYPE_CHECKING:
    from spike.types import Context, Interaction


class ProcessTaskInterface(TaskInterface):
    if TYPE_CHECKING:
        task: Process  # type: ignore

    def __init__(self, task: Process, *, owner: int) -> None:
        super().__init__(task, StreamedPaginator("```" + Process.hljs), owner=owner)

    async def on_submit(self, interaction: Interaction, value: str) -> None:
        self.paginator.add_line(Process.ps1 + value, empty=True)
        await super().on_submit(interaction, value)

    async def on_close(self) -> None:
        code = await self.task.wait_until_complete()
        self.paginator.add_line(f"\nReturn code: {code}", empty=True)
        return await super().on_close()


class ShellPlugin(root.Plugin):
    """Run shell commands and interactive sessions."""

    if sys.platform == "win32":
        SHELL_ALIASES: ClassVar[tuple[str, ...]] = ("cmd", "ps")
    else:
        SHELL_ALIASES: ClassVar[tuple[str, ...]] = (Process.hljs,)

    SESSION_MARKERS: ClassVar[tuple[str, ...]] = SHELL_ALIASES

    @root.component("shell", parent="spike", aliases=("sh", *SHELL_ALIASES))
    async def root_shell(self, ctx: Context, *, script: str):
        """Run a shell script. Invoke by the shell alias for an interactive session.

        Reply to the output message to send input to an interactive session.

        Parameters
        ----------
        script: :class:`str`
            The script to execute.
        """
        if ctx.invoked_with in ShellPlugin.SESSION_MARKERS:
            proc = await Process.create_session(loop=self.bot.loop)
            await proc.write(script)
        else:
            proc = await Process.invoke((script,), loop=self.bot.loop)

        interface = ProcessTaskInterface(proc, owner=ctx.author.id)
        interface.paginator.add_line(Process.ps1 + script, empty=True)
        await interface.send_to(ctx)

        reply_task = self.bot.loop.create_task(self._reply_watchdog(ctx, interface))
        try:
            async for line in proc:
                if self.bot.http.token:
                    line = line.replace(self.bot.http.token, "[token]")
                await interface.add_line(line)
        finally:
            await proc.cancel(kill_after=1)
            reply_task.cancel()

    async def _reply_watchdog(self, ctx: Context, interface: ProcessTaskInterface, /) -> None:
        def check(msg: discord.Message) -> bool:
            return (
                msg.reference is not None
                and interface.message is not None
                and msg.reference.message_id == interface.message.id
                and msg.author == ctx.author
            )

        proc = interface.task
        while proc.is_alive():
            message: discord.Message = await self.bot.wait_for("message", check=check)
            await proc.write(message.content)
            await interface.add_line(Process.ps1 + message.content, empty=True)
