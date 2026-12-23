# -*- coding: utf-8 -*-

"""
spike.handlers
~~~~~~~~~~~~~~

Dispatch, filter, and profile command output.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import asyncio
import inspect
import io
import sys
from typing import TYPE_CHECKING, Any, Callable, Final, Literal, TextIO, Unpack

from discord import utils
from discord.ext import commands

from spike.utils import clean_code, codeblock_wrapper

if TYPE_CHECKING:
    from types import FrameType, TracebackType

    from typing_extensions import Self

    from spike.types import Context, Coro

    type ExceptionArguments = tuple[type[Exception] | None, Exception | None, TracebackType | None]
    type TraceFunction = Callable[
        [FrameType, Literal["call", "line", "return", "exception", "opcode"], Any], TraceFunction
    ]

__all__ = ("CodeblockConverter", "ExceptionProfiler", "FilteredStream", "LiveDispatcher")


class LiveDispatcher[T]:
    """Dispatch queued items to an asynchronous receiver.

    Parameters
    ----------
    receiver: Callable[[T], Coroutine[Any, Any, Any]]
        The asynchronous callable that receives submitted items.
    loop: Optional[:class:`asyncio.AbstractEventLoop`]
        Event loop used to run the dispatcher.
    """

    _STOP: Final[object] = object()

    def __init__(self, receiver: Callable[[T], Coro[Any]], *, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self.loop: asyncio.AbstractEventLoop = loop or asyncio.get_event_loop()
        self._receiver: Callable[[T], Any] = receiver
        self._task: asyncio.Task[None] | None = None
        self._stream: asyncio.Queue[T] = asyncio.Queue()

    async def __aenter__(self) -> Self:
        if self._task is not None:
            self._task.cancel()
        self._task = self.loop.create_task(self._watchdog())
        return self

    async def __aexit__(self, *_: Any) -> bool:
        if self._task is not None:
            self._stream.put_nowait(self._STOP)  # type: ignore
            await self._task
        self._task = None
        return False

    def wait(self) -> Coro[None]:
        """Wait until every submitted item has been processed.

        Returns
        -------
        Coroutine[None]
            A coroutine that completes after the queue is drained.
        """
        return self._stream.join()

    def submit(self, item: T, /) -> None:
        """Queue an item for delivery.

        Parameters
        ----------
        item: T
            The item to submit.
        """
        self._stream.put_nowait(item)

    async def _watchdog(self) -> None:
        while True:
            try:
                item = await self._stream.get()
                if item is self._STOP:
                    return
                await self._receiver(item)
            finally:
                self._stream.task_done()


class FilteredStream(io.StringIO):
    """Filter stack output before writing it to an in-memory stream.

    Parameters
    ----------
    origin: Optional[TextIO]
        Fallback stream for frames that do not match the filters.
    callback: Optional[Callable[[str], Any]]
        Optional callback invoked for matching output.
    **stack_filters: :class:`typing.Any`
        Keyword filters applied to the caller stack.
    """

    def __init__(
        self, origin: TextIO | None, callback: Callable[[str], Any] | None = None, /, **stack_filters: Any
    ) -> None:
        super().__init__()
        self.origin = origin
        self.callback = callback
        self._filters: dict[str, Any] = stack_filters

    def write(self, s: str) -> int:
        """Write text when its call frame matches the configured filters.

        Parameters
        ----------
        s: :class:`str`
            The text to write.

        Returns
        -------
        :class:`int`
            The number of characters written to this stream.
        """
        stack = utils.get(inspect.stack(), **self._filters)
        if stack:
            if self.callback:
                self.callback(s)
            return super().write(s)
        if self.origin:
            self.origin.write(s)
        return 0


class ExceptionProfiler:
    """Capture exceptions raised during a context manager block.

    Parameters
    ----------
    include: Optional[list[:class:`str`]]
        Source filenames to include in exception tracing.
    """

    def __init__(self, include: list[str] | None = None) -> None:
        self._include: list[str] | None = include
        self.exception: tuple[Unpack[ExceptionArguments]] | None = None
        self.exceptions: list[tuple[Unpack[ExceptionArguments]]] = []

    def __enter__(self) -> Self:
        self.exception = None
        self.exceptions.clear()
        if self._include is not None and self.is_profiler_available():
            sys.settrace(self._tracer)
        return self

    def __exit__(self, *args: Unpack[ExceptionArguments]) -> bool:
        sys.settrace(None)
        etype, exc, tb = args
        if exc is None:
            return False

        if isinstance(exc, commands.CommandInvokeError):
            exc = getattr(exc, "original", exc)
            if exc is not None:
                tb = exc.__traceback__

        self.exception = etype, exc, tb
        return True

    def is_profiler_available(self) -> bool:
        """Check whether Python exception tracing is available.

        Returns
        -------
        :class:`bool`
            ``True`` when no existing trace function is active.
        """
        return not sys.gettrace()

    def _tracer(
        self, frame: FrameType, event: Literal["call", "line", "return", "exception", "opcode"], arg: ExceptionArguments
    ) -> TraceFunction:
        if self._include is None:
            return self._tracer
        if event != "exception":
            return self._tracer
        etype, exc, tb = arg
        if etype in (StopIteration, StopAsyncIteration):  # ignore generators
            return self._tracer
        filename = frame.f_code.co_filename
        if filename not in self._include:
            return self._tracer
        self.exceptions.append((etype, exc, tb))
        return self._tracer


class CodeblockConverter(commands.Converter["CodeblockConverter"]):
    """Parse text containing an optional Markdown code block.

    Parameters
    ----------
    extra: Optional[:class:`str`]
        Text preceding the code block.
    lang: Optional[:class:`str`]
        Explicit code block language.
    codeblock: Optional[:class:`str`]
        The code block contents.
    """

    def __init__(self, extra: str | None = None, lang: str | None = None, codeblock: str | None = None) -> None:
        self.extra: str | None = extra
        self.lang: str | None = lang
        self.codeblock: str | None = codeblock

    def __str__(self) -> str:
        return self.render()

    def render(self) -> str:
        """Render the converter as Markdown.

        Returns
        -------
        :class:`str`
            The rendered text and code block.
        """
        fmt = ""
        if self.extra:
            fmt += self.extra + " "

        if self.codeblock:
            lang = self.lang or ""
            fmt += codeblock_wrapper(self.codeblock, lang)
        return fmt

    async def convert(self, ctx: Context, argument: str) -> CodeblockConverter:
        """Convert command input into a code block representation.

        Parameters
        ----------
        ctx: :class:`~discord.ext.commands.Context`
            The invocation context.
        argument: :class:`str`
            The text to convert.

        Returns
        -------
        :class:`CodeblockConverter`
            The parsed representation.
        """
        codeblock = None
        total = len(argument)

        for idx, char in enumerate(argument):
            # we don't have enough space for a codeblock, so just return the extra stuff
            if idx + 6 > total:
                return CodeblockConverter(argument)
            if "".join((char, argument[idx + 1], argument[idx + 2])) == "```":
                codeblock = idx
                break

        if codeblock is None:
            return CodeblockConverter(argument)

        extra = argument[:codeblock]
        full_codeblock = argument[codeblock:]
        lang = full_codeblock.split("\n")[0].strip("`")

        return CodeblockConverter(extra, lang, clean_code(full_codeblock))
