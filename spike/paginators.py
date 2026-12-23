# -*- coding: utf-8 -*-

"""
spike.paginators
~~~~~~~~~~~~~~~~

Build and control paginated objects.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import asyncio
import textwrap
from typing import TYPE_CHECKING, Callable

import discord
from discord import ui
from discord.ext import commands

from spike.utils import OwnedView

if TYPE_CHECKING:
    from spike.types import Coro, Interaction


__all__ = ("PaginatorInterface", "StreamedPaginator", "WrappedPaginator")


class WrappedPaginator(commands.Paginator):
    """A paginator that wraps long lines safely."""

    def add_line(self, line: str = "", *, empty: bool = False) -> None:
        """Add a line, wrapping it to the configured maximum size.

        Parameters
        ----------
        line: :class:`str`
            The line to add.
        empty: :class:`bool`
            Whether to append an empty line after the content.
        """
        maxsize = self.max_size - self._prefix_len - self._suffix_len - 2 * self._linesep_len
        if len(line) > maxsize:
            lines = textwrap.wrap(line, maxsize)
            for l in lines:
                super().add_line(l)
        else:
            super().add_line(line)
        if empty:
            self._current_page.append("")
            self._count += self._linesep_len


class StreamedPaginator(WrappedPaginator):
    """A paginator that buffers partial streamed lines."""

    def __init__(
        self, prefix: str | None = "```", suffix: str | None = "```", max_size: int = 2000, linesep: str = "\n"
    ) -> None:
        super().__init__(prefix, suffix, max_size, linesep)
        self._buffer: list[str] = []

    def add_line(self, line: str = "", *, empty: bool = False) -> None:
        """Add streamed content, buffering incomplete lines.

        Parameters
        ----------
        line: :class:`str`
            Stream text to add.
        empty: :class:`bool`
            Whether to flush with an empty line.
        """
        if empty and not line.endswith(self.linesep):
            line += self.linesep

        if not line:
            return

        content = [*self._buffer, *line.split(self.linesep)]
        if not content[-1]:
            # we can safely add everything, because the last character was a flush
            self._buffer.clear()
            return super().add_line("".join(content[:-1]))

        if self.linesep not in line:
            # we don't have a flush character anywhere, so just add it to the buffer
            self._buffer.append(line)
            return
        # we can send the buffer because the line has a flush, it's not the last character
        # so we're going to keep the trailing string for the next iteration
        super().add_line("".join(content[:-1]))
        self._buffer.clear()
        self._buffer.append(content[-1])


class _PageSetter(ui.Modal):
    field: ui.TextInput[PaginatorInterface] = discord.ui.TextInput(label="Page Number", min_length=1)

    def __init__(self, view: PaginatorInterface) -> None:
        self.max_pages: int = len(view.paginator.pages)
        self.field.max_length = len(str(self.max_pages))
        self.field.default = str(view.page_number)
        super().__init__(title="Skip to page...")
        self.view: PaginatorInterface = view

    async def on_submit(self, interaction: discord.Interaction, /) -> None:
        try:
            page_num = int(self.field.value)
        except ValueError:
            await interaction.response.send_message("Input value should be numeric.", ephemeral=True)
        else:
            if page_num < 1 or page_num > self.max_pages:
                await interaction.response.send_message("Page number does not exist.", ephemeral=True)
            else:
                self.view.page_number = page_num
                await interaction.response.edit_message(content=self.view.display_page, view=self.view)


class PaginatorInterface(OwnedView):
    """A Discord view for navigating paginated content.

    Parameters
    ----------
    paginator: Optional[:class:`discord.ext.commands.Paginator`]
        Paginator whose pages are displayed.
    owner: Optional[Union[:class:`discord.Member`, :class:`discord.User`, :class:`int`]]
        User allowed to interact with the view.
    delete_message: :class:`bool`
        Whether timeout deletes the displayed message.
    always_show: :class:`bool`
        Whether to show navigation controls for a single page.
    """

    def __init__(
        self,
        paginator: commands.Paginator | None = None,
        *,
        owner: discord.Member | discord.User | int | None = None,
        delete_message: bool = False,
        always_show: bool = False,
    ) -> None:
        super().__init__(owner, timeout=None)
        self.paginator: commands.Paginator = paginator or commands.Paginator()
        self.delete_message: bool = delete_message
        self.always_show: bool = always_show
        self.page_number = 1

        self._lock: asyncio.Lock = asyncio.Lock()

        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        if self.message is not None:
            try:
                if self.delete_message:
                    await self.message.delete()
                else:
                    await self.message.edit(view=None)
            except discord.HTTPException:
                pass
            self.message = None

    async def add_line(self, item: str, /, *, empty: bool = False, keep_up: bool = False) -> None:
        """Add a line and update the displayed message.

        Parameters
        ----------
        item: :class:`str`
            The line to add.
        empty: :class:`bool`
            Whether to append an empty line.
        keep_up: :class:`bool`
            Whether to keep the view on the latest page.
        """
        self.paginator.add_line(item, empty=empty)
        async with self._lock:
            if self.message is None or not self.paginator.pages:  # could happen from StreamedPaginator
                return
            try:
                await self.__internal_update(self.message.edit, keep_up)
            except discord.NotFound:
                await self.send_to(self.message.channel)

    def send_to(self, dest: discord.abc.Messageable, *, keep_up: bool = False) -> Coro[discord.Message]:
        """Send the paginator to a message destination.

        Parameters
        ----------
        dest: :class:`discord.abc.Messageable`
            The destination that receives the paginator.
        keep_up: :class:`bool`
            Whether to display the latest page.

        Returns
        -------
        Coroutine[:class:`discord.Message`]
            A coroutine that sends the message.
        """
        return self.__internal_update(dest.send, keep_up)

    async def __internal_update(self, method: Callable[..., Coro[discord.Message]], keep_up: bool) -> discord.Message:
        total = len(self.paginator.pages)
        if not keep_up and self.max_pagenum == total and self.page_number < total and self.message is not None:
            # nothing really changed in the UI side, so don't
            # update as long as we as a message to return
            return self.message
        self.page_number = total if keep_up else self.page_number
        view = self if total > 1 or self.always_show else None
        self.message = await method(content=self.display_page, view=view)
        return self.message

    @property
    def page_number(self) -> int:
        """The currently displayed, one-based page number."""
        return self._index + 1

    @page_number.setter
    def page_number(self, item: int) -> None:
        self.max_pagenum = len(self.paginator.pages)
        self._index = item - 1
        self.next_button.disabled = item == self.max_pagenum
        self.previous_button.disabled = item == 1
        self.current_button.label = f"{item}/{self.max_pagenum}"

    @property
    def display_page(self) -> str:
        """The text for the currently displayed page."""
        return self.paginator.pages[self._index]

    @ui.button(label="\N{BLACK LEFT-POINTING TRIANGLE}")
    async def previous_button(self, interaction: Interaction, _: ui.Button[PaginatorInterface]) -> None:
        """Move to the previous page."""
        self.page_number -= 1
        await interaction.response.edit_message(content=self.display_page, view=self)

    @ui.button(style=discord.ButtonStyle.blurple)
    async def current_button(self, interaction: Interaction, _: ui.Button[PaginatorInterface]) -> None:
        """Open the page-number modal."""
        await interaction.response.send_modal(_PageSetter(self))

    @ui.button(label="\N{BLACK RIGHT-POINTING TRIANGLE}")
    async def next_button(self, interaction: Interaction, _: ui.Button[PaginatorInterface]) -> None:
        """Move to the next page."""
        self.page_number += 1
        await interaction.response.edit_message(content=self.display_page, view=self)

    @ui.button(label="Quit", style=discord.ButtonStyle.danger)
    async def quit_button(self, interaction: Interaction, _: ui.Button[PaginatorInterface]) -> None:
        """Stop waiting for updates and detach the paginator controls."""
        edit_message = interaction.response.edit_message
        if self._lock.locked():
            await interaction.response.send_message(
                "Waiting for the last update to send before quitting...", ephemeral=True
            )
            # at this point it's safe to assume we have a message
            edit_message = self.message.edit  # type: ignore

        async with self._lock:
            if self.delete_message and interaction.message:
                await interaction.message.delete()
            else:
                await edit_message(view=None)
            self.message = None
            self.stop()
