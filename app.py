# language: Python, file: app.py, runtime: Python 3.10+
import os
import sys
import json
import threading
import time
import requests
import re
import subprocess
from flask import Flask, request, jsonify

app = Flask(__name__)

BOT_SCRIPT = '''
import asyncio
import random
import time
import traceback
from datetime import datetime
import discord
from discord.ext import commands
from discord import app_commands

BOT_TOKENS = __TOKENS_LIST__
OWNER_ID = __OWNER_ID__
START_TIME = time.time()

stats = {"total_changes": 0}
last_change_time = 0
running_loops = {}

# --- COUNTRY CODES -> FLAG EMOJI (ISO-3166 alpha-2) ---
COUNTRY_CODES = [
    "AD","AE","AF","AG","AI","AL","AM","AO","AQ","AR","AS","AT","AU","AW","AX","AZ",
    "BA","BB","BD","BE","BF","BG","BH","BI","BJ","BL","BM","BN","BO","BQ","BR","BS",
    "BT","BV","BW","BY","BZ","CA","CC","CD","CF","CG","CH","CI","CK","CL","CM","CN",
    "CO","CR","CU","CV","CW","CX","CY","CZ","DE","DJ","DK","DM","DO","DZ","EC","EE",
    "EG","EH","ER","ES","ET","FI","FJ","FK","FM","FO","FR","GA","GB","GD","GE","GF",
    "GG","GH","GI","GL","GM","GN","GP","GQ","GR","GS","GT","GU","GW","GY","HK","HM",
    "HN","HR","HT","HU","ID","IE","IL","IM","IN","IO","IQ","IR","IS","IT","JE","JM",
    "JO","JP","KE","KG","KH","KI","KM","KN","KP","KR","KW","KY","KZ","LA","LB","LC",
    "LI","LK","LR","LS","LT","LU","LV","LY","MA","MC","MD","ME","MF","MG","MH","MK",
    "ML","MM","MN","MO","MP","MQ","MR","MS","MT","MU","MV","MW","MX","MY","MZ","NA",
    "NC","NE","NF","NG","NI","NL","NO","NP","NR","NU","NZ","OM","PA","PE","PF","PG",
    "PH","PK","PL","PM","PN","PR","PS","PT","PW","PY","QA","RE","RO","RS","RU","RW",
    "SA","SB","SC","SD","SE","SG","SH","SI","SJ","SK","SL","SM","SN","SO","SR","SS",
    "ST","SV","SX","SY","SZ","TC","TD","TF","TG","TH","TJ","TK","TL","TM","TN","TO",
    "TR","TT","TV","TW","TZ","UA","UG","UM","US","UY","UZ","VA","VC","VE","VG","VI",
    "VN","VU","WF","WS","YE","YT","ZA","ZM","ZW",
]

def code_to_flag(code):
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code)

FLAGS = [code_to_flag(c) for c in COUNTRY_CODES] + ["🏳️", "🏴", "🏁", "🚩", "🏴‍☠️", "🇪🇺", "🇺🇳", "🇦🇨", "🇨🇵", "🇩🇬", "🇪🇦", "🇭🇰", "🇮🇨", "🇲🇶", "🇷🇪", "🇸🇽", "🇹🇦", "🇹🇫", "🇺🇲", "🇻🇦"]

def get_lock_factory():
    locks = {}
    def get(gid):
        if gid not in locks:
            locks[gid] = asyncio.Lock()
        return locks[gid]
    return get

get_lock = get_lock_factory()

def build_client(token):
    intents = discord.Intents.default()
    intents.message_content = True
    intents.guilds = True
    client = commands.Bot(command_prefix="!", intents=intents, help_command=None)
    tree = client.tree

    async def flood_safe_send(channel, content):
        lock = get_lock(channel.guild.id)
        async with lock:
            try:
                await channel.send(content[:2000])
                stats["total_changes"] += 1
                return True
            except discord.RateLimited as e:
                await asyncio.sleep(e.retry_after + 0.1)
                return True
            except discord.HTTPException as e:
                if e.status == 429:
                    await asyncio.sleep(5)
                    return True
                print(f"[HTTP {e.status}] {e.text}")
                return False
            except Exception as e:
                print(f"[ERROR] {e}")
                return False

    SPAM_LINE = "{target}                      𝐂ʜᴜᴘ 𝐓ᴍᴋᴄ     {flag}"
    SPAM_COPIES = 4
    SPAM_GAP = "\\n" * 16

    async def run_spam1(guild_id, channel_id, target, stop_event):
        channel = client.get_channel(channel_id)
        if channel is None:
            return
        i = 0
        while not stop_event.is_set():
            flag = FLAGS[i % len(FLAGS)]
            i += 1
            line = SPAM_LINE.format(target=target, flag=flag)
            block = SPAM_GAP.join([line] * SPAM_COPIES)
            ok = await flood_safe_send(channel, block)
            if not ok:
                break

    @client.command(name="ping")
    async def ping_prefix(ctx):
        if ctx.author.id != OWNER_ID:
            return
        start = time.time()
        msg = await ctx.reply("🏓 PING...")
        latency = round((time.time() - start) * 1000)
        await msg.edit(content=f"🏓 PONG\\nBot Latency: {latency}ms\\nStatus: ONLINE")

    @client.command(name="uptime")
    async def uptime_prefix(ctx):
        if ctx.author.id != OWNER_ID:
            return
        up = int(time.time() - START_TIME)
        h, r = divmod(up, 3600)
        m, s = divmod(r, 60)
        await ctx.reply(f"⏱ **UPTIME**\\n**» Time Online:** `{h}h {m}m {s}s`\\n"
                        f"**» Started:** `{datetime.fromtimestamp(START_TIME).strftime('%Y-%m-%d %H:%M:%S')}`")

    @client.command(name="spam1")
    async def spam1(ctx, *, target: str = None):
        if ctx.author.id != OWNER_ID:
            return
        if not target:
            return await ctx.reply("Usage: `!spam1 <target>`")
        key = (ctx.guild.id, ctx.channel.id, "spam1")
        if key in running_loops:
            return await ctx.reply("spam1 already running on this channel.")
        stop_event = asyncio.Event()
        running_loops[key] = stop_event
        await ctx.reply(f"⚡ **SPAM1 ENGAGED** in `{ctx.channel.name}` for `{target}`")
        asyncio.create_task(run_spam1(ctx.guild.id, ctx.channel.id, target, stop_event))

    @client.command(name="stopspam1")
    async def stopspam1(ctx):
        if ctx.author.id != OWNER_ID:
            return
        key = (ctx.guild.id, ctx.channel.id, "spam1")
        ev = running_loops.pop(key, None)
        if ev is None:
            return await ctx.reply("No spam1 running here.")
        ev.set()
        await ctx.reply("⚡ **SPAM1 TERMINATED**")

    @client.command(name="stopall")
    async def stopall(ctx):
        if ctx.author.id != OWNER_ID:
            return
        killed = 0
        for key in list(running_loops.keys()):
            gid, _cid, _name = key
            if gid == ctx.guild.id:
                running_loops[key].set()
                running_loops.pop(key, None)
                killed += 1
        await ctx.reply(f"⚡ **STOPALL** — terminated {killed} loop(s).")

    @tree.command(name="uptime", description="Bot uptime")
    async def uptime(interaction: discord.Interaction):
        up = int(time.time() - START_TIME)
        h, r = divmod(up, 3600)
        m, s = divmod(r, 60)
        await interaction.response.send_message(
            f"⏱ **UPTIME**\\n**» Time Online:** `{h}h {m}m {s}s`\\n"
            f"**» Started:** `{datetime.fromtimestamp(START_TIME).strftime('%Y-%m-%d %H:%M:%S')}`"
        )

    @client.event
    async def on_ready():
        print(f"[READY] {client.user} (id={client.user.id})")
        try:
            synced = await tree.sync()
            print(f"[SYNC] {len(synced)} commands synced")
        except Exception as e:
            print(f"[SYNC FAIL] {e}")

    return client

async def run_one(token, idx):
    c = build_client(token)
    while True:
        try:
            await c.start(token)
        except discord.HTTPException as e:
            if e.status == 429:
                wait = 60
                try:
                    wait = int(e.response.headers.get("Retry-After", 60))
                except Exception:
                    pass
                print(f"[UNIT {idx+1}] 429 at login, waiting {wait}s")
                await asyncio.sleep(wait + 5)
                continue
            print(f"[UNIT {idx+1}] fatal: {e}")
            return
        except Exception as e:
            print(f"[UNIT {idx+1}] fatal: {e}")
            return

async def main():
    print("[SYSTEM] DEPLOYING DISCORD UNITS...")
    for i, t in enumerate(BOT_TOKENS):
        asyncio.create_task(run_one(t, i))
        print(f"[UNIT {i+1}] STARTED")
    print("[SYSTEM] ALL UNITS RUNNING. WAITING...")
    await asyncio.Event().wait()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        print(f"[FATAL] {e}")
        traceback.print_exc()
'''

