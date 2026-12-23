# -*- coding: utf-8 -*-

"""
spike.root
~~~~~~~~~~

Register plugins and component commands.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
from typing import TYPE_CHECKING, Any, AsyncGenerator, Callable, Concatenate, Unpack, overload

import discord
from discord.ext import commands

from spike.utils import send

if TYPE_CHECKING:
    from typing import cast

    from discord.ext.commands.core import _GroupDecoratorKwargs

    from spike.types import Bot, Context, Coro

    type ComponentCommand[CogT: Plugin] = commands.Command[CogT, ..., Any]

    type CommandCallback[CogT: Plugin, **P, R] = Callable[Concatenate[CogT, Context, P], Coro[R]]
    type ComponentCallback[CogT: Plugin, **P, R] = Callable[
        Concatenate[CogT, Context, P], AsyncGenerator[R, discord.Message] | Coro[R]
    ]

__all__ = ("Component", "Plugin", "UnhookedComponent", "component")


async def _handle_send(ctx: Context, val: Any) -> discord.Message:
    if isinstance(val, discord.PartialEmoji):
        try:
            await ctx.message.add_reaction(val)
        except discord.HTTPException:
            pass
        return ctx.message

    if not isinstance(val, tuple):
        val = (val,)

    return await send(ctx, *val, allowed_mentions=discord.AllowedMentions.none())  # type: ignore


async def _consume_agen[R](ctx: Context, agen: AsyncGenerator[R, discord.Message]) -> R | None:
    val = None
    try:
        val = await anext(agen)
        while True:
            if val is None:
                val = await anext(agen)
                continue
            if ctx.bot.is_closed():
                break
            val = await agen.asend(await _handle_send(ctx, val))
    except StopAsyncIteration:
        pass
    except asyncio.CancelledError:
        raise
    return val


async def _await_coro[R](ctx: Context, coro: Coro[R]) -> R | None:
    val = await coro
    if val is None:
        return
    await _handle_send(ctx, val)
    return val


def hooked_wrapped_callback[CogT: Plugin, **P, R](
    callback: ComponentCallback[CogT, P, R], /
) -> CommandCallback[CogT, P, R | None]:

    @functools.wraps(callback)
    async def wrapper(cog: CogT, context: Context, *args: P.args, **kwargs: P.kwargs) -> R | None:
        ret = callback(cog, context, *args, **kwargs)
        if inspect.isasyncgen(ret):
            if TYPE_CHECKING:
                ret = cast(AsyncGenerator[R, discord.Message], ret)
            val = await _consume_agen(context, ret)
        else:
            if TYPE_CHECKING:
                ret = cast(Coro[R], ret)
            val = await _await_coro(context, ret)
        return val

    return wrapper


class Component[CogT: Plugin, **P, R]:
    """Describe a component callback and convert it into a Discord command.

    Parameters
    ----------
    func: :class:`typing.Callable`
        Component callback.
    name: :class:`str`
        Command name.
    parent: Optional[:class:`str`]
        Qualified name of the parent command group.
    **kwargs: :class:`typing.Any`
        Discord command options.
    """

    def __init__(
        self,
        func: ComponentCallback[CogT, P, R],
        name: str,
        parent: str | None,
        **kwargs: Unpack[_GroupDecoratorKwargs],
    ) -> None:
        self.name: str = name
        self.parent_name: str | None = parent and parent.strip()
        self.kwargs: _GroupDecoratorKwargs = kwargs
        self._hooked: CommandCallback[CogT, P, R | None] = hooked_wrapped_callback(func)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} name={self.name} parent={self.parent_name}>"

    def __str__(self) -> str:
        return self.qualified_name

    async def __call__(self, cog: CogT, context: Context, *args: P.args, **kwargs: P.kwargs) -> R | None:
        return await self.callback(cog, context, *args, **kwargs)

    @property
    def callback(self) -> CommandCallback[CogT, P, R | None]:
        """The wrapped command callback."""
        return self._hooked

    @callback.setter
    def callback(self, f: ComponentCallback[CogT, P, R]) -> None:
        self._hooked = hooked_wrapped_callback(f)

    @property
    def qualified_name(self) -> str:
        """The fully qualified command name."""
        if self.parent_name:
            return f"{self.parent_name} {self.name}"
        return self.name

    @property
    def depth(self) -> int:
        """The number of parent command segments."""
        if self.parent_name:
            return len(self.parent_name.split())
        return 0

    def to_command(
        self, parent_registry: dict[str, str], plugin_commands: dict[str, ComponentCommand[CogT]], /
    ) -> ComponentCommand[CogT]:
        """Convert this component into a Discord command.

        Parameters
        ----------
        parent_registry: dict[:class:`str`, :class:`str`]
            Mapping of qualified component names to command keys.
        plugin_commands: dict[:class:`str`, :class:`typing.Any`]
            Commands already converted for this plugin.

        Returns
        -------
        :class:`discord.ext.commands.Command`
            The configured command or command group.

        Raises
        ------
        :class:`RuntimeError`
            Raised when a required parent command is missing or invalid.
        """
        if self.parent_name:
            if self.parent_name not in parent_registry:
                raise RuntimeError(f"component '{self}' expected parent that has not been registered")

            parent_key = parent_registry[self.parent_name]
            if parent_key not in plugin_commands:
                raise RuntimeError(f"component '{self}' expected parent that has not been converted yet")

            parent_cmd = plugin_commands[parent_key]
            if not isinstance(parent_cmd, commands.Group):
                raise RuntimeError(f"component '{self}' expected parent, but it is not a commands.Group type")
            deco = parent_cmd.group if self.qualified_name in parent_registry else parent_cmd.command

        else:
            deco = commands.group if self.qualified_name in parent_registry else commands.command
        return deco(name=self.name, **self.kwargs)(self.callback)


class UnhookedComponent[CogT: Plugin, **P, R](Component[CogT, P, R]):
    """A component that retains a coroutine callback without result handling."""

    def __init__(
        self, func: CommandCallback[CogT, P, R], name: str, parent: str | None, **kwargs: Unpack[_GroupDecoratorKwargs]
    ) -> None:
        super().__init__(func, name, parent, **kwargs)
        self._hooked: CommandCallback[CogT, P, R] = func

    async def __call__(self, cog: CogT, context: Context, *args: P.args, **kwargs: P.kwargs) -> R:
        return await self.callback(cog, context, *args, **kwargs)

    @property
    def callback(self) -> CommandCallback[CogT, P, R]:
        return self._hooked

    @callback.setter
    def callback(self, f: CommandCallback[CogT, P, R]) -> None:  # type: ignore[reportIncompatibleMethodOverride]
        self._hooked = f


@overload
def component[CogT: Plugin, **P, R](
    name: str, *, parent: str | None = ..., **kwargs: Unpack[_GroupDecoratorKwargs]
) -> Callable[[ComponentCallback[CogT, P, R]], Component[CogT, P, R]]: ...


@overload
def component[ComponentT: Component[Any, ..., Any]](
    name: str, *, cls: type[ComponentT], parent: str | None = ..., **kwargs: Unpack[_GroupDecoratorKwargs]
) -> Callable[[Callable[Concatenate[Any, Context, ...], Any]], ComponentT]: ...


def component[CogT: Plugin, **P, R](
    name: str,
    *,
    cls: type[Component[CogT, P, R]] | None = None,
    parent: str | None = None,
    **kwargs: Unpack[_GroupDecoratorKwargs],
) -> Any:
    """Convert a callback into a named plugin component.

    Parameters
    ----------
    name: :class:`str`
        Command name.
    cls: Optional[type[:class:`Component`]]
        Custom component class.
    parent: Optional[:class:`str`]
        Qualified parent command name.
    **kwargs: :class:`typing.Any`
        Discord command options.

    Returns
    -------
    :class:`typing.Callable`
        A decorator that produces a component.

    Raises
    ------
    :class:`TypeError`
        Raised when decorating an existing component.
    """
    if cls is None:
        cls = Component

    def decorator(func: ComponentCallback[CogT, P, R]) -> Component[CogT, P, R]:
        if isinstance(func, Component):
            raise TypeError("Callback is already a component.")
        return cls(func, name=name, parent=parent, **kwargs)

    return decorator


class Plugin(commands.Cog):
    """Base class for plugins.

    Parameters
    ----------
    bot: :class:`discord.ext.commands.Bot`
        Bot instance that owns the plugin.
    *args: :class:`typing.Any`
        Additional cog arguments.
    **kwargs: :class:`typing.Any`
        Additional cog keyword arguments.
    """

    def __init__(self, bot: Bot, *args: Any, **kwargs: Any) -> None:
        self.bot: Bot = bot

        components: dict[str, Component[Plugin, ..., Any]] = {}
        expecting_parents: set[str] = set()

        for cls in reversed(type(self).__mro__):
            for key, val in cls.__dict__.items():
                if not isinstance(val, Component):
                    continue
                components[key] = val
                if val.parent_name:
                    expecting_parents.add(val.parent_name)

        parent_registry = {c.qualified_name: k for k, c in components.items() if c.qualified_name in expecting_parents}
        plugin_commands: dict[str, ComponentCommand[Plugin]] = {}

        for key, comp in sorted(components.items(), key=lambda i: i[1].depth):
            plugin_commands[key] = cmd = comp.to_command(parent_registry, plugin_commands)
            cmd.cog = self
            setattr(self, key, cmd)

        self.__cog_commands__ = [*self.__cog_commands__, *plugin_commands.values()]
        super().__init__(*args, **kwargs)

    async def cog_check(self, ctx: commands.Context[Bot]) -> bool:  # type: ignore[reportIncompatibleMethodOverride]
        if ctx.command is None:
            return True

        if not isinstance(ctx.command.cog, type(self)) or await self.bot.is_owner(ctx.author):
            return True
        raise commands.NotOwner("You have to own this bot to use this command.")
