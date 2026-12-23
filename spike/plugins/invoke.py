# -*- coding: utf-8 -*-

"""
spike.plugins.invoke
~~~~~~~~~~~~~~~~~~~~

Inspect and execute alterable commands.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import inspect
import re
import time
from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands

from spike import root
from spike.handlers import ExceptionProfiler
from spike.utils import codeblock_wrapper, dummy_ctx, exception_emoji, format_exception

if TYPE_CHECKING:
    from discord.utils import MaybeAwaitableFunc

    from spike.types import Context

DISCORD_ENTITIES = (
    discord.abc.GuildChannel
    | discord.Thread
    | discord.abc.PrivateChannel
    | discord.Member
    | discord.User
    | discord.Role
)


class EntityConverter(commands.IDConverter[DISCORD_ENTITIES]):
    MENTION_PATTERN: re.Pattern[str] = re.compile(r"<(?P<entity>(?:@!?)|#|@&)(?P<id>[0-9]{15,20})>$")
    ID_PATTERN: re.Pattern[str] = re.compile(r"(?P<id>[0-9]{15,20})$")

    async def convert(self, ctx: Context, argument: str) -> DISCORD_ENTITIES:
        match = re.match(self.ID_PATTERN, argument) or re.match(self.MENTION_PATTERN, argument)
        if match is not None:
            obj_id = int(match.group("id"))
            try:
                obj_type = match["entity"]
            except IndexError:
                obj_type = None

            result = None
            if obj_type in {"@", "@!"}:
                result = await self.convert_user(ctx, obj_id)
            elif obj_type == "#":
                result = self.convert_channel(ctx, obj_id)
            elif obj_type == "@&":
                result = self.convert_role(ctx, obj_id)
            else:
                for converter in self.CONVERTERS:
                    result = await discord.utils.maybe_coroutine(converter, ctx, obj_id)
                    if result is None:
                        break

            if result is not None:
                return result

        raise commands.BadArgument(argument)

    @staticmethod
    async def convert_user(ctx: Context, user_id: int) -> discord.User | discord.Member | None:
        result = ctx.bot.get_user(user_id) or discord.utils.get(ctx.message.mentions, id=user_id)
        if result is None:
            try:
                result = await ctx.bot.fetch_user(user_id)
            except discord.HTTPException:
                return None  # safe to assume the user simply does not exist to us
        if ctx.guild is None or isinstance(result, discord.Member):
            return result
        # cowardly try to upgrade to a member if possible before we return
        return ctx.guild.get_member(user_id) or result

    @staticmethod
    def convert_channel(
        ctx: Context, channel_id: int
    ) -> discord.abc.GuildChannel | discord.Thread | discord.abc.PrivateChannel | None:
        result = None
        if ctx.guild is not None:
            result = ctx.guild.get_channel_or_thread(channel_id)
        return result or ctx.bot.get_channel(channel_id)

    @staticmethod
    def convert_role(ctx: Context, role_id: int) -> discord.Role | None:
        if ctx.guild is None:
            return None
        return ctx.guild.get_role(role_id)

    CONVERTERS: tuple[MaybeAwaitableFunc[[Context, int], Any | None], ...] = (
        convert_user,
        convert_channel,
        convert_role,
    )


class InvokePlugin(root.Plugin):
    """Invoke commands with custom context or inspect their execution."""

    @root.component("execute", parent="spike", aliases=("exec", "execute!", "exec!"))
    async def root_execute(self, ctx: Context, attrs: commands.Greedy[EntityConverter], *, parse: str):
        """Invoke a command with optional author, channel, and role overrides.

        Invoking the command by appending an exclamation mark skips checks and cooldowns.

        Parameters
        ----------
        attrs:
            Entities to use as author, channel, or roles.
        parse: :class:`str`
            The command and its arguments.
        """
        kwargs: dict[str, Any] = {"content": f"{ctx.prefix}{parse}"}
        roles: list[discord.Role] = []
        for attr in attrs:
            if isinstance(attr, discord.Role):
                roles.append(attr)
            elif isinstance(attr, (discord.User, discord.Member)):
                kwargs["author"] = attr
            elif isinstance(attr, (discord.TextChannel, discord.Thread)):
                kwargs["channel"] = attr
        guild = kwargs.get("guild")
        author = kwargs.get("author")
        if guild is not None and author is not None:
            kwargs["author"] = guild.get_member(author.id) or author
        elif guild is None and author is not None and ctx.guild is not None:
            kwargs["author"] = ctx.guild.get_member(author.id) or author

        context = await dummy_ctx(ctx, roles=roles, **kwargs)
        if context.command is None:
            return f"Command `{context.invoked_with}` not found."
        if ctx.invoked_with and ctx.invoked_with.endswith("!"):
            await context.command.reinvoke(context)
        else:
            await context.command.invoke(context)

    @root.component("debug", parent="spike", aliases=("dbg",))
    async def root_debug(self, ctx: Context, *, parse: str):
        """Run a command, report its execution time, and captured exceptions.

        Parameters
        ----------
        parse: :class:`str`
            The command and its arguments.
        """
        kwargs: dict[str, Any] = {"content": f"{ctx.prefix}{parse}"}
        context = await dummy_ctx(ctx, **kwargs)
        if context.command is None:
            yield f"Command `{context.invoked_with}` not found."
            return

        hierarchy = self._resolve_potential_commands(context)
        srclist = [inspect.getsourcefile(inspect.unwrap(cmd.callback)) for cmd in hierarchy]

        start = 0
        end = 0
        consumer = ExceptionProfiler([src for src in srclist if src])
        profiler_available = consumer.is_profiler_available()
        if not profiler_available:
            yield "Profiling is not currently available. Not all exceptions may be inspected."
        with consumer:
            start = time.perf_counter()
            await context.command.invoke(context)
            end = time.perf_counter()

        if not consumer.exceptions:
            yield discord.PartialEmoji.from_str("\N{BALLOT BOX WITH CHECK}")
            yield f"Command `{context.command.qualified_name}` took {end - start:.2f}ms to complete."
            return

        if consumer.exception is not None:
            # react to the most recent exception
            etype, exc, tb = consumer.exception
            if exc is not None:
                yield discord.PartialEmoji.from_str(exception_emoji(exc))
            if not profiler_available:
                consumer.exceptions.append((etype, exc, tb))

        for etype, exc, tb in consumer.exceptions:
            fmt = format_exception(etype, exc, tb)
            if self.bot.http.token:
                fmt = fmt.replace(self.bot.http.token, "[token]")
            yield codeblock_wrapper(fmt, "py")

    def _resolve_potential_commands(self, ctx: Context) -> list[commands.Command[Any, ..., Any]]:
        if not ctx.valid or ctx.command is None:
            return []

        command = ctx.command
        resolved = [command]

        remaining = ctx.view.buffer[ctx.view.index :].strip().split()
        while isinstance(command, commands.Group) and remaining:
            name = remaining.pop(0)
            subcommand = command.all_commands.get(name)
            if subcommand is None:
                break
            command = subcommand
            resolved.append(command)
        return resolved