LOGS = []
BOT_THREAD = None
BOT_PROCESS = None
_START_LOCK = threading.Lock()
TOKENS = {}

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{20,}$")

def log_msg(msg):
    timestamp = time.strftime("%H:%M:%S")
    LOGS.append(f"[{timestamp}] {msg}")
    if len(LOGS) > 500:
        LOGS.pop(0)

    match = re.search(r"\[UNIT (\d+)\] STARTED", msg)
    if match:
        unit_num = match.group(1)
        token_name = f"Token {unit_num}"
        if token_name not in TOKENS:
            TOKENS[token_name] = {"start_time": int(time.time())}

def keep_alive():
    url = os.environ.get("RENDER_EXTERNAL_URL")
    if not url: return
    while True:
        time.sleep(300)
        try:
            requests.get(url, timeout=15)
        except Exception:
            pass

if not any(t.name == "KeepAlive" for t in threading.enumerate()):
    threading.Thread(target=keep_alive, name="KeepAlive", daemon=True).start()

def validate_tokens(raw_tokens):
    valid, invalid = [], []
    for t in raw_tokens:
        if TOKEN_RE.match(t):
            valid.append(t)
        else:
            invalid.append(t)
    return valid, invalid

def run_bot(single_token, multi_tokens, owner_id):
    global BOT_THREAD, BOT_PROCESS, TOKENS
    TOKENS.clear()

    token_list = []
    if single_token:
        token_list.append(single_token)
    if multi_tokens:
        for t in re.split(r'[,\n]+', multi_tokens):
            t = t.strip()
            if t:
                token_list.append(t)

    if not token_list:
        log_msg("❌ No valid tokens provided.")
        return

    token_list = list(dict.fromkeys(token_list))

    valid, invalid = validate_tokens(token_list)
    if invalid:
        log_msg(f"⚠️ Rejected {len(invalid)} malformed token(s).")
    if not valid:
        log_msg("❌ No valid tokens after validation.")
        return

    try:
        owner_int = int(owner_id)
    except (TypeError, ValueError):
        log_msg("❌ Owner ID must be an integer.")
        return

    script_code = (
        BOT_SCRIPT
        .replace("__TOKENS_LIST__", json.dumps(valid))
        .replace("__OWNER_ID__", json.dumps(owner_int))
    )

    filepath = os.path.join(os.getcwd(), "discord_bot.py")
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(script_code)

    log_msg(f"📦 Discord bot script written with {len(valid)} token(s). Launching...")

    BOT_PROCESS = subprocess.Popen(
        [sys.executable, "-u", filepath],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True
    )

    for line in iter(BOT_PROCESS.stdout.readline, ''):
        log_msg(line.strip())
        if BOT_PROCESS.poll() is not None:
            break

    BOT_PROCESS.wait()
    log_msg(f"🛑 Bot exited with code {BOT_PROCESS.returncode}")
    BOT_PROCESS = None

