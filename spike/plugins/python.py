# -*- coding: utf-8 -*-

"""
spike.plugins.python
~~~~~~~~~~~~~~~~~~~~

Execute Python code.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import contextlib
import sys
from typing import TYPE_CHECKING, Any, Callable, Literal

import discord

from spike import root
from spike.handlers import ExceptionProfiler, FilteredStream, LiveDispatcher
from spike.interpreters import PythonExecutor
from spike.paginators import PaginatorInterface, StreamedPaginator, WrappedPaginator
from spike.tasks import TaskInterface
from spike.utils import clean_code, exception_emoji

if TYPE_CHECKING:
    from spike.types import Bot, Context


class PaginatedStream(FilteredStream):
    def __init__(
        self, stream: Literal["stdout", "stderr"], callback: Callable[[str], Any], executor: PythonExecutor
    ) -> None:
        self._submit: Callable[[str], Any] = callback
        super().__init__(getattr(sys, stream), self.callback, filename=executor.filename, function=executor.funcname)
        self.paginator: StreamedPaginator = StreamedPaginator("", "")
        self._name: Literal["stdout", "stderr"] = stream

    def callback(self, content: str) -> None:
        self.paginator.add_line(content)
        if not self.paginator.pages:
            return
        self._submit(f"[{self._name}] > {self.paginator.pages[0].strip(self.paginator.linesep)}")
        self.paginator.clear()

    async def drain(self, interface: TaskInterface, /, *, token: str | None) -> None:
        # TODO: make the stream stay in the same line rather than having to add a new line, so we can
        # send results in between unbuffered print lines, without changing the expected look
        if not self.paginator._buffer:
            return
        self.paginator.add_line(empty=True)
        content = self.paginator.pages[0].strip(self.paginator.linesep)
        if token:
            content = content.replace(token, "[token]")
        await interface.add_line(f"[{self._name}] > {content}", keep_up=True)
        self.paginator.clear()
        self.paginator._buffer.clear()


class PythonPlugin(root.Plugin):
    """Evaluate Python code and stream its output."""

    def __init__(self, bot: Bot) -> None:
        super().__init__(bot)
        self.last_value: Any = None

    @root.component("python", parent="spike", aliases=("py",))
    async def root_python(self, ctx: Context, *, code: str | None = None):
        """Evaluate Python code or attached `.py` files.

        Parameters
        ----------
        code: Optional[:class:`str`]
            Code to evaluate. Omit it to run attached `.py` files.
        """
        if TYPE_CHECKING:
            assert ctx.command

        if code is None:
            python_files = [a for a in ctx.message.attachments if a.filename.endswith(".py")]
            if not python_files:
                yield "No Python files attached."
                return

            for attachment in python_files:
                try:
                    file_content = (await attachment.read()).decode()
                except (discord.HTTPException, UnicodeDecodeError) as exc:
                    yield f"Unable to read file `{attachment.filename}`: {exc}"
                else:
                    yield f"Evaluating `{attachment.filename}`..."
                    await ctx.command(ctx, code=file_content)
            return

        scope: dict[str, Any] = {"bot": self.bot, "ctx": ctx}
        if self.last_value is not None:
            scope["_"] = self.last_value
        code = clean_code(code)

        # add some sort of unique identifier to ensure we only capture stdout/stderr for this session
        # and not some other that may be running in parallel
        executor = PythonExecutor(code, scope, funcname=f"_executor_{ctx.message.id}")
        interface = TaskInterface(executor, WrappedPaginator("```py"), owner=ctx.author)
        dispatcher: LiveDispatcher[str] = LiveDispatcher(lambda content: self.send_interface(interface, ctx, content))
        async with dispatcher:
            # TODO: join these two streams together
            outstream = PaginatedStream("stdout", dispatcher.submit, executor)
            errstream = PaginatedStream("stderr", dispatcher.submit, executor)
            with (
                ExceptionProfiler() as consumer,
                contextlib.redirect_stdout(outstream),
                contextlib.redirect_stderr(errstream),
            ):
                async for result in executor:
                    self.last_value = result
                    # drain before sending out new values
                    await outstream.drain(interface, token=self.bot.http.token)
                    await errstream.drain(interface, token=self.bot.http.token)
                    if result is None:
                        continue
                    await self.send_interface(interface, ctx, repr(result))

            # just in case no results were yielded, but we still printed something out
            await outstream.drain(interface, token=self.bot.http.token)
            await errstream.drain(interface, token=self.bot.http.token)

            _, exc, _ = consumer.exception or (None, None, None)
            yield discord.PartialEmoji.from_str(exception_emoji(exc))

    async def send_interface(self, interface: PaginatorInterface, dest: discord.abc.Messageable, content: str) -> None:
        if self.bot.http.token:
            content = content.replace(self.bot.http.token, "[token]")
        if interface.message is None:
            interface.paginator.add_line(content)
            await interface.send_to(dest, keep_up=True)
        else:
            await interface.add_line(content, keep_up=True)
