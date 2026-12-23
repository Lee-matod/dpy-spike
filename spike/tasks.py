# -*- coding: utf-8 -*-

"""
spike.tasks
~~~~~~~~~~~

Interfaces and controls for managed asynchronous tasks.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, AsyncIterator, Callable, Protocol

import discord
from discord import ui
from discord.ext import commands

from spike.paginators import PaginatorInterface

if TYPE_CHECKING:
    from spike.types import Interaction

__all__ = ("Task", "TaskInterface")


class Task[T](Protocol):
    """Protocol for asynchronous tasks managed by a task interface.

    Implementations must provide lifecycle, output, and input operations.
    """

    def __aiter__(self) -> AsyncIterator[T]:
        raise NotImplementedError("task subclass must implement this method")

    def is_writable(self) -> bool:
        """Whether the task accepts written input."""
        raise NotImplementedError("task subclass must implement this method")

    def is_alive(self) -> bool:
        """Whether the task is currently running."""
        raise NotImplementedError("task subclass must implement this method")

    def is_stopped(self) -> bool:
        """Whether the task is paused."""
        raise NotImplementedError("task subclass must implement this method")

    async def stop(self) -> Any:
        """Pause or stop the task."""
        raise NotImplementedError("task subclass must implement this method")

    async def resume(self) -> Any:
        """Resume a paused task."""
        raise NotImplementedError("task subclass must implement this method")

    async def write(self, content: T, /) -> Any:
        """Write input to the task.

        Parameters
        ----------
        content: T
            Input content.
        """
        raise NotImplementedError("task subclass must implement this method")

    async def wait(self) -> Any:
        """Wait for the task to finish."""
        raise NotImplementedError("task subclass must implement this method")

    async def cancel(self) -> None:
        """Cancel the task, freeing any waiters."""
        raise NotImplementedError("task subclass must implement this method")


class TaskInterface(PaginatorInterface):
    """A paginator interface for controlling and displaying a task.

    Parameters
    ----------
    task: :class:`Task`
        Task being managed.
    paginator: :class:`discord.ext.commands.Paginator`
        Paginator used to display task output.
    owner: Union[:class:`discord.Member`, :class:`discord.User`, :class:`int`]
        User allowed to control the task.
    delete_message: :class:`bool`
        Whether to delete the output message after timeout.
    """

    def __init__(
        self,
        task: Task[str],
        paginator: commands.Paginator,
        *,
        owner: discord.Member | discord.User | int,
        delete_message: bool = False,
    ) -> None:
        super().__init__(paginator, owner=owner, delete_message=delete_message, always_show=True)
        self.task: Task[str] = task

        self._populate_buttons()

        async def _waiter():
            await self.task.wait()
            await self.on_close()

        self.loop: asyncio.AbstractEventLoop = asyncio.get_event_loop()
        self.__wait_for_close = self.loop.create_task(_waiter())

    def _populate_buttons(self) -> None:
        self.remove_item(self.quit_button)
        self.remove_item(self.stop_button)
        self.remove_item(self.resume_button)
        self.remove_item(self.write_button)

        if self.task.is_alive():
            if self.task.is_stopped():
                self.add_item(self.resume_button)
                self.add_item(self.quit_button)
            else:
                self.add_item(self.stop_button)

            if self.task.is_writable():
                self.add_item(self.write_button)
        else:
            self.add_item(self.quit_button)

    async def send_to(self, dest: discord.abc.Messageable, *, keep_up: bool = False) -> discord.Message:
        """Send the task interface and refresh its controls.

        Parameters
        ----------
        dest: :class:`discord.abc.Messageable`
            Destination for the output message.
        keep_up: :class:`bool`
            Whether to show the latest page.

        Returns
        -------
        :class:`discord.Message`
            The sent or updated message.
        """
        self._populate_buttons()
        return await super().send_to(dest, keep_up=keep_up)

    async def add_line(self, item: str, /, *, empty: bool = False, keep_up: bool = False) -> None:
        """Add task output and update the interface.

        Parameters
        ----------
        item: :class:`str`
            Output text to append.
        empty: :class:`bool`
            Whether to append an empty line.
        keep_up: :class:`bool`
            Whether to show the latest page.
        """
        self._populate_buttons()
        return await super().add_line(item, empty=empty, keep_up=keep_up)

    @ui.button(label="Quit", style=discord.ButtonStyle.danger)
    async def quit_button(self, interaction: Interaction, _: ui.Button[PaginatorInterface]) -> None:
        """Detach pagination controls and cancel the managed task, if it is still alive."""
        await super().quit_button(interaction, _)  # type: ignore
        if self.task.is_alive():
            await self.task.cancel()
            if not self.__wait_for_close.done():
                self.__wait_for_close.cancel()
            self.message = interaction.message
            try:
                await self.on_close()
            finally:
                self.message = None

    @ui.button(label="Stop", style=discord.ButtonStyle.danger)
    async def stop_button(self, interaction: Interaction, _: ui.Button[TaskInterface]) -> None:
        """Stop or suspend the managed task."""
        await self._callback(interaction, self.task.stop)

    @ui.button(label="Resume", style=discord.ButtonStyle.success)
    async def resume_button(self, interaction: Interaction, _: ui.Button[TaskInterface]) -> None:
        """Resume the managed task."""
        await self._callback(interaction, self.task.resume)

    @ui.button(label="Write")
    async def write_button(self, interaction: Interaction, _: ui.Button[TaskInterface]) -> None:
        """Open a modal for sending input to the task."""
        text: ui.TextInput[ui.View] = ui.TextInput(label="Input data")

        modal = ui.Modal(title="Write data to the task")
        modal.add_item(text)
        modal.on_submit = lambda interaction: self.on_submit(interaction, text.value)  # type: ignore

        await interaction.response.send_modal(modal)

    async def on_submit(self, interaction: Interaction, value: str, /) -> None:
        """Send modal input to the task.

        Parameters
        ----------
        interaction: :class:`discord.Interaction`
            The submitted interaction.
        value: :class:`str`
            Input to write to the task.
        """
        await self._callback(interaction, self.task.write, value)

    async def _callback[**P](
        self, interaction: Interaction, func: Callable[P, Any], /, *args: P.args, **kwargs: P.kwargs
    ) -> None:
        if not self.task.is_alive():
            await interaction.response.send_message("Task is no longer alive.", ephemeral=True)
            return
        await interaction.response.defer()
        await func(*args, **kwargs)
        self._populate_buttons()
        if self.message is None:
            self.message = interaction.message
        await interaction.followup.edit_message(self.message.id, content=self.display_page, view=self)  # type: ignore

    async def on_close(self) -> None:
        """Refresh the interface after the task finishes."""
        if self.message is None:
            return
        self._populate_buttons()
        view = self if len(self.paginator.pages) > 1 else None
        await self.message.edit(content=self.display_page, view=view)
        self.message = None
