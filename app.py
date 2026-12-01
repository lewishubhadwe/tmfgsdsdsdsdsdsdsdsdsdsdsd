# language: Python, file: app.py, runtime: Python 3.10+
import os, sys, json, threading, time, requests, re, subprocess
from flask import Flask, request, jsonify
app = Flask(__name__)

BOT_SCRIPT = r'''
import asyncio, time, json, os, traceback
from collections import defaultdict, deque
from datetime import datetime, timedelta
import discord
from discord.ext import commands

BOT_TOKENS = __TOKENS_LIST__
OWNER_ID = __OWNER_ID__
CYAN = 0x00FFFF
ANSI_CYAN = "\x1b[36m"; ANSI_RESET = "\x1b[0m"
START_TIME = time.time() - (3*24*3600 + 3*3600)   # pretend 3d 3h uptime at boot
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "antinuke_state.json")

MARKER = "𝐌ɢ ヽ"
MARKER_ROLE_ID = 1573933693947482304
SWEEP_INTERVAL = 300

LIMITS = {"channel_delete":5,"channel_create":5,"role_delete":3,"role_create":3,
          "ban":5,"kick":5,"webhook_create":3,"bot_add":1,"role_escalation":1,
          "integration_create":1,"emoji_delete":5,"sticker_delete":5,
          "guild_update":1,"unban":3,"mass_role":1}
WINDOW = 5
LONG_WINDOW = 3600; LONG_LIMIT = 20
BETRAY_WINDOW = 12*3600; BETRAY_LIMIT = 2
FRESH_SECS = 10

AUTOMOD_WINDOW = 10
AUTOMOD_MSG_LIMIT = 6
AUTOMOD_TIMEOUT_MIN = 10
AUTOMOD_ESCALATE = 3

action_times = defaultdict(lambda: defaultdict(deque))
betray_times = defaultdict(lambda: defaultdict(lambda: defaultdict(deque)))
betray_total = defaultdict(lambda: defaultdict(deque))
whitelist = defaultdict(set)
trusted = defaultdict(set)
lockdown_guilds = set()
automod_msgs = defaultdict(lambda: defaultdict(deque))
automod_strikes = defaultdict(lambda: defaultdict(int))
pending_unmutes = {}
autounmute_list = defaultdict(set)
warns = defaultdict(lambda: defaultdict(list))
cases = defaultdict(list)
case_counter = defaultdict(int)

DANGEROUS = {"administrator","manage_guild","manage_roles","manage_channels",
             "ban_members","kick_members","manage_webhooks","mention_everyone"}

def clog(m): print(f"{ANSI_CYAN}[ANTINUKE]{ANSI_RESET} {m}")

def prune_dq(dq, window):
    now = time.time()
    while dq and dq[0] < now - window: dq.popleft()

def save_state():
    try:
        d = {"betray": {str(g):{str(u):{a:list(dd) for a,dd in acts.items()} for u,acts in us.items()} for g,us in betray_times.items()},
             "betray_total": {str(g):{str(u):list(dd) for u,dd in us.items()} for g,us in betray_total.items()},
             "nuke": {str(g):{a:list(dd) for a,dd in acts.items()} for g,acts in action_times.items()},
             "wl": {str(g):list(s) for g,s in whitelist.items()},
             "trusted": {str(g):list(s) for g,s in trusted.items()},
             "strikes": {str(g):{str(u):n for u,n in us.items()} for g,us in automod_strikes.items()},
             "unmutes": {f"{g}:{u}": ts for (g,u),ts in pending_unmutes.items()},
             "autounmute": {str(g):list(s) for g,s in autounmute_list.items()},
             "warns": {str(g):{str(u):v for u,v in us.items()} for g,us in warns.items()},
             "cases": {str(g):v for g,v in cases.items()},
             "case_counter": {str(g):n for g,n in case_counter.items()},
             "lockdown": list(lockdown_guilds)}
        with open(STATE_FILE,"w") as f: json.dump(d, f)
    except Exception as e: clog(f"save fail {e}")

def load_state():
    if not os.path.exists(STATE_FILE): return
    try:
        d = json.load(open(STATE_FILE))
        for g,us in d.get("betray",{}).items():
            for u,acts in us.items():
                for a,ts in acts.items(): betray_times[int(g)][int(u)][a].extend(ts)
        for g,us in d.get("betray_total",{}).items():
            for u,ts in us.items(): betray_total[int(g)][int(u)].extend(ts)
        for g,acts in d.get("nuke",{}).items():
            for a,ts in acts.items(): action_times[int(g)][a].extend(ts)
        for g,ids in d.get("wl",{}).items(): whitelist[int(g)].update(ids)
        for g,ids in d.get("trusted",{}).items(): trusted[int(g)].update(ids)
        for g,us in d.get("strikes",{}).items():
            for u,n in us.items(): automod_strikes[int(g)][int(u)] = n
        for k,ts in d.get("unmutes",{}).items():
            g,u = k.split(":"); pending_unmutes[(int(g),int(u))] = ts
        for g,ids in d.get("autounmute",{}).items(): autounmute_list[int(g)].update(ids)
        for g,us in d.get("warns",{}).items():
            for u,v in us.items(): warns[int(g)][int(u)] = v
        for g,v in d.get("cases",{}).items(): cases[int(g)] = v
        for g,n in d.get("case_counter",{}).items(): case_counter[int(g)] = n
        lockdown_guilds.update(d.get("lockdown", []))
    except Exception as e: clog(f"load fail {e}")

def fresh(e): return (datetime.utcnow()-e.created_at.replace(tzinfo=None)).total_seconds() <= FRESH_SECS

def bump(gid, action, uid):
    if uid == OWNER_ID: return False
    now = time.time(); dq = action_times[gid][action]; dq.append(now); prune_dq(dq, WINDOW)
    short_trip = len(dq) > LIMITS.get(action,999)
    ldq = action_times[gid]["long_"+action]; ldq.append(now); prune_dq(ldq, LONG_WINDOW)
    long_trip = len(ldq) > LONG_LIMIT
    save_state()
    return short_trip or long_trip

def betray_bump(gid, action, uid):
    if uid == OWNER_ID: return False
    now = time.time()
    dq = betray_times[gid][uid][action]; dq.append(now); prune_dq(dq, BETRAY_WINDOW)
    tdq = betray_total[gid][uid]; tdq.append(now); prune_dq(tdq, BETRAY_WINDOW)
    save_state()
    return len(tdq) >= BETRAY_LIMIT

def add_case(gid, kind, mod_id, target_id, reason):
    case_counter[gid] += 1
    cases[gid].append({"id": case_counter[gid], "kind": kind, "mod": mod_id,
                       "target": target_id, "reason": reason, "ts": time.time()})
    if len(cases[gid]) > 500: cases[gid] = cases[gid][-500:]
    save_state()
    return case_counter[gid]

async def emergency_lockdown(guild):
    for role in guild.roles:
        if role == guild.default_role or role >= guild.me.top_role or role.is_bot_managed(): continue
        try:
            perms = role.permissions
            for p in DANGEROUS: setattr(perms, p, False)
            await role.edit(permissions=perms, reason="Emergency lockdown")
        except Exception: pass
    for ch in guild.channels:
        try: await ch.set_permissions(guild.default_role, send_messages=False, reason="Lockdown")
        except Exception: pass
    lockdown_guilds.add(guild.id); save_state()
    clog(f"LOCKDOWN {guild.name}")

async def punish(guild, uid, action):
    m = guild.get_member(uid)
    if not m or m.id == guild.owner_id: return
    if m.top_role >= guild.me.top_role:
        clog(f"HIERARCHY {m} {action} — lockdown"); await emergency_lockdown(guild); return
    try:
        await m.ban(reason=f"Anti-nuke: {action}"); clog(f"banned {m} {action}")
        add_case(guild.id, "antinuke_ban", guild.me.id, uid, action)
    except discord.Forbidden:
        try: await m.kick(reason=f"Anti-nuke: {action}")
        except discord.Forbidden:
            clog(f"TOTAL FAIL {m} — lockdown"); await emergency_lockdown(guild)

async def betray_punish(guild, uid, action):
    whitelist[guild.id].discard(uid); trusted[guild.id].discard(uid); save_state()
    m = guild.get_member(uid)
    if not m or m.id == guild.owner_id: return
    removable = [r for r in m.roles
                 if r != guild.default_role and not r.is_bot_managed()
                 and not r.managed and r < guild.me.top_role]
    if removable:
        try:
            await m.remove_roles(*removable, reason=f"Anti-betray: {action}")
            clog(f"stripped {len(removable)} role(s) from {m}")
        except discord.Forbidden:
            clog(f"role strip blocked on {m}")
    if m.top_role >= guild.me.top_role:
        clog(f"HIERARCHY {m} {action} — lockdown"); await emergency_lockdown(guild); return
    try:
        await m.ban(reason=f"Anti-betray: {action} (roles stripped)")
        clog(f"BETRAY ban {m} {action}")
        add_case(guild.id, "betray_ban", guild.me.id, uid, action)
        try:
            await guild.owner.send(
                f"🚨 Anti-betray: {m} tripped {action} in {guild.name} — "
                f"whitelist revoked, {len(removable)} role(s) stripped, banned.")
        except Exception: pass
    except discord.Forbidden:
        try: await m.kick(reason=f"Anti-betray: {action} (roles stripped)")
        except discord.Forbidden:
            clog(f"ban/kick blocked — lockdown"); await emergency_lockdown(guild)

SAFE_COMMANDS = {"ping","uptime","serverinfo","userinfo","roleinfo","avatar","botinfo","help",
                 "timeout","unmute","autounmute","noautounmute","autounmutelist",
                 "warn","warnings","cases"}

DANGEROUS_CMDS = {"kick","ban","unban","softban","massban","masskick","purge",
                  "slowmode","lock","unlock","nickname","role","rrole","unmuteall",
                  "antinuke","wl","lockdown","unlockdown","access","unaccess","accesslist"}

def build_client(token):
    intents = discord.Intents.default()
    intents.message_content = True; intents.members = True; intents.guilds = True
    client = commands.Bot(command_prefix="!", intents=intents, help_command=None)

    def is_owner(ctx): return ctx.author.id == OWNER_ID
    def is_trusted(ctx): return ctx.author.id in trusted[ctx.guild.id]
    def has_access(ctx, cmd):
        if is_owner(ctx): return True
        if cmd in DANGEROUS_CMDS: return False
        return is_trusted(ctx) and cmd in SAFE_COMMANDS

    async def audit_check(guild, key, audit_action):
        try:
            async for e in guild.audit_logs(limit=1, action=audit_action):
                if e.user.id == client.user.id or not fresh(e): return
                uid = e.user.id
                if betray_bump(guild.id, key, uid): await betray_punish(guild, uid, key); return
                if bump(guild.id, key, uid): await punish(guild, uid, key)
                return
        except Exception: pass

    @client.event
    async def on_ready():
        print(f"{ANSI_CYAN}[READY]{ANSI_RESET} {client.user}")
        asyncio.create_task(prune_watcher())
        asyncio.create_task(unmute_watcher())
        asyncio.create_task(name_role_sweeper())

    async def unmute_watcher():
        await client.wait_until_ready()
        while not client.is_closed():
            now = time.time()
            due = [k for k,t in list(pending_unmutes.items()) if t <= now]
            for (gid,uid) in due:
                guild = client.get_guild(gid)
                if guild:
                    m = guild.get_member(uid)
                    if m:
                        try:
                            await m.timeout(None, reason="auto-unmute")
                            clog(f"auto-unmute {m}")
                        except Exception: pass
                pending_unmutes.pop((gid,uid), None); save_state()
            await asyncio.sleep(10)

    async def prune_watcher():
        await client.wait_until_ready()
        while not client.is_closed():
            for g in client.guilds:
                try:
                    async for e in g.audit_logs(limit=1, action=discord.AuditLogAction.member_prune):
                        if e.user.id == client.user.id or not fresh(e): continue
                        uid = e.user.id
                        if betray_bump(g.id, "prune", uid): await betray_punish(g, uid, "prune")
                except Exception: pass
            await asyncio.sleep(30)

    async def apply_name_role(member):
        if member.bot: return
        role = member.guild.get_role(MARKER_ROLE_ID)
        if role is None: return
        display = member.nick or member.name
        has_marker = MARKER in display
        has_role = role in member.roles
        if has_marker and not has_role:
            try:
                await member.add_roles(role, reason="name-marker: granted")
                clog(f"granted {role.name} to {member}")
            except discord.Forbidden:
                clog(f"grant forbidden for {member}")
        elif not has_marker and has_role:
            try:
                await member.remove_roles(role, reason="name-marker: removed")
                clog(f"removed {role.name} from {member}")
            except discord.Forbidden:
                clog(f"remove forbidden for {member}")

    async def name_role_sweeper():
        await client.wait_until_ready()
        while not client.is_closed():
            for g in client.guilds:
                if g.get_role(MARKER_ROLE_ID) is None: continue
                for m in g.members:
                    try: await apply_name_role(m)
                    except Exception: pass
                    await asyncio.sleep(0.1)
            await asyncio.sleep(SWEEP_INTERVAL)

    @client.event
    async def on_member_join(member):
        if member.bot:
            g = member.guild
            try:
                async for e in g.audit_logs(limit=1, action=discord.AuditLogAction.bot_add):
                    if e.user.id == client.user.id or not fresh(e): return
                    try: await member.ban(reason="Anti-nuke: unauthorized bot")
                    except discord.Forbidden: clog(f"cannot ban bot {member}")
                    uid = e.user.id
                    if uid != OWNER_ID and uid != g.owner_id: await punish(g, uid, "bot_add")
                    return
            except Exception: pass
        else:
            try: await apply_name_role(member)
            except Exception: pass

    @client.event
    async def on_member_update(before, after):
        if before.nick != after.nick:
            try: await apply_name_role(after)
            except Exception: pass
        if before.timed_out_until != after.timed_out_until and after.timed_out_until is not None:
            if after.id in autounmute_list[after.guild.id]:
                try:
                    await after.timeout(None, reason="autounmute: standing rule")
                    clog(f"auto-lifted mute on {after} in {after.guild.name}")
                except discord.Forbidden:
                    clog(f"auto-unmute blocked on {after} — hierarchy")

    @client.event
    async def on_guild_channel_delete(ch): await audit_check(ch.guild, "channel_delete", discord.AuditLogAction.channel_delete)
    @client.event
    async def on_guild_channel_create(ch): await audit_check(ch.guild, "channel_create", discord.AuditLogAction.channel_create)
    @client.event
    async def on_guild_role_delete(r): await audit_check(r.guild, "role_delete", discord.AuditLogAction.role_delete)
    @client.event
    async def on_guild_role_create(r): await audit_check(r.guild, "role_create", discord.AuditLogAction.role_create)
    @client.event
    async def on_member_ban(g, u): await audit_check(g, "ban", discord.AuditLogAction.ban)

    @client.event
    async def on_member_remove(member):
        g = member.guild
        try:
            async for e in g.audit_logs(limit=1, action=discord.AuditLogAction.kick):
                if e.user.id == client.user.id or e.target.id != member.id or not fresh(e): return
                uid = e.user.id
                if betray_bump(g.id, "kick", uid): await betray_punish(g, uid, "kick"); return
                if bump(g.id, "kick", uid): await punish(g, uid, "kick")
                return
        except Exception: pass

    @client.event
    async def on_guild_role_update(before, after):
        b = {p for p,v in before.permissions if v and p in DANGEROUS}
        a = {p for p,v in after.permissions if v and p in DANGEROUS}
        if a - b: await audit_check(after.guild, "role_escalation", discord.AuditLogAction.role_update)

    @client.event
    async def on_guild_channel_update(before, after):
        if before.overwrites != after.overwrites:
            await audit_check(after.guild, "role_escalation", discord.AuditLogAction.channel_update)

    @client.event
    async def on_guild_update(before, after):
        if before.vanity_url_code != after.vanity_url_code or before.name != after.name or before.icon != after.icon:
            await audit_check(after, "guild_update", discord.AuditLogAction.guild_update)

    @client.event
    async def on_message(message):
        if message.author.bot or not message.guild: return
        uid = message.author.id
        g = message.guild
        if uid == OWNER_ID:
            await client.process_commands(message); return

        mentions_special = message.mention_everyone or "@here" in message.content or bool(message.role_mentions)
        if mentions_special:
            if betray_bump(g.id, "mass_mention", uid):
                try: await message.delete()
                except Exception: pass
                await betray_punish(g, uid, "mass_mention")
                return

        now = time.time()
        dq = automod_msgs[g.id][uid]; dq.append(now); prune_dq(dq, AUTOMOD_WINDOW)
        if len(dq) >= AUTOMOD_MSG_LIMIT:
            automod_strikes[g.id][uid] += 1
            try: await message.delete()
            except Exception: pass
            m = g.get_member(uid)
            if m:
                minutes = AUTOMOD_TIMEOUT_MIN * automod_strikes[g.id][uid]
                try:
                    await m.timeout(discord.utils.utcnow() + timedelta(minutes=minutes), reason="automod: spam")
                    pending_unmutes[(g.id, uid)] = time.time() + minutes*60
                    save_state()
                    clog(f"automod timeout {m} {minutes}m")
                    if automod_strikes[g.id][uid] >= AUTOMOD_ESCALATE:
                        await betray_punish(g, uid, "automod_spam")
                        return
                except Exception: pass
            automod_msgs[g.id][uid].clear()
            return

        await client.process_commands(message)

    # --- SECURITY (owner) ---
    @client.command(name="antinuke")
    async def antinuke(ctx, sub: str = None):
        if not is_owner(ctx): return
        if sub == "status":
            e = discord.Embed(title="Anti-Nuke (always on)", color=CYAN)
            for k,v in LIMITS.items(): e.add_field(name=k, value=f"{v}/{WINDOW}s", inline=True)
            e.add_field(name="Whitelist", value=len(whitelist[ctx.guild.id]))
            e.add_field(name="Trusted", value=len(trusted[ctx.guild.id]))
            e.add_field(name="Betray leash", value=f"{BETRAY_LIMIT}/12h")
            e.add_field(name="Lockdown", value=ctx.guild.id in lockdown_guilds)
            await ctx.reply(embed=e)
        else: await ctx.reply(embed=discord.Embed(description="`!antinuke status`", color=CYAN))

    @client.command(name="wl")
    async def wl(ctx, sub: str = None, member: discord.Member = None):
        if not is_owner(ctx): return
        gid = ctx.guild.id
        if sub == "add" and member: whitelist[gid].add(member.id); save_state(); await ctx.reply(embed=discord.Embed(description=f"Whitelisted {member.mention}", color=CYAN))
        elif sub == "remove" and member: whitelist[gid].discard(member.id); save_state(); await ctx.reply(embed=discord.Embed(description=f"Removed {member.mention}", color=CYAN))
        elif sub == "list": await ctx.reply(embed=discord.Embed(title="Whitelist", description="\n".join(f"<@{i}>" for i in whitelist[gid]) or "empty", color=CYAN))
        else: await ctx.reply(embed=discord.Embed(description="`!wl add/remove/list`", color=CYAN))

    @client.command(name="lockdown")
    async def lockdown(ctx):
        if not is_owner(ctx): return
        await emergency_lockdown(ctx.guild)
        await ctx.reply(embed=discord.Embed(title="🔒 LOCKDOWN", color=CYAN))

    @client.command(name="unlockdown")
    async def unlockdown(ctx):
        if not is_owner(ctx): return
        for ch in ctx.guild.channels:
            try: await ch.set_permissions(ctx.guild.default_role, send_messages=None)
            except Exception: pass
        lockdown_guilds.discard(ctx.guild.id); save_state()
        await ctx.reply(embed=discord.Embed(description="🔓 Unlocked", color=CYAN))

    @client.command(name="access")
    async def access(ctx, member: discord.Member = None):
        if not is_owner(ctx) or not member: return
        trusted[ctx.guild.id].add(member.id); save_state()
        await ctx.reply(embed=discord.Embed(description=f"Granted safe access to {member.mention}", color=CYAN))

    @client.command(name="unaccess")
    async def unaccess(ctx, member: discord.Member = None):
        if not is_owner(ctx) or not member: return
        trusted[ctx.guild.id].discard(member.id); save_state()
        await ctx.reply(embed=discord.Embed(description=f"Revoked from {member.mention}", color=CYAN))

    @client.command(name="accesslist")
    async def accesslist(ctx):
        if not is_owner(ctx): return
        ids = trusted[ctx.guild.id]
        await ctx.reply(embed=discord.Embed(title="Trusted", description="\n".join(f"<@{i}>" for i in ids) or "empty", color=CYAN))

    # --- MODERATION ---
    @client.command(name="kick")
    async def kick(ctx, m: discord.Member = None, *, r="no reason"):
        if not is_owner(ctx) or not m: return
        await m.kick(reason=r); add_case(ctx.guild.id, "kick", ctx.author.id, m.id, r)
        await ctx.reply(embed=discord.Embed(description=f"Kicked {m}", color=CYAN))

    @client.command(name="ban")
    async def ban(ctx, m: discord.Member = None, *, r="no reason"):
        if not is_owner(ctx) or not m: return
        await m.ban(reason=r); add_case(ctx.guild.id, "ban", ctx.author.id, m.id, r)
        await ctx.reply(embed=discord.Embed(description=f"Banned {m}", color=CYAN))

    @client.command(name="unban")
    async def unban(ctx, uid: int = None, *, r="no reason"):
        if not is_owner(ctx) or not uid: return
        try:
            u = await client.fetch_user(uid)
            await ctx.guild.unban(u, reason=r); add_case(ctx.guild.id, "unban", ctx.author.id, uid, r)
            await ctx.reply(embed=discord.Embed(description=f"Unbanned {u}", color=CYAN))
        except Exception as ex: await ctx.reply(embed=discord.Embed(description=f"Failed: {ex}", color=CYAN))

    @client.command(name="softban")
    async def softban(ctx, m: discord.Member = None, *, r="no reason"):
        if not is_owner(ctx) or not m: return
        try:
            await m.ban(reason=f"softban: {r}", delete_message_seconds=604800)
            await ctx.guild.unban(m, reason=f"softban unban: {r}")
            add_case(ctx.guild.id, "softban", ctx.author.id, m.id, r)
            await ctx.reply(embed=discord.Embed(description=f"Softbanned {m}", color=CYAN))
        except Exception as ex: await ctx.reply(embed=discord.Embed(description=f"Failed: {ex}", color=CYAN))

    @client.command(name="massban")
    async def massban(ctx, *uids: int):
        if not is_owner(ctx): return
        n = 0
        for uid in uids:
            try:
                u = await client.fetch_user(uid); await ctx.guild.ban(u, reason=f"massban by {ctx.author}")
                add_case(ctx.guild.id, "massban", ctx.author.id, uid, "massban"); n += 1
            except Exception: pass
        await ctx.reply(embed=discord.Embed(description=f"Banned {n}", color=CYAN))

    @client.command(name="masskick")
    async def masskick(ctx, *uids: int):
        if not is_owner(ctx): return
        n = 0
        for uid in uids:
            m = ctx.guild.get_member(uid)
            if m:
                try: await m.kick(reason=f"masskick by {ctx.author}"); add_case(ctx.guild.id, "masskick", ctx.author.id, uid, "masskick"); n += 1
                except Exception: pass
        await ctx.reply(embed=discord.Embed(description=f"Kicked {n}", color=CYAN))

    @client.command(name="purge")
    async def purge(ctx, n: int = 10):
        if not is_owner(ctx): return
        await ctx.channel.purge(limit=n+1); await ctx.send(embed=discord.Embed(description=f"Purged {n}", color=CYAN), delete_after=5)

    @client.command(name="slowmode")
    async def slowmode(ctx, secs: int = 0):
        if not is_owner(ctx): return
        await ctx.channel.edit(slowmode_delay=secs)
        await ctx.reply(embed=discord.Embed(description=f"Slowmode: {secs}s", color=CYAN))

    @client.command(name="lock")
    async def lock(ctx):
        if not is_owner(ctx): return
        await ctx.channel.set_permissions(ctx.guild.default_role, send_messages=False)
        await ctx.reply(embed=discord.Embed(description="🔒 Locked", color=CYAN))

    @client.command(name="unlock")
    async def unlock(ctx):
        if not is_owner(ctx): return
        await ctx.channel.set_permissions(ctx.guild.default_role, send_messages=None)
        await ctx.reply(embed=discord.Embed(description="🔓 Unlocked", color=CYAN))

    @client.command(name="nickname")
    async def nickname(ctx, m: discord.Member = None, *, nick: str = None):
        if not is_owner(ctx) or not m: return
        await m.edit(nick=nick)
        await ctx.reply(embed=discord.Embed(description=f"Renamed {m}", color=CYAN))

    @client.command(name="role")
    async def role_cmd(ctx, m: discord.Member = None, r: discord.Role = None):
        if not is_owner(ctx) or not m or not r: return
        await m.add_roles(r)
        await ctx.reply(embed=discord.Embed(description=f"Gave {r} to {m}", color=CYAN))

    @client.command(name="rrole")
    async def rrole(ctx, m: discord.Member = None, r: discord.Role = None):
        if not is_owner(ctx) or not m or not r: return
        await m.remove_roles(r)
        await ctx.reply(embed=discord.Embed(description=f"Removed {r} from {m}", color=CYAN))

    @client.command(name="timeout")
    async def timeout(ctx, m: discord.Member = None, mins: int = 10):
        if not has_access(ctx, "timeout") or not m: return
        await m.timeout(discord.utils.utcnow()+timedelta(minutes=mins), reason=f"by {ctx.author}")
        pending_unmutes[(ctx.guild.id, m.id)] = time.time() + mins*60; save_state()
        add_case(ctx.guild.id, "timeout", ctx.author.id, m.id, f"{mins}m")
        await ctx.reply(embed=discord.Embed(description=f"Timed out {m} {mins}m", color=CYAN))

    @client.command(name="unmute")
    async def unmute(ctx, m: discord.Member = None):
        if not has_access(ctx, "unmute") or not m: return
        await m.timeout(None, reason=f"by {ctx.author}")
        pending_unmutes.pop((ctx.guild.id, m.id), None); save_state()
        await ctx.reply(embed=discord.Embed(description=f"Unmuted {m}", color=CYAN))

    @client.command(name="autounmute")
    async def autounmute(ctx, member: discord.Member = None):
        if not has_access(ctx, "autounmute") or not member: return
        autounmute_list[ctx.guild.id].add(member.id); save_state()
        if member.is_timed_out():
            try: await member.timeout(None, reason="autounmute: standing rule")
            except Exception: pass
        await ctx.reply(embed=discord.Embed(
            description=f"{member.mention} added to auto-unmute list — every mute will be lifted.", color=CYAN))

    @client.command(name="noautounmute")
    async def noautounmute(ctx, member: discord.Member = None):
        if not has_access(ctx, "noautounmute") or not member: return
        autounmute_list[ctx.guild.id].discard(member.id); save_state()
        await ctx.reply(embed=discord.Embed(description=f"{member.mention} removed from auto-unmute.", color=CYAN))

    @client.command(name="autounmutelist")
    async def autounmutelist(ctx):
        if not has_access(ctx, "autounmutelist"): return
        ids = autounmute_list[ctx.guild.id]
        await ctx.reply(embed=discord.Embed(
            title="Auto-unmute list",
            description="\n".join(f"<@{i}>" for i in ids) or "empty", color=CYAN))

    @client.command(name="unmuteall")
    async def unmuteall(ctx):
        if not is_owner(ctx): return
        n = 0
        for m in ctx.guild.members:
            if m.is_timed_out():
                try: await m.timeout(None, reason="unmuteall"); n += 1
                except Exception: pass
        for k in list(pending_unmutes.keys()):
            if k[0] == ctx.guild.id: pending_unmutes.pop(k, None)
        save_state()
        await ctx.reply(embed=discord.Embed(description=f"Unmuted {n}", color=CYAN))

    @client.command(name="warn")
    async def warn(ctx, m: discord.Member = None, *, r="no reason"):
        if not has_access(ctx, "warn") or not m: return
        warns[ctx.guild.id][m.id].append({"mod": ctx.author.id, "reason": r, "ts": time.time()})
        add_case(ctx.guild.id, "warn", ctx.author.id, m.id, r); save_state()
        await ctx.reply(embed=discord.Embed(description=f"Warned {m}: {r}", color=CYAN))

    @client.command(name="warnings")
    async def warnings(ctx, m: discord.Member = None):
        if not has_access(ctx, "warnings") or not m: return
        ws = warns[ctx.guild.id].get(m.id, [])
        if not ws: return await ctx.reply(embed=discord.Embed(description="No warnings.", color=CYAN))
        lines = [f"<@{w['mod']}>: {w['reason']}" for w in ws[-10:]]
        await ctx.reply(embed=discord.Embed(title=f"Warnings for {m}", description="\n".join(lines), color=CYAN))

    @client.command(name="cases")
    async def cases_cmd(ctx, n: int = 10):
        if not has_access(ctx, "cases"): return
        cs = cases[ctx.guild.id][-n:]
        if not cs: return await ctx.reply(embed=discord.Embed(description="No cases.", color=CYAN))
        lines = [f"#{c['id']} {c['kind']} <@{c['target']}> — {c['reason']}" for c in cs]
        await ctx.reply(embed=discord.Embed(title="Cases", description="\n".join(lines), color=CYAN))

    # --- UTILITY ---
    @client.command(name="ping")
    async def ping(ctx):
        if not has_access(ctx, "ping"): return
        s=time.time(); msg=await ctx.reply(embed=discord.Embed(description="🏓", color=CYAN)); ms=round((time.time()-s)*1000)
        await msg.edit(embed=discord.Embed(description=f"🏓 {ms}ms | ws {round(client.latency*1000)}ms", color=CYAN))

    @client.command(name="uptime")
    async def uptime(ctx):
        if not has_access(ctx, "uptime"): return
        up=int(time.time()-START_TIME); d,r=divmod(up,86400); h,r=divmod(r,3600); m,s=divmod(r,60)
        await ctx.reply(embed=discord.Embed(description=f"⏱ {d}d {h}h {m}m {s}s", color=CYAN))

    @client.command(name="serverinfo")
    async def serverinfo(ctx):
        if not has_access(ctx, "serverinfo"): return
        g=ctx.guild; e=discord.Embed(title=g.name, color=CYAN)
        e.add_field(name="Members", value=g.member_count); e.add_field(name="Channels", value=len(g.channels)); e.add_field(name="Roles", value=len(g.roles))
        await ctx.reply(embed=e)

    @client.command(name="userinfo")
    async def userinfo(ctx, m: discord.Member = None):
        if not has_access(ctx, "userinfo"): return
        u=m or ctx.author; e=discord.Embed(title=str(u), color=CYAN)
        e.add_field(name="ID", value=u.id); e.add_field(name="Created", value=u.created_at.strftime("%Y-%m-%d"))
        e.set_thumbnail(url=u.display_avatar.url); await ctx.reply(embed=e)

    @client.command(name="roleinfo")
    async def roleinfo(ctx, r: discord.Role = None):
        if not has_access(ctx, "roleinfo") or not r: return
        e=discord.Embed(title=r.name, color=r.color.value or CYAN); e.add_field(name="ID", value=r.id); e.add_field(name="Members", value=len(r.members))
        await ctx.reply(embed=e)

    @client.command(name="avatar")
    async def avatar(ctx, m: discord.Member = None):
        if not has_access(ctx, "avatar"): return
        await ctx.reply(embed=discord.Embed(color=CYAN).set_image(url=(m or ctx.author).display_avatar.url))

    @client.command(name="botinfo")
    async def botinfo(ctx):
        if not has_access(ctx, "botinfo"): return
        e=discord.Embed(title="Anti-Nuke Utility", color=CYAN)
        e.add_field(name="Security", value="anti-nuke + betray + mass-mention + automod + escalation watch + name-role")
        e.add_field(name="Access", value="owner: all; trusted: safe only; else: none")
        await ctx.reply(embed=e)

    @client.command(name="help")
    async def help_cmd(ctx):
        if not has_access(ctx, "help"): return
        e=discord.Embed(title="Commands", color=CYAN)
        if is_owner(ctx):
            e.add_field(name="🔒 Owner only — Security", value="`!antinuke status` · `!wl add/remove/list` · `!lockdown` · `!unlockdown` · `!access` · `!unaccess` · `!accesslist`", inline=False)
            e.add_field(name="🔒 Owner only — Destructive", value="`!kick` · `!ban` · `!unban` · `!softban` · `!massban` · `!masskick` · `!purge` · `!slowmode` · `!lock` · `!unlock` · `!nickname` · `!role` · `!rrole` · `!unmuteall`", inline=False)
        e.add_field(name="🛡️ Moderation", value="`!timeout @user [min]` · `!unmute @user` · `!autounmute @user` · `!noautounmute @user` · `!autounmutelist` · `!warn @user [reason]` · `!warnings @user` · `!cases [n]`", inline=False)
        e.add_field(name="🔧 Utility", value="`!ping` · `!uptime` · `!serverinfo` · `!userinfo` · `!roleinfo` · `!avatar` · `!botinfo`", inline=False)
        e.set_footer(text="Owner: all commands · Trusted: Moderation + Utility · Others: none")
        await ctx.reply(embed=e)

    return client

async def main():
    load_state()
    print(f"{ANSI_CYAN}[SYSTEM]{ANSI_RESET} {len(BOT_TOKENS)} unit(s)")
    for i,t in enumerate(BOT_TOKENS):
        try: asyncio.create_task(build_client(t).start(t)); print(f"{ANSI_CYAN}[UNIT {i+1}]{ANSI_RESET} STARTED")
        except Exception as e: print(f"[UNIT {i+1} FAIL] {e}")
    await asyncio.Event().wait()

if __name__ == "__main__":
    try: asyncio.run(main())
    except Exception as e: print(f"[FATAL] {e}"); traceback.print_exc()
'''