@app.route('/')
def home():
    with open("index.html", "r", encoding="utf-8") as f:
        return f.read()

@app.route('/api/start', methods=['POST'])
def api_start():
    global BOT_THREAD
    with _START_LOCK:
        if BOT_THREAD is not None and BOT_THREAD.is_alive():
            return jsonify({"error": "Bot is already running."}), 400

        data = request.json or {}
        token = (data.get("token") or "").strip()
        multi_tokens = (data.get("multi_tokens") or "").strip()
        owner_id = (data.get("owner_id") or "").strip()

        if not token and not multi_tokens:
            return jsonify({"error": "Missing token"}), 400
        if not owner_id:
            return jsonify({"error": "Missing owner ID"}), 400
        try:
            int(owner_id)
        except ValueError:
            return jsonify({"error": "Owner ID must be an integer"}), 400

        LOGS.clear()
        log_msg("🔄 Preparing environment...")
        BOT_THREAD = threading.Thread(target=run_bot, args=(token, multi_tokens, owner_id), daemon=True)
        BOT_THREAD.start()

    return jsonify({"status": "ok"})

@app.route('/api/stop', methods=['POST'])
def api_stop():
    global BOT_THREAD, BOT_PROCESS
    with _START_LOCK:
        if BOT_PROCESS is not None and BOT_PROCESS.poll() is None:
            BOT_PROCESS.terminate()
            try:
                BOT_PROCESS.wait(timeout=15)
            except subprocess.TimeoutExpired:
                BOT_PROCESS.kill()
            log_msg("⛔ Process terminated manually.")
        else:
            log_msg("⛔ No running process to terminate.")
        BOT_PROCESS = None
        BOT_THREAD = None
        TOKENS.clear()
    return jsonify({"status": "ok"})

@app.route('/api/logs')
def api_logs():
    return jsonify({"logs": LOGS, "tokens": TOKENS})

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port)
