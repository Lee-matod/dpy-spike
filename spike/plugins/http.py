# -*- coding: utf-8 -*-

"""
spike.plugins.http
~~~~~~~~~~~~~~~~~~

Make HTTP requests and display responses.

:copyright: Copyright 2022-present Lee (Lee-matod)
:license: MIT, see LICENSE for more details.
"""

from __future__ import annotations

import io
import json
import mimetypes
from typing import TYPE_CHECKING, Any, Literal

import aiohttp
import discord

from spike import root
from spike.paginators import PaginatorInterface, WrappedPaginator

if TYPE_CHECKING:
    from spike.types import Context


class HttpPlugin(root.Plugin):
    """Send HTTP requests and display their responses."""

    @root.component("http", parent="spike", aliases=("curl",))
    async def root_http(
        self, ctx: Context, method: Literal["get", "post"] | None, url: str, *, body: str | None = None
    ):
        """Send a GET or POST request.

        Uses the body or attachments as request data.

        Parameters
        ----------
        method: Literal["get", "post"]
            The HTTP method. Defaults to GET.
        url: :class:`str`
            The URL to send the request to.
        body: :class:`str`
            Optional request data, parsed as JSON when valid.
        """
        method = method or "get"
        while url.startswith("<") and url.endswith(">"):
            url = url[1:-1]

        kwargs: dict[str, Any] = {}

        for attachment in ctx.message.attachments:
            try:
                fd = (await attachment.read()).decode()
            except (discord.HTTPException, discord.NotFound, UnicodeDecodeError) as exc:
                await ctx.send(f"Unable to read attachment `{attachment.filename}`: {exc}")
                continue
            if attachment.filename.endswith(".json"):
                kwargs["json"] = fd
            else:
                kwargs["data"] = fd

        if body is not None:
            try:
                kwargs["json"] = json.loads(body)
            except json.JSONDecodeError:
                kwargs["data"] = body

        async with aiohttp.ClientSession() as session:
            try:
                response = await session.request(method, url, **kwargs)
            except aiohttp.InvalidURL as exc:
                return f"Invalid URL: {exc}"
            except aiohttp.ClientConnectionError as exc:
                return f"Failed to connect the client: {exc}"

            if not response.ok:
                return self._status_builder(response)

            if response.content_type == "application/json":
                try:
                    as_json = await response.json()
                except json.JSONDecodeError:
                    return "Received `application/json` content type header, but failed to decode JSON."
                paginator = WrappedPaginator("```json")
                lines = json.dumps(as_json, indent=2).splitlines()
                for line in lines:
                    paginator.add_line(line)
                interface = PaginatorInterface(paginator, owner=ctx.author)
                await interface.send_to(ctx, keep_up=True)
                return

            extension = mimetypes.guess_extension(response.content_type) or ".txt"
            try:
                buffer = await response.read()
            except Exception as exc:
                return f"Failed to read response: `{exc}`"

            with io.BytesIO() as fp:
                fp.write(buffer)
                fp.seek(0)
                return self._status_builder(response), discord.File(fp, f"response{extension}")

    def _status_builder(self, response: aiohttp.ClientResponse, /) -> str:
        docs = f"<https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/{response.status}>"
        return f"Received HTTP response [`{response.status} - {response.reason}`]({docs})."
