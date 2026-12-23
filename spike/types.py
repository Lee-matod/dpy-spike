# -*- coding: utf-8 -*-

"""
spike.types
~~~~~~~~~~~

Shared types for the extension.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from typing import Any, Coroutine, Sequence, TypedDict

import discord
from discord import ui
from discord.ext import commands

type Bot = commands.Bot | commands.AutoShardedBot
type Context = commands.Context[Bot]
type Interaction = discord.Interaction[Bot]

type Coro[T] = Coroutine[Any, Any, T]

type MessageableSendArgs = str | discord.Embed | discord.File | discord.GuildSticker | discord.StickerItem


class MessageableSendKwargs(TypedDict, total=False):
    tts: bool
    nonce: int
    delete_after: float
    allowed_mentions: discord.AllowedMentions
    reference: discord.Message | discord.MessageReference | discord.PartialMessage
    mention_author: bool
    suppress_embeds: bool
    silent: bool

    view: ui.View | ui.LayoutView
    poll: discord.Poll


class MessageableSendKwargsFull(MessageableSendKwargs, total=False):
    content: str
    embed: discord.Embed
    embeds: Sequence[discord.Embed]
    file: discord.File
    files: Sequence[discord.File]
    stickers: Sequence[discord.GuildSticker | discord.StickerItem]