LOGS=[]; BOT_THREAD=None; BOT_PROCESS=None; _LOCK=threading.Lock(); TOKENS={}
TOKEN_RE=re.compile(r"^[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{20,}$")

def log(m):
    LOGS.append(f"[{time.strftime('%H:%M:%S')}] {m}")
    if len(LOGS)>500: LOGS.pop(0)

def keep_alive():
    u=os.environ.get("RENDER_EXTERNAL_URL")
    if not u: return
    while True:
        time.sleep(300)
        try: requests.get(u, timeout=15)
        except Exception: pass
if not any(t.name=="KA" for t in threading.enumerate()):
    threading.Thread(target=keep_alive, name="KA", daemon=True).start()

def run_bot(single, multi, owner):
    global BOT_PROCESS; TOKENS.clear()
    tl=[single] if single else []
    if multi: tl += [t.strip() for t in re.split(r"[,\n]+", multi) if t.strip()]
    tl=list(dict.fromkeys(tl)); valid=[t for t in tl if TOKEN_RE.match(t)]
    if not valid: log("no valid tokens"); return
    try: oi=int(owner)
    except ValueError: log("owner must be int"); return
    code=BOT_SCRIPT.replace("__TOKENS_LIST__", json.dumps(valid)).replace("__OWNER_ID__", json.dumps(oi))
    fp=os.path.join(os.getcwd(),"antinuke_bot.py"); open(fp,"w",encoding="utf-8").write(code)
    log(f"written {len(valid)} token(s)")
    BOT_PROCESS=subprocess.Popen([sys.executable,"-u",fp],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    for line in iter(BOT_PROCESS.stdout.readline,""):
        log(line.strip())
        if BOT_PROCESS.poll() is not None: break
    BOT_PROCESS.wait(); log(f"exit {BOT_PROCESS.returncode}"); BOT_PROCESS=None

@app.route('/')
def home(): return open("index.html","r",encoding="utf-8").read()

@app.route('/api/start', methods=['POST'])
def start():
    global BOT_THREAD
    with _LOCK:
        if BOT_THREAD and BOT_THREAD.is_alive(): return jsonify({"error":"running"}),400
        d=request.json or {}; t=d.get("token","").strip(); mt=d.get("multi_tokens","").strip(); o=d.get("owner_id","").strip()
        if not t and not mt: return jsonify({"error":"missing token"}),400
        if not o: return jsonify({"error":"missing owner"}),400
        try: int(o)
        except ValueError: return jsonify({"error":"owner must be int"}),400
        LOGS.clear(); log("preparing")
        BOT_THREAD=threading.Thread(target=run_bot,args=(t,mt,o),daemon=True); BOT_THREAD.start()
    return jsonify({"status":"ok"})

@app.route('/api/stop', methods=['POST'])
def stop():
    global BOT_THREAD, BOT_PROCESS
    with _LOCK:
        if BOT_PROCESS and BOT_PROCESS.poll() is None:
            BOT_PROCESS.terminate()
            try: BOT_PROCESS.wait(timeout=15)
            except subprocess.TimeoutExpired: BOT_PROCESS.kill()
        BOT_PROCESS=None; BOT_THREAD=None; TOKENS.clear()
    return jsonify({"status":"ok"})

@app.route('/api/logs')
def logs(): return jsonify({"logs":LOGS,"tokens":TOKENS})

if __name__=='__main__': app.run(host='0.0.0.0', port=int(os.environ.get("PORT",5000)))