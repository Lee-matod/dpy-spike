# spike

A debugging and testing extension for discord.py.

discord.py github: https://github.com/Rapptz/discord.py  
discord.py docs: https://discordpy.readthedocs.io/en/latest/index.html

****

## installation

Python 3.12 or higher is required. To install the extension, simply execute the following command depending on what
operating system you use.

**Windows**

```shell
py -3 -m pip install -U git+https://github.com/Lee-matod/dpy-spike
```

**MacOS/Linux**

```shell
python3 -m pip install -U git+https://github.com/Lee-matod/dpy-spike
```

## setup

```python
from discord.ext import commands

bot = commands.Bot(command_prefix=..., intents=...)

@bot.event
async def setup_hook() -> None:
    await bot.load_extension("spike")

bot.run("[token]")
```

If you're subclassing
[discord.ext.commands.Bot](https://discordpy.readthedocs.io/en/stable/ext/commands/api.html#discord.ext.commands.Bot):

```python
from discord.ext import commands

class Bot(commands.Bot):
    async def setup_hook(self) -> None:
        await self.load_extension("spike")

bot = Bot(...)
bot.run("[token]")
```