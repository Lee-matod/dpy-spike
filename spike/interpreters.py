# -*- coding: utf-8 -*-

"""
spike.interpreters
~~~~~~~~~~~~~~~~~~

Execute Python code and manage shell processes.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import linecache
import os
import pathlib
import signal
import sys
from asyncio import subprocess
from typing import TYPE_CHECKING, Any, AsyncGenerator, AsyncIterator, Callable, ClassVar

import discord

from spike.tasks import Task

if TYPE_CHECKING:
    from discord.utils import MaybeAwaitableFunc
    from typing_extensions import Self

    from spike.types import Coro

try:
    import psutil  # type: ignore
except ImportError:
    psutil = None

__all__ = ("PythonExecutor", "Process")

CODE_TEMPLATE = """
async def {0}({1}):
    import asyncio

    import aiohttp
    import discord
    from discord.ext import commands

    import spike
"""

WINDOWS = sys.platform == "win32"
POWERSHELL = pathlib.Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe").exists() if WINDOWS else False
SHELL = os.getenv("SHELL") or "/bin/bash"


class Process(Task[str]):
    """A managed shell process with asynchronous input and output.

    Parameters
    ----------
    process: :class:`asyncio.subprocess.Process`
        Process managed by this wrapper.
    loop: Optional[:class:`asyncio.AbstractEventLoop`]
        Event loop used for stream tasks.
    """

    if POWERSHELL:
        program: ClassVar[tuple[str, ...]] = ("powershell",)
        ps1: ClassVar[str] = "PS >"
        hljs: ClassVar[str] = "ps"
    elif WINDOWS:
        program: ClassVar[tuple[str, ...]] = ("cmd", "/c")
        ps1: ClassVar[str] = "cmd >"
        hljs: ClassVar[str] = "cmd"
    else:
        program: ClassVar[tuple[str, ...]] = (SHELL, "-c")
        ps1: ClassVar[str] = "$ "
        hljs: ClassVar[str] = SHELL.split("/")[-1]

    def __init__(self, process: subprocess.Process, /, *, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self.loop: asyncio.AbstractEventLoop = loop or asyncio.get_event_loop()
        self._stream: asyncio.Queue[str] = asyncio.Queue()

        self._proc: subprocess.Process = process
        self.__stopped: bool = False

        self._stdout_task: asyncio.Task[None] | None = self._create_stream_task(
            self._proc.stdout, lambda bts: self._stream.put(bts.decode())
        )
        self._stderr_task: asyncio.Task[None] | None = self._create_stream_task(
            self._proc.stderr, lambda bts: self._stream.put("[stderr] " + bts.decode())
        )

        self.__getter: asyncio.Task[str] | None = None

    async def __aiter__(self) -> AsyncIterator[str]:
        while self.is_alive() or not self._stream.empty():
            self.__getter = self.loop.create_task(self._stream.get())
            try:
                result = await self.__getter
            except asyncio.CancelledError:
                break
            self._stream.task_done()
            yield result
            self.__getter = None

    def _create_stream_task(
        self, reader: asyncio.StreamReader | None, callback: MaybeAwaitableFunc[[bytes], None]
    ) -> asyncio.Task[None] | None:
        if reader is None:
            return None

        async def _read_lines() -> None:
            while True:
                line = await reader.readline()
                if not line:
                    return
                await discord.utils.maybe_coroutine(callback, line)

        return self.loop.create_task(_read_lines())

    @classmethod
    async def invoke(
        cls, arguments: tuple[str, ...], *, loop: asyncio.AbstractEventLoop | None = None, **extra: Any
    ) -> Self:
        """Start a process with command-line arguments.

        Parameters
        ----------
        arguments: tuple[:class:`str`, ...]
            Arguments appended to the configured shell program.
        loop: Optional[:class:`asyncio.AbstractEventLoop`]
            Event loop used for stream tasks.
        **extra: :class:`typing.Any`
            Keyword arguments passed to the subprocess.

        Returns
        -------
        :class:`Process`
            The running process wrapper.
        """
        proc = await asyncio.create_subprocess_exec(
            *cls.program, *arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.PIPE, **extra
        )
        return cls(proc, loop=loop)

    @classmethod
    async def create_session(cls, *, loop: asyncio.AbstractEventLoop | None = None, **extra: Any) -> Self:
        """Create an interactive shell session.

        Parameters
        ----------
        loop: Optional[:class:`asyncio.AbstractEventLoop`]
            Event loop used for stream tasks.
        **extra: :class:`typing.Any`
            Keyword arguments passed to the subprocess.

        Returns
        -------
        :class:`Process`
            The running interactive shell.
        """
        proc = await asyncio.create_subprocess_exec(
            cls.program[0], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.PIPE, **extra
        )
        return cls(proc, loop=loop)

    def is_alive(self) -> bool:
        """Whether the process is still running."""
        return self._proc.returncode is None

    def is_writable(self) -> bool:
        """Whether the process accepts stdin data."""
        return True

    def is_stopped(self) -> bool:
        """Whether the process is suspended."""
        return self.__stopped

    async def wait(self) -> int:
        """Wait for the process to exit.

        Returns
        -------
        :class:`int`
            The process return code.
        """
        return await self._proc.wait()

    async def wait_until_complete(self) -> int:
        """Wait for exit and for queued output to be consumed.

        Returns
        -------
        :class:`int`
            The process return code.
        """
        code = await self.wait()
        await self._stream.join()
        return code

    async def write(self, content: str, /, *, end: str = "\n") -> None:
        """Write text to the process stdin.

        Parameters
        ----------
        content: :class:`str`
            Text to write.
        end: :class:`str`
            Text appended after the content.

        Raises
        ------
        :class:`BrokenPipeError`
            Raised when the process has no writable stdin.
        """
        if not self.is_alive():
            return
        proc = self._proc
        stdin = proc.stdin
        if stdin is None:
            raise BrokenPipeError("process has no stdin to write to")
        stdin.write((content + end).encode())
        await stdin.drain()

    async def cancel(self, *, kill_after: float | None = None) -> None:
        """Terminate the process, optionally force-killing it after a timeout.

        Parameters
        ----------
        kill_after: Optional[:class:`float`]
            Seconds to wait before force-killing the process.
        """
        if not self.is_alive():
            return
        self._cancel_tasks()
        try:
            self._proc.terminate()
            if kill_after is not None:
                try:
                    await asyncio.wait_for(self.wait(), kill_after)
                except asyncio.TimeoutError:
                    self._proc.kill()
        except ProcessLookupError:
            pass

    def _cancel_tasks(self) -> None:
        if self.__getter and not self.__getter.done():
            self.__getter.cancel()
        if self._stdout_task:
            self._stdout_task.cancel()
        if self._stderr_task:
            self._stderr_task.cancel()

        while not self._stream.empty():
            self._stream.get_nowait()
            self._stream.task_done()

    # TODO: maybe proper raw stop/resume implementation for Windows?

    async def stop(self) -> None:
        """Suspend the process."""
        self.__stopped = True
        if psutil is not None:
            psutil.Process(self._proc.pid).suspend()
        elif not WINDOWS:
            self._proc.send_signal(signal.SIGSTOP)
        else:
            self.__stopped = False

    async def resume(self) -> None:
        """Resume a suspended process."""
        if psutil is not None:
            psutil.Process(self._proc.pid).resume()
        elif not WINDOWS:
            self._proc.send_signal(signal.SIGCONT)
        self.__stopped = False


class ExprTransformer(ast.NodeTransformer):
    def visit_Str(self, node: ast.Constant) -> ast.Constant:
        # silence debug errors
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.FunctionDef:
        return node

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AsyncFunctionDef:
        return node

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.ClassDef:
        return node

    def visit_Expr(self, node: ast.Expr) -> ast.Expr:
        return ast.Expr(ast.Yield(ast.NamedExpr(ast.Name("_", ast.Store()), node.value)))

    def visit_Return(self, node: ast.Return) -> ast.Return | tuple[ast.Expr, ast.Return]:
        if node.value is None:
            return node
        return (ast.Expr(ast.Yield(node.value)), ast.Return(None))


class PythonExecutor(Task[Any]):
    """Execute Python source as an asynchronous streaming task.

    Parameters
    ----------
    source: :class:`str`
        Python source code to execute.
    scope: Optional[dict[:class:`str`, :class:`typing.Any`]]
        Variables injected into the execution scope.
    funcname: :class:`str`
        Name assigned to the generated async function.
    """

    def __init__(
        self, source: str, scope: dict[str, Any] | None = None, *, funcname: str = "_executor_template"
    ) -> None:
        scope = scope or {}

        self.source: str = source
        self.funcname: str = funcname

        self.loop: asyncio.AbstractEventLoop = asyncio.get_event_loop()
        self._waiters: list[asyncio.Future[Any]] = []

        parsed = ast.parse(self.source)
        template = ast.parse(CODE_TEMPLATE.format(self.funcname, ", ".join(scope.keys())))

        function = template.body[0]
        assert isinstance(function, ast.AsyncFunctionDef)
        assert isinstance(function.body[-1], ast.Import)

        function.body.extend(parsed.body)
        ExprTransformer().generic_visit(function)
        ast.fix_missing_locations(template)

        lcls: dict[str, Any] = {}
        glbs: dict[str, Any] = {}
        exec(compile(template, self.filename, "exec"), glbs, lcls)

        executor: Callable[..., Coro[Any] | AsyncGenerator[Any, Any]] = lcls.get(self.funcname) or glbs[self.funcname]
        self._coro_or_gen: Coro[Any] | AsyncGenerator[Any, Any] = executor(*scope.values())

        self._state: asyncio.Event = asyncio.Event()
        self._state.set()

    @property
    def filename(self) -> str:
        """The synthetic filename used for executed source."""
        return f"<repl {self.funcname}>"

    async def __aiter__(self) -> AsyncIterator[Any]:
        try:
            if inspect.isasyncgen(self._coro_or_gen):
                async for result in self._coro_or_gen:
                    await self._state.wait()
                    yield result
            elif inspect.iscoroutine(self._coro_or_gen):  # for the type guard
                yield await self._coro_or_gen
        except Exception:
            linecache.cache[self.filename] = (len(self.source), None, self.source.splitlines(True), self.filename)
            raise
        finally:
            for waiter in self._waiters:
                waiter.set_result(None)

    async def cancel(self) -> None:
        """Closes the internal coroutine or async generator."""
        if not self.is_alive():
            for waiter in self._waiters:
                waiter.set_result(None)
            return
        if inspect.isasyncgen(self._coro_or_gen):
            await self._coro_or_gen.aclose()
        elif inspect.iscoroutine(self._coro_or_gen):  # for the type guard
            self._coro_or_gen.close()

    async def wait(self) -> None:
        """Wait until the executor completes."""
        if not self.is_alive():
            return
        fut = self.loop.create_future()
        self._waiters.append(fut)
        try:
            await fut
        finally:
            self._waiters.remove(fut)

    async def stop(self) -> None:
        """Pause an async-generator executor."""
        if not inspect.isasyncgen(self._coro_or_gen):
            return  # can't stop a coroutine
        self._state.set()

    async def resume(self) -> None:
        """Resume an async-generator executor."""
        if not inspect.isasyncgen(self._coro_or_gen):
            return  # can't resume a coroutine
        self._state.clear()

    async def write(self, content: Any) -> None:
        raise RuntimeError("not writable")

    def is_stopped(self) -> bool:
        """Whether generator execution is paused."""
        return not self._state.is_set()

    def is_writable(self) -> bool:
        """Whether the executor accepts written input."""
        return False

    def is_alive(self) -> bool:
        """Whether the executor coroutine or async generator is active."""
        if inspect.isasyncgen(self._coro_or_gen):
            return inspect.getasyncgenstate(self._coro_or_gen) != inspect.AGEN_CLOSED
        elif inspect.iscoroutine(self._coro_or_gen):  # for the type guard
            return inspect.getcoroutinestate(self._coro_or_gen) != inspect.CORO_CLOSED
        raise Exception("should never reach here")
