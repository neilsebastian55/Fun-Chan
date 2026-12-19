"""Sends the points leaderboard to the HAVINGFUN website.

The site keeps its own copy of the standings. Every time points change (and once
on startup, and every 15 minutes in case names or avatars changed), this posts the
full board to https://havingfun.h2hf.workers.dev/api/points/sync.

Add to .env:
    WEBSITE_SYNC_URL=https://havingfun.h2hf.workers.dev/api/points/sync
    WEBSITE_SYNC_TOKEN=<the same value you gave `npx wrangler secret put POINTS_SYNC_TOKEN`>
    WEBSITE_MEMBER_ROLE_ID=1550806174847344690   (people with this role show as members)
Leave them out and the bot works exactly as before.
"""
import os

import aiohttp  # installed with discord.py
import discord

import db

async def _row(bot, guild, user_id, total, role_id):
    member = guild.get_member(user_id) if guild else None
    if member:
        return {"user_id": str(user_id), "name": member.display_name,
                "points": total, "avatar": member.display_avatar.replace(size=128).url,
                "member": bool(role_id) and any(r.id == role_id for r in member.roles)}
    try:
        user = await bot.fetch_user(user_id)
        return {"user_id": str(user_id), "name": user.display_name,
                "points": total, "avatar": user.display_avatar.replace(size=128).url, "member": False}
    except discord.HTTPException:
        return {"user_id": str(user_id), "name": f"Unknown user ({user_id})", "points": total, "avatar": None, "member": False}


async def push(bot, guild_id):
    """Post the whole leaderboard to the website. Never raises: a website outage can't break the bot."""
    # Read here, not at import: bot.py loads .env after its imports.
    url = os.getenv("WEBSITE_SYNC_URL", "").strip()
    token = os.getenv("WEBSITE_SYNC_TOKEN", "").strip()
    if not url or not token:
        return
    role = os.getenv("WEBSITE_MEMBER_ROLE_ID", "").strip()
    role_id = int(role) if role.isdigit() else None
    try:
        guild = bot.get_guild(guild_id)
        rows = [await _row(bot, guild, user_id, total, role_id) for _rank, user_id, total in db.ranked()]
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url,
                json=rows,
                headers={"Authorization": f"Bearer {token}"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    print(f"Website sync failed: HTTP {resp.status} {await resp.text()}")
    except Exception as e:  # noqa: BLE001
        print(f"Website sync failed: {e}")
