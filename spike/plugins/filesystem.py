# -*- coding: utf-8 -*-

"""
spike.plugins.filesystem
~~~~~~~~~~~~~~~~~~~~~~~~

Manage local files and directories.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import pathlib
import shutil
from collections import deque
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

from spike import root
from spike.handlers import CodeblockConverter
from spike.paginators import PaginatorInterface, WrappedPaginator
from spike.utils import PromptView

if TYPE_CHECKING:
    from spike.types import Context, Interaction

HOME = pathlib.Path.home()
CWD = pathlib.Path.cwd()
ENTRY = "\N{BOX DRAWINGS DOUBLE VERTICAL AND RIGHT}\N{BOX DRAWINGS DOUBLE HORIZONTAL}"

TEN_MEGABYTES = 10_000_000


class FilesystemPlugin(root.Plugin):
    """Browse and manage local files and directories."""

    @root.component("filesystem", parent="spike", aliases=("fs", "filesys"), invoke_without_command=True)
    async def root_filesystem(self, ctx: Context, *, path: pathlib.Path = CWD):
        """List a directory or send a file up to 10 MB. Relative paths use the current directory.

        Parameters
        ----------
        path: Optional[:class:`pathlib.Path`]
            View a specific file or directory. Defaults to the current working directory.
        """
        if TYPE_CHECKING:
            assert isinstance(ctx.command, commands.Group)

        path = path.resolve()
        if not path.exists():
            return "File or directory does not exist."
        if path.is_file():
            size = path.stat().st_size
            if size >= TEN_MEGABYTES:
                return "File size is too large to upload."
            return discord.File(path)
        if not path.is_dir():
            return "Path provided is not an existing directory."

        tree: deque[str] = deque()
        for item in path.iterdir():
            if item.is_dir():
                tree.appendleft(f"{ENTRY} \N{FILE FOLDER} {item.name}")
            else:
                tree.append(f"{ENTRY} \N{PAGE FACING UP} {item.name}")

        if not tree:
            return "Directory is empty."
        last = tree.pop()
        tree.append(f"\N{BOX DRAWINGS DOUBLE UP AND RIGHT}{last[1:]}")

        cwd = f"\N{OPEN FILE FOLDER} {self._prettify_path(path)}"
        paginator = WrappedPaginator("```\n" + cwd)
        for line in tree:
            paginator.add_line(line)
        interface = PaginatorInterface(paginator, owner=ctx.author, delete_message=True)
        await interface.send_to(ctx, keep_up=True)

    @root.component("mkdir", parent="spike filesystem")
    async def root_filesystem_mkdir(self, ctx: Context, *, path: pathlib.Path):
        """Create a directory and upload any attached files into it.

        Parameters
        ----------
        path: :class:`pathlib.Path`
            The name of the new folder.
        """
        path = path.resolve()
        if path.exists():
            yield f"Directory `{self._prettify_path(path)}` already exists."
            return
        path.mkdir()

        successful = None
        for attachment in ctx.message.attachments:
            successful = successful or 0
            fp = path / attachment.filename
            try:
                await attachment.save(fp)
            except (discord.HTTPException, discord.NotFound) as exc:
                yield f"Failed to upload attachment `{attachment.filename}`: {exc}"
            else:
                successful += 1

        yield discord.PartialEmoji.from_str("\N{BALLOT BOX WITH CHECK}")
        yield f"Created directory `{self._prettify_path(path)}`" + (
            f" and uploaded {successful} attachments to it" if successful is not None else ""
        ) + "."

    @root.component("touch", parent="spike filesystem")
    async def root_filesystem_touch(self, ctx: Context, *, filetype: CodeblockConverter | None = None):
        """Create a file from a name and optional code block, or upload attachments to a directory.

        Parameters
        ----------
        filetype: Optional[:class:`CodeblockConverter`]
            A new filename, existing directory or file content.
        """
        path = pathlib.Path(filetype.extra) if filetype and filetype.extra else None
        if path is None:
            if not ctx.message.attachments:
                yield "Expected attachments to upload if no path is provided."
                return
            path = CWD

        if path.exists():
            if path.is_dir():
                if not ctx.message.attachments:
                    yield "Expected attachments to upload to the provided directory."
                    return
                successful = 0
                for attachment in ctx.message.attachments:
                    fp = path / attachment.filename
                    if fp.exists():
                        yield f"Skipping uploading attachment `{attachment.filename}` as a file with that name already exists."
                    try:
                        await attachment.save(fp)
                    except (discord.HTTPException, discord.NotFound) as exc:
                        yield f"Failed to upload attachment `{attachment.filename}`: {exc}"
                    else:
                        successful += 1
                yield discord.PartialEmoji.from_str("\N{BALLOT BOX WITH CHECK}")
                yield f"Finished uploading {successful} attachments to `{self._prettify_path(path)}`."
            else:
                yield f"Cannot create file {path.name} as a file with that name already exists."
            return

        path.touch(exist_ok=False)  # should never raise, but just in case
        if filetype and filetype.codeblock:
            with path.open("w+") as fp:
                fp.write(filetype.codeblock)
        yield discord.PartialEmoji.from_str("\N{BALLOT BOX WITH CHECK}")
        yield f"Created file `{self._prettify_path(path)}`."

    @root.component("move", parent="spike filesystem", aliases=("mv",))
    async def root_filesystem_move(self, ctx: Context, src: pathlib.Path, dest: pathlib.Path):
        """Move a file or directory into another directory.

        Parameters
        ----------
        src: :class:`pathlib.Path`
            The file or directory that will be moved.
        dest: :class:`pathlib.Path`
            The directory where the given file or folder will be moved to.
        """
        src = src.resolve()
        if not src.exists():
            return "Source file or directory does not exist."
        if src in {CWD, HOME}:
            return "Directory is protected and cannot be moved."
        if not dest.exists():
            return "Destination directory does not exist."
        if not dest.is_dir():
            return "Destination directory is not a folder."

        dup = dest / src.name
        if dup.exists():
            return "Destination directory has a file or folder with the same name as the source."
        shutil.move(src, dest)
        await ctx.message.add_reaction("\N{BALLOT BOX WITH CHECK}")
        return f"`{self._prettify_path(src)}` is now located at `{self._prettify_path(dest)}`."

    @root.component("rename", parent="spike filesystem")
    async def root_filesystem_rename(self, ctx: Context, old: pathlib.Path, newname: str):
        """Rename a file or directory.

        Parameters
        ----------
        old: :class:`pathlib.Path`
            The file or directory that should be renamed.
        newname: :class:`str`
            The name the file or folder should be renamed to.
        """
        old = old.resolve()
        if not old.exists():
            return "Path does not exist."
        if old in {CWD, HOME}:
            return "Directory is protected and cannot be renamed."

        parent = old.parent
        dest = parent / newname
        if dest.exists():
            return "A file or directory with that name already exists."

        old.rename(dest)
        await ctx.message.add_reaction(discord.PartialEmoji.from_str("\N{BALLOT BOX WITH CHECK}"))
        return f"Renamed `{self._prettify_path(old)}` to `{self._prettify_path(dest)}`."

    @root.component("remove", parent="spike filesystem", aliases=("rm", "rmdir"))
    async def root_filesystem_remove(self, ctx: Context, *, path: pathlib.Path):
        """Delete a file or directory.

        Confirmation is requested before deleting a non-empty directory.

        Parameters
        ----------
        path: :class:`pathlib.Path`
            The file or directory that will be removed.
        """
        path = path.resolve()
        if not path.exists():
            return "File or directory does not exist."
        if path in {CWD, HOME}:
            return "Directory is protected and cannot be deleted."

        if path.is_file() and ctx.invoked_with != "rmdir":
            path.unlink()
            await ctx.message.add_reaction("\N{BALLOT BOX WITH CHECK}")
            return f"Unlinked file `{self._prettify_path(path)}`."

        if not path.is_dir():
            return f"Path is not a directory. Use `{self.root_filesystem.qualified_name} remove|rm` instead."

        pretty_dir = self._prettify_path(path)
        if any(path.iterdir()):

            async def on_agree(interaction: Interaction) -> None:
                shutil.rmtree(path, ignore_errors=True)
                await interaction.edit_original_response(content=f"Removed directory `{pretty_dir}` and its contents.")

            await ctx.send(
                f"\N{WARNING SIGN} Directory `{pretty_dir}` is not empty. Do you wish to delete it either way? This action cannot be undone.",
                view=PromptView(ctx.author, agree="Keep", reject="Delete", on_agree=on_agree),
            )
            return
        path.rmdir()
        await ctx.message.add_reaction("\N{BALLOT BOX WITH CHECK}")
        return f"Removed directory `{pretty_dir}`"

    def _prettify_path(self, path: pathlib.Path, /) -> str:
        try:
            rel = path.relative_to(HOME)
        except ValueError:
            return str(path)
        return str(pathlib.Path("~") / rel)
