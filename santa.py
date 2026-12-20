"""Secret Santa for the points bot.

ste-s
  1. /santa post         posts the sign-up message with Join and Leave buttons.
  2. Members press Join (only people with the member role can).
  3. /santa draw         closes sign-ups and makes one shuffled loop
                         (A gifts B, B gifts C, ... back to A). Nobody gets themselves.
                         The sign-up message switches to a "See my person" button.
  4. Members press "See my person" any time to privately see who they're making a gift for.
  /santa status          shows who has joined (and, if you ask, the pairs). Only you see it.
  /santa reset           wipes the event so you can start over.

Everything is saved in santa.db next to bot.py, so restarts lose nothing.
"""
import os
import random
import sqlite3
import time

import discord
from discord import app_commands

EMBED_COLOR = 0xFF6EC7
ADMIN_ONLY = discord.Permissions(manage_guild=True)
DEFAULT_ROLE_ID = 1550806174847344690


def _role_id():
    value = os.getenv("SANTA_ROLE_ID", "").strip()
    return int(value) if value.isdigit() else DEFAULT_ROLE_ID


# ---------- storage ----------

def _conn():
    conn = sqlite3.connect(os.getenv("SANTA_DB", "santa.db"))
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS santa_entrants (user_id INTEGER PRIMARY KEY, joined_at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS santa_pairs (giver_id INTEGER PRIMARY KEY, receiver_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS santa_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)


def get_setting(key):
    with _conn() as c:
        row = c.execute("SELECT value FROM santa_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_setting(key, value):
    with _conn() as c:
        c.execute("INSERT INTO santa_settings (key, value) VALUES (?, ?) "
                  "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def entrants():
    with _conn() as c:
        return [r["user_id"] for r in c.execute("SELECT user_id FROM santa_entrants ORDER BY joined_at")]


def join(user_id):
    """True if newly joined, False if already in."""
    with _conn() as c:
        cur = c.execute("INSERT OR IGNORE INTO santa_entrants (user_id, joined_at) VALUES (?, ?)",
                        (user_id, int(time.time())))
        return cur.rowcount == 1


def leave(user_id):
    with _conn() as c:
        return c.execute("DELETE FROM santa_entrants WHERE user_id = ?", (user_id,)).rowcount == 1


def is_drawn():
    with _conn() as c:
        return c.execute("SELECT 1 FROM santa_pairs LIMIT 1").fetchone() is not None


def receiver_of(user_id):
    with _conn() as c:
        row = c.execute("SELECT receiver_id FROM santa_pairs WHERE giver_id = ?", (user_id,)).fetchone()
    return row["receiver_id"] if row else None


def all_pairs():
    with _conn() as c:
        return [(r["giver_id"], r["receiver_id"]) for r in c.execute("SELECT * FROM santa_pairs")]


def make_loop(user_ids, rng=random):
    """One shuffled loop: each person gives to the next, the last gives to the first.
    With 2+ people nobody ever gets themselves, and everyone gives once and gets once."""
    order = list(user_ids)
    rng.shuffle(order)
    return [(order[i], order[(i + 1) % len(order)]) for i in range(len(order))]


def save_pairs(pairs):
    with _conn() as c:
        c.execute("DELETE FROM santa_pairs")
        c.executemany("INSERT INTO santa_pairs (giver_id, receiver_id) VALUES (?, ?)", pairs)


def reset():
    with _conn() as c:
        c.execute("DELETE FROM santa_entrants")
        c.execute("DELETE FROM santa_pairs")
        c.execute("DELETE FROM santa_settings")


# ---------- the public message ----------

def signup_embed():
    count = len(entrants())
    embed = discord.Embed(
        title="HAVINGFUN Secret Santa",
        description=(
            "Press **Join** to sign up. When sign-ups close, the bot secretly gives you one member "
            "to make an edit for (longer than 7 seconds, built around something they love).\n\n"
            "Everyone who takes part gets **7 points** and a secret present.\n\n"
            "Fun-chan is wrapping boxes already (^_^)"),
        color=EMBED_COLOR)
    embed.set_footer(text=f"{count} joined so far")
    return embed


def drawn_embed():
    count = len(all_pairs())
    embed = discord.Embed(
        title="HAVINGFUN Secret Santa",
        description=(
            "Sign-ups are closed and names are drawn!\n\n"
            "Press **See my person** to find out who you're making a gift for. "
            "Only you can see the answer, and you can press it again any time. Keep it secret (^_-)"),
        color=EMBED_COLOR)
    embed.set_footer(text=f"{count} Santas")
    return embed


async def _refresh_message(client):
    """Update the posted sign-up message (count, or the switch to See my person)."""
    channel_id, message_id = get_setting("channel_id"), get_setting("message_id")
    if not channel_id or not message_id:
        return
    channel = client.get_channel(int(channel_id))
    if channel is None:
        return
    try:
        message = channel.get_partial_message(int(message_id))
        if is_drawn():
            await message.edit(embed=drawn_embed(), view=RevealView())
        else:
            await message.edit(embed=signup_embed(), view=SignupView())
    except discord.HTTPException as e:
        print(f"Secret Santa: couldn't update the sign-up message: {e}")


def _has_role(member):
    return isinstance(member, discord.Member) and any(r.id == _role_id() for r in member.roles)


def _reply(interaction, text):
    return interaction.response.send_message(text, ephemeral=True)


# ---------- buttons (they keep working after restarts) ----------

class SignupView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Join", style=discord.ButtonStyle.success, custom_id="santa:join")
    async def join_button(self, interaction: discord.Interaction, _button):
        if is_drawn():
            await _reply(interaction, "Sign-ups are closed, names are already drawn.")
            return
        if not _has_role(interaction.user):
            await _reply(interaction, "Sorry, Secret Santa is for HAVINGFUN members only.")
            return
        if join(interaction.user.id):
            await _reply(interaction, "You're in! Fun-chan will tell you your person once sign-ups close (^_^)")
            await _refresh_message(interaction.client)
        else:
            await _reply(interaction, "You're already signed up. Press **Leave** if you changed your mind.")

    @discord.ui.button(label="Leave", style=discord.ButtonStyle.secondary, custom_id="santa:leave")
    async def leave_button(self, interaction: discord.Interaction, _button):
        if is_drawn():
            await _reply(interaction, "Names are already drawn, so you can't leave from here. Message tthree.")
            return
        if leave(interaction.user.id):
            await _reply(interaction, "You've left Secret Santa. Press **Join** to come back.")
            await _refresh_message(interaction.client)
        else:
            await _reply(interaction, "You weren't signed up.")


class RevealView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="See my person", style=discord.ButtonStyle.primary,
                       emoji="\N{WRAPPED PRESENT}", custom_id="santa:reveal")
    async def reveal_button(self, interaction: discord.Interaction, _button):
        receiver_id = receiver_of(interaction.user.id)
        if receiver_id is None:
            await _reply(interaction, "You didn't sign up for this Secret Santa, so you have no person.")
            return
        member = interaction.guild.get_member(receiver_id) if interaction.guild else None
        user = member or await interaction.client.fetch_user(receiver_id)
        embed = discord.Embed(
            title=f"You're making a gift for {discord.utils.escape_markdown(user.display_name)}!",
            description=f"{user.mention} (@{discord.utils.escape_markdown(user.name)})\n\n"
                        "Make them an edit longer than 7 seconds about something they love. Shh (^_-)",
            color=EMBED_COLOR)
        embed.set_thumbnail(url=user.display_avatar.url)
        # mention inside an ephemeral embed never pings anyone
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ---------- /santa (admins) ----------

santa_group = app_commands.Group(name="santa", description="Run Secret Santa", default_permissions=ADMIN_ONLY)


@santa_group.command(name="post", description="Post the Secret Santa sign-up message in this channel")
async def santa_post(interaction: discord.Interaction):
    if is_drawn():
        embed, view = drawn_embed(), RevealView()
    else:
        embed, view = signup_embed(), SignupView()
    await interaction.response.send_message("Posted!", ephemeral=True)
    message = await interaction.channel.send(embed=embed, view=view)
    set_setting("channel_id", str(message.channel.id))
    set_setting("message_id", str(message.id))


@santa_group.command(name="draw", description="Close sign-ups and secretly assign everyone a person")
async def santa_draw(interaction: discord.Interaction):
    if is_drawn():
        await _reply(interaction, "Names are already drawn. Use `/santa reset` first if you really want to start over.")
        return
    guild = interaction.guild
    joined = entrants()
    # Drop anyone who left the server or lost the member role since joining.
    still_here = [uid for uid in joined if _has_role(guild.get_member(uid))]
    dropped = [uid for uid in joined if uid not in still_here]
    if len(still_here) < 2:
        await _reply(interaction, f"Only {len(still_here)} eligible people have joined. You need at least 2 (3+ keeps it secret).")
        return
    save_pairs(make_loop(still_here))
    for uid in dropped:
        leave(uid)
    text = f"Drawn! {len(still_here)} Santas are matched in one loop. The sign-up message now has a **See my person** button."
    if dropped:
        text += "\nLeft out (no longer in the server or no member role): " + ", ".join(f"<@{u}>" for u in dropped)
    if not get_setting("message_id"):
        text += "\nThere's no sign-up message posted. Run `/santa post` to post the See my person button."
    await _reply(interaction, text)
    await _refresh_message(interaction.client)


@santa_group.command(name="status", description="See who has joined Secret Santa (only you see this)")
@app_commands.describe(show_pairs="Also show who is gifting whom (spoilers!)")
async def santa_status(interaction: discord.Interaction, show_pairs: bool = False):
    embed = discord.Embed(title="Secret Santa status", color=EMBED_COLOR)
    if is_drawn():
        pairs = all_pairs()
        embed.description = f"Names drawn. **{len(pairs)}** Santas."
        if show_pairs:
            lines = [f"<@{g}> → <@{r}>" for g, r in pairs]
            embed.add_field(name="Pairs", value="\n".join(lines)[:1024], inline=False)
        else:
            embed.add_field(name="Santas", value=", ".join(f"<@{g}>" for g, _ in pairs)[:1024], inline=False)
    else:
        joined = entrants()
        embed.description = f"Sign-ups open. **{len(joined)}** joined."
        if joined:
            embed.add_field(name="Joined", value=", ".join(f"<@{u}>" for u in joined)[:1024], inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@santa_group.command(name="reset", description="Wipe sign-ups and pairs to start a new Secret Santa")
@app_commands.describe(confirm="Type RESET to confirm")
async def santa_reset(interaction: discord.Interaction, confirm: str):
    if confirm != "RESET":
        await _reply(interaction, "Nothing changed. Type `RESET` in the confirm box to wipe everything.")
        return
    # Take the buttons off the old message so nobody presses a stale one.
    channel_id, message_id = get_setting("channel_id"), get_setting("message_id")
    reset()
    if channel_id and message_id:
        channel = interaction.client.get_channel(int(channel_id))
        if channel:
            try:
                await channel.get_partial_message(int(message_id)).edit(view=None)
            except discord.HTTPException:
                pass
    await _reply(interaction, "Secret Santa wiped. Run `/santa post` to start a new one.")


def setup(bot):
    """Call from setup_hook, before the command sync."""
    init_db()
    bot.tree.add_command(santa_group)
    bot.add_view(SignupView())
    bot.add_view(RevealView())
