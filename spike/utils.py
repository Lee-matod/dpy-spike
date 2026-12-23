# -*- coding: utf-8 -*-

"""
spike.utils
~~~~~~~~~~~

Shared helpers for formatting and responses.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import asyncio
import traceback
from copy import copy
from typing import TYPE_CHECKING, Any, Unpack, overload

import discord
from discord import ui

if TYPE_CHECKING:
    from types import TracebackType

    from discord.types.gateway import MessageUpdateEvent
    from discord.utils import MaybeAwaitableFunc

    from spike.types import Context, Interaction, MessageableSendArgs, MessageableSendKwargs


__all__ = (
    "PromptView",
    "OwnedView",
    "clean_code",
    "codeblock_wrapper",
    "dummy_ctx",
    "exception_emoji",
    "format_exception",
    "send",
)


class OwnedView(ui.View):
    """A view restricted to a specific Discord user.

    Parameters
    ----------
    owner: Optional[Union[:class:`discord.Member`, :class:`discord.User`, :class:`int`]]
        User allowed to interact with the view.
    timeout: Optional[:class:`float`]
        Seconds before the view times out.
    """

    def __init__(self, owner: discord.Member | discord.User | int | None, *, timeout: float | None = 180) -> None:
        super().__init__(timeout=timeout)
        self.owner: int | None
        if isinstance(owner, int):
            self.owner = owner
        elif owner is None:
            self.owner = None
        else:
            self.owner = owner.id

    async def interaction_check(self, interaction: Interaction) -> bool:  # type: ignore
        if self.owner is not None and interaction.user.id == self.owner:
            return True
        await interaction.response.send_message("You do not own this view instance.", ephemeral=True)
        return False


class PromptView(OwnedView):
    """A confirmation view with agree and reject callbacks.

    Parameters
    ----------
    owner: Optional[Union[:class:`discord.Member`, :class:`discord.User`, :class:`int`]]
        User allowed to interact with the view.
    agree: :class:`str`
        Label for the agreement button.
    reject: :class:`str`
        Label for the rejection button.
    on_agree: Optional[Callable]
        Callback invoked after agreement.
    on_reject: Optional[Callable]
        Callback invoked after rejection or timeout.
    timeout: :class:`float`
        Seconds before the view times out.
    """

    def __init__(
        self,
        owner: discord.Member | discord.User | int | None,
        *,
        agree: str = "Agree",
        reject: str = "Reject",
        on_agree: MaybeAwaitableFunc[[Interaction], Any] | None = None,
        on_reject: MaybeAwaitableFunc[[Interaction | None], Any] | None = None,
        timeout: float = 30,
    ):
        super().__init__(owner, timeout=timeout)
        self.agree_button.label = agree
        self.reject_button.label = reject
        self.on_agree: MaybeAwaitableFunc[[Interaction], Any] | None = on_agree
        self.on_reject: MaybeAwaitableFunc[[Interaction | None], Any] | None = on_reject

    async def on_timeout(self) -> None:
        if self.on_reject is not None:
            await discord.utils.maybe_coroutine(self.on_reject, None)

    @ui.button(style=discord.ButtonStyle.success)
    async def agree_button(self, interaction: Interaction, _: ui.Button[PromptView]) -> None:
        """Accept the prompt and invoke the agreement callback."""
        await interaction.response.edit_message(view=None)
        if self.on_agree is not None:
            await discord.utils.maybe_coroutine(self.on_agree, interaction)

    @ui.button(style=discord.ButtonStyle.danger)
    async def reject_button(self, interaction: Interaction, _: ui.Button[PromptView]) -> None:
        """Reject the prompt and invoke the rejection callback."""
        await interaction.response.edit_message(view=None)
        if self.on_reject is not None:
            await discord.utils.maybe_coroutine(self.on_reject, interaction)


def codeblock_wrapper(content: str, /, hljs: str = "") -> str:
    """Wrap text in a Markdown code block.

    Parameters
    ----------
    content: :class:`str`
        Text to wrap.
    hljs: :class:`str`
        Optional language identifier.

    Returns
    -------
    :class:`str`
        The Markdown code block.
    """
    if content.startswith("```") and content.endswith("```"):
        return codeblock_wrapper(clean_code(content), hljs)
    return f"```{hljs}\n" + content.strip("`").replace("``", "`\u200b`") + "```"


def clean_code(content: str, /) -> str:
    """Strip surrounding Markdown fences and remove the language header.

    Parameters
    ----------
    content: :class:`str`
        Text to clean.

    Returns
    -------
    :class:`str`
        The cleaned code text.
    """
    if content.startswith("```") and content.endswith("```"):
        return "\n".join(content.strip("`").split("\n")[1:])
    return content


def exception_emoji(exc: Exception | None, /) -> str:
    """Return an emoji representing an exception category.

    Parameters
    ----------
    exc: Optional[:class:`Exception`]
        Exception to categorize.

    Returns
    -------
    :class:`str`
        The Unicode emoji for the exception category.
    """
    if exc is None:
        return "\N{BALLOT BOX WITH CHECK}"
    if isinstance(exc, (EOFError, SyntaxError)):
        return "\N{ANGER SYMBOL}"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "\N{ALARM CLOCK}"
    if isinstance(exc, (NameError, AttributeError, ImportError)):
        return "\N{BLACK QUESTION MARK ORNAMENT}"
    if isinstance(exc, (IndexError, KeyError, TypeError, ValueError)):
        return "\N{HEAVY EXCLAMATION MARK SYMBOL}"
    if isinstance(exc, (AssertionError, ArithmeticError)):
        return "\N{EXCLAMATION QUESTION MARK}"
    return "\N{DOUBLE EXCLAMATION MARK}"


@overload
def format_exception(etype: type[Exception] | None, val: Exception | None, tb: TracebackType | None, /) -> str: ...


@overload
def format_exception(exception: Exception, /) -> str: ...


def format_exception(
    exception: Exception | type[Exception] | None, val: Exception | None = None, tb: TracebackType | None = None, /
) -> str:
    """Format an exception and its traceback as text.

    Parameters
    ----------
    exception: Union[:class:`Exception`, type[:class:`Exception`], None]
        An exception instance or exception type.
    val: Optional[:class:`Exception`]
        Exception value when passing separate traceback fields.
    tb: Optional[:class:`types.TracebackType`]
        Traceback to format.

    Returns
    -------
    :class:`str`
        The formatted traceback text.
    """
    if isinstance(exception, Exception):
        return "".join(traceback.format_exception(type(exception), exception, exception.__traceback__))
    return "".join(traceback.format_exception(exception, val, tb))


def _set_or_append(data: dict[str, list[Any]], item: Any, **allowed: type[Any] | tuple[type[Any], ...]) -> bool:
    modified = False
    for k, v in allowed.items():
        if not isinstance(item, v):
            continue
        modified = True
        if k in data:
            data[k].append(item)
        else:
            data[k] = [item]
    return modified


async def send(
    messageable: discord.abc.Messageable, /, *args: MessageableSendArgs | Any, **kwargs: Unpack[MessageableSendKwargs]
) -> discord.Message:
    """Send content, files, embeds, stickers, or existing Discord objects.

    Parameters
    ----------
    messageable: :class:`discord.abc.Messageable`
        Destination that receives the message.
    *args: :class:`typing.Any`
        Values to classify and include in the outgoing message.
    **kwargs: :class:`typing.Any`
        Keyword arguments forwarded to :meth:`discord.abc.Messageable.send`.

    Returns
    -------
    :class:`discord.Message`
        The sent Discord message.

    Raises
    ------
    :class:`discord.HTTPException`
        Raised when sending fails.
    """
    data: dict[str, Any] = {**kwargs}

    for arg in args:
        if _set_or_append(
            data, arg, embeds=discord.Embed, files=discord.File, stickers=(discord.GuildSticker, discord.StickerItem)
        ):
            continue
        data["content"] = arg if isinstance(arg, str) else repr(arg)

    return await messageable.send(**data)


async def dummy_ctx[ContextT: Context](
    ctx: ContextT,
    *,
    channel: discord.TextChannel | discord.Thread | None = None,
    roles: list[discord.Role] | None = None,
    **kwargs: Unpack[MessageUpdateEvent],
) -> ContextT:
    """Create a copied command context with optional message overrides.

    Parameters
    ----------
    ctx: :class:`discord.ext.commands.Context`
        Context to copy.
    channel: Optional[Union[:class:`discord.TextChannel`, :class:`discord.Thread`]]
        Channel override.
    roles: Optional[list[:class:`discord.Role`]]
        Roles associated with the copied context.
    **kwargs: :class:`typing.Any`
        Message update fields to apply to the copy.

    Returns
    -------
    :class:`discord.ext.commands.Context`
        The copied context.
    """
    author = kwargs.pop("author", ctx.author)
    channel = channel or ctx.channel  # type: ignore

    message: discord.Message = copy(ctx.message)
    message._update(kwargs)
    message.author = author or message.author  # type: ignore
    message.channel = channel or message.channel

    if isinstance(message.author, discord.Member) and roles:
        message.author._roles.extend(r.id for r in roles)

    return await ctx.bot.get_context(message, cls=type(ctx))
