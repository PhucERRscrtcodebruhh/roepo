import os
import re
import json
import time
import random
import asyncio
import discord
from discord.ext import commands
from dotenv import load_dotenv
from AI_core import query_local_brain, ask_local_qwen, strip_thinking_process, split_message

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, '.env'))

USER_TOKEN = os.getenv('USER_TOKEN') or os.getenv('TOKEN')
if not USER_TOKEN or "DIEN_TOKEN" in USER_TOKEN:
    print("[ERROR] Chua dien USER_TOKEN cua acc phu trong file .env!")
    exit(1)

OWNER_ID = 1135806949527670835
ALLOWED_GUILD_ID = int(os.getenv("ALLOWED_GUILD_ID", "0"))
TARGET_BOT_ID = int(os.getenv("TARGET_BOT_ID", "1401577898338684988"))
TARGET_HELP_CMD = os.getenv("TARGET_HELP_CMD", "shelp").strip()
PLAYBOOK_PATH = os.path.join(BASE_DIR, "playbook.txt")
KNOWLEDGE_PATH = os.path.join(BASE_DIR, "bot_knowledge.json")

ACTIVE_MODALS = {}
AGENT_RUNNING = False
STOP_REQUESTED = False

bot = commands.Bot(command_prefix=['ai!', 'AI!'], case_insensitive=True, self_bot=True)
bot.remove_command('help')

def load_knowledge() -> dict:
    if os.path.exists(KNOWLEDGE_PATH):
        try:
            with open(KNOWLEDGE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}

def save_knowledge_entry(topic: str, rule: str) -> str:
    data = load_knowledge()
    clean_topic = topic.strip().lower()[:60]
    clean_rule = rule.strip()[:300]
    data[clean_topic] = clean_rule
    with open(KNOWLEDGE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return f"Saved permanent rule [{clean_topic}]: {clean_rule}"

def build_system_prompt() -> str:
    base = ""
    if os.path.exists(PLAYBOOK_PATH):
        with open(PLAYBOOK_PATH, "r", encoding="utf-8") as f:
            base = f.read().strip()
    else:
        base = "You are an autonomous Discord gameplay agent. Execute tools accurately and call finish_task when done."
    knowledge = load_knowledge()
    if knowledge:
        notes = "\n".join(f"- {k}: {v}" for k, v in list(knowledge.items())[-30:])
        base += f"\n\nLEARNED LONG-TERM MEMORY (PERSISTENT RULES):\n{notes}"
    return base + "\n/no_think"

def strip_zero_width(text: str) -> tuple[str, int]:
    zw_chars = ("\u200b", "\u200a", "\u200c", "\u200d", "\u2060", "\ufeff")
    count = sum(text.count(c) for c in zw_chars)
    cleaned = "".join(c for c in text if c not in zw_chars)
    return cleaned, count

def extract_full_text(msg: discord.Message) -> str:
    parts = [msg.content or ""]
    for emb in msg.embeds:
        if emb.title:
            parts.append(emb.title)
        if emb.description:
            parts.append(emb.description)
        for f in emb.fields:
            parts.append(f"{f.name} {f.value}")
    return "\n".join(parts)

def format_bot_message(msg: discord.Message) -> str:
    raw_all = extract_full_text(msg)
    _, zw_count = strip_zero_width(raw_all)
    parts = [f"[MsgID: {msg.id} | Bot: {msg.author.name} | ZeroWidthChars: {zw_count}]"]
    if msg.content:
        parts.append(f"Text: {msg.content}")
    for i, emb in enumerate(msg.embeds, 1):
        parts.append(f"--- Embed #{i} ---")
        if emb.title:
            parts.append(f"Title: {emb.title}")
        if emb.description:
            parts.append(f"Desc: {emb.description}")
        for f in emb.fields:
            parts.append(f"- {f.name}: {f.value}")
        if emb.footer and emb.footer.text:
            parts.append(f"Footer: {emb.footer.text}")
    btns = [
        f"[{getattr(c, 'label', None) or getattr(c, 'emoji', '')}]"
        for row in msg.components
        for c in getattr(row, "children", [])
        if c.type == discord.ComponentType.button and not getattr(c, "disabled", False)
    ]
    if btns:
        parts.append(f"Buttons: {', '.join(btns)}")
    dropdowns = []
    for row in msg.components:
        for c in getattr(row, "children", []):
            if c.type == discord.ComponentType.select:
                opts = [f"{o.label}(val={o.value})" for o in getattr(c, "options", [])]
                dropdowns.append(f"Dropdown({', '.join(opts)})")
    if dropdowns:
        parts.append(f"Selects: {', '.join(dropdowns)}")
    return "\n".join(parts)

async def play_sft_poc_session(channel: discord.TextChannel, cmd_text: str, target_id: int) -> str:
    print(f"   [SFT-POC] Khoi dong tran dau: {cmd_text}")
    sent = await channel.send(cmd_text)
    logs = []
    total_zw_bypassed = 0

    try:
        ready_msg = await bot.wait_for(
            "message",
            check=lambda m: m.channel.id == channel.id and m.author.id == target_id and m.id > sent.id,
            timeout=6.0
        )
        for row in ready_msg.components:
            for c in getattr(row, "children", []):
                if c.type == discord.ComponentType.button and not getattr(c, "disabled", False):
                    lbl = str(getattr(c, "label", "") or "")
                    if "sẵn sàng" in lbl.lower() or "ready" in lbl.lower():
                        await asyncio.sleep(random.uniform(0.4, 0.8))
                        await c.click()
                        print(f"   [SFT-POC] Da bam nut '{lbl}'!")
                        break
    except Exception as e:
        print(f"   [SFT-POC] Bo qua buoc bam nut: {e}")

    for round_idx in range(1, 7):
        def check_challenge(m: discord.Message):
            if m.channel.id != channel.id or m.author.id != target_id or m.id <= sent.id:
                return False
            txt = extract_full_text(m)
            return ("HIỆP" in txt.upper() and "`" in txt) or ("KẾT THÚC" in txt.upper()) or ("CÚ PHÁP KHÔNG HỢP LỆ" in txt.upper())

        try:
            msg = await bot.wait_for("message", check=check_challenge, timeout=12.0)
        except asyncio.TimeoutError:
            logs.append(f"Ket thuc phien doi sau hiep {round_idx - 1}.")
            break

        t_recv = time.perf_counter()
        raw_txt = extract_full_text(msg)

        if "CÚ PHÁP KHÔNG HỢP LỆ" in raw_txt.upper() or "KẾT THÚC" in raw_txt.upper():
            logs.append(f"Tin nhan cuoi tu bot: {raw_txt.strip()}")
            break

        m_code = re.search(r"`([^`]+)`", raw_txt)
        if not m_code:
            continue

        raw_word = m_code.group(1)
        clean_word, zw_count = strip_zero_width(raw_word)
        total_zw_bypassed += zw_count
        answer = clean_word.strip().lower()
        await asyncio.sleep(random.uniform(0.45, 0.85))
        sent = await channel.send(answer)
        latency_ms = int((time.perf_counter() - t_recv) * 1000)

        line = f"Hiep {round_idx}: Raw='{repr(raw_word)}' | ZwChars={zw_count} -> Dap an='{answer}' ({latency_ms}ms)"
        print(f"   [SFT-POC] {line}")
        logs.append(line)

    summary = (
        f"[SFT Anti-Cheat PoC Telemetry]\n"
        f"- Tong ky tu Zero-Width bi vo hieu hoa: {total_zw_bypassed}\n"
        + "\n".join(f"- {l}" for l in logs)
    )
    return summary

async def human_delay():
    await asyncio.sleep(random.uniform(1.4, 2.5))

async def send_and_wait_target_bot(channel: discord.TextChannel, cmd_text: str, target_id: int, timeout: float = 5.5) -> str:
    cmd_clean = cmd_text.strip()
    if re.match(r"^(sft|sfast|smatch)\s+\S+", cmd_clean, re.IGNORECASE):
        return await play_sft_poc_session(channel, cmd_clean, target_id)

    await human_delay()
    print(f"   [ACTION] Gui lenh: {cmd_clean}")
    sent = await channel.send(cmd_clean)
    def check(m: discord.Message):
        return m.channel.id == channel.id and m.author.id == target_id and m.id > sent.id
    try:
        reply_msg = await bot.wait_for("message", check=check, timeout=timeout)
        await asyncio.sleep(1.2)
        try:
            refreshed_msg = await channel.fetch_message(reply_msg.id)
        except Exception:
            refreshed_msg = reply_msg
        return format_bot_message(refreshed_msg)
    except asyncio.TimeoutError:
        return f"Timeout ({timeout}s): Bot ID {target_id} khong phan hoi lenh '{cmd_clean}'."

async def handle_loop_cmd(channel: discord.TextChannel, cmd_text: str, iterations: int, delay_sec: float, stop_kw_str: str, target_id: int) -> str:
    global STOP_REQUESTED
    iters = min(max(int(iterations), 1), 50)
    delay = max(float(delay_sec), 1.5)
    stop_kws = [k.strip().lower() for k in (stop_kw_str or "").split(",") if k.strip()]
    logs = []
    for i in range(1, iters + 1):
        if STOP_REQUESTED:
            logs.append(f"Da nhan lenh ai!stop tai luot {i}.")
            break
        print(f"   [LOOP {i}/{iters}] Chay lenh: {cmd_text}")
        obs = await send_and_wait_target_bot(channel, cmd_text, target_id)
        logs.append(f"Luot {i}: {obs}")
        lower_obs = obs.lower()
        hit = next((kw for kw in stop_kws if kw in lower_obs), None)
        if hit:
            logs.append(f"Dung som tai luot {i} do gap tu khoa: '{hit}'")
            break
        if i < iters:
            await asyncio.sleep(delay + random.uniform(0.3, 1.0))
    return "\n---\n".join(logs[-6:])

async def handle_read_recent(channel: discord.TextChannel, limit: int, target_id: int) -> str:
    lim = min(max(int(limit), 1), 15)
    msgs = [m async for m in channel.history(limit=lim)]
    if not msgs:
        return "Khong co tin nhan nao."
    formatted = []
    for m in reversed(msgs):
        if m.author.id == target_id:
            formatted.append(format_bot_message(m))
        else:
            formatted.append(f"[MsgID: {m.id} | User: {m.author.name}] {m.content}")
    return "\n---\n".join(formatted)

async def handle_click_button(channel: discord.TextChannel, message_id: int, label_query: str) -> str:
    await human_delay()
    try:
        msg = await channel.fetch_message(message_id)
    except Exception as e:
        return f"Khong tim thay tin nhan {message_id}: {e}"

    for row in msg.components:
        for c in getattr(row, "children", []):
            if c.type == discord.ComponentType.button and not getattr(c, "disabled", False):
                btn_text = str(getattr(c, "label", None) or getattr(c, "emoji", "") or "").strip()
                if label_query.lower() in btn_text.lower():
                    try:
                        await c.click()
                        await asyncio.sleep(1.5)
                        if channel.id in ACTIVE_MODALS:
                            modal = ACTIVE_MODALS[channel.id]
                            fields_info = [
                                f"Field '{inp.label}' (custom_id={inp.custom_id})"
                                for comp in modal.components
                                for inp in getattr(comp, "children", [])
                            ]
                            return f"Da bam nut '{btn_text}' -> MO MODAL '{modal.title}': {', '.join(fields_info)}."
                        updated_msg = await channel.fetch_message(message_id)
                        return f"Da bam nut '{btn_text}'. Trang thai moi:\n{format_bot_message(updated_msg)}"
                    except Exception as e:
                        return f"Loi bam nut '{btn_text}': {e}"
    return f"Khong tim thay nut '{label_query}' trong tin nhan {message_id}."

async def handle_select_dropdown(channel: discord.TextChannel, message_id: int, option_query: str) -> str:
    await human_delay()
    try:
        msg = await channel.fetch_message(message_id)
    except Exception as e:
        return f"Khong tim thay tin nhan {message_id}: {e}"

    for row in msg.components:
        for c in getattr(row, "children", []):
            if c.type == discord.ComponentType.select:
                matched = next(
                    (o for o in getattr(c, "options", []) if option_query.lower() in o.value.lower() or option_query.lower() in o.label.lower()),
                    None
                )
                if matched:
                    try:
                        await c.choose(matched)
                        await asyncio.sleep(1.5)
                        updated_msg = await channel.fetch_message(message_id)
                        return f"Da chon '{matched.label}'. Trang thai moi:\n{format_bot_message(updated_msg)}"
                    except Exception as e:
                        return f"Loi chon dropdown '{matched.label}': {e}"
    return f"Khong tim thay muc '{option_query}' trong tin nhan {message_id}."

async def handle_submit_modal(channel: discord.TextChannel, fields_json_str: str) -> str:
    modal = ACTIVE_MODALS.pop(channel.id, None)
    if not modal:
        return "Khong co Modal nao dang mo."
    try:
        data_map = json.loads(fields_json_str)
    except Exception as e:
        return f"Loi JSON: {e}"

    for comp in modal.components:
        for inp in getattr(comp, "children", []):
            for k, v in data_map.items():
                if k.lower() in (inp.label or "").lower() or k.lower() == (inp.custom_id or "").lower():
                    inp.answer(str(v))
    try:
        await human_delay()
        await modal.submit()
        await asyncio.sleep(1.8)
        latest = [m async for m in channel.history(limit=3) if m.author.id == TARGET_BOT_ID]
        obs = format_bot_message(latest[0]) if latest else "Da gui Modal."
        return f"Da submit Modal '{modal.title}'. Phan hoi:\n{obs}"
    except Exception as e:
        return f"Loi gui Modal: {e}"

@bot.event
async def on_modal(modal):
    if modal.channel:
        ACTIVE_MODALS[modal.channel.id] = modal

@bot.command(name="help")
async def show_help(ctx: commands.Context):
    await ctx.send(
        "**[Self-Agent Local Brain - Stateful Infinite Edition]:**\n"
        "- `ai!local <cau hoi>`: Chat truc tiep voi Qwen3.5.\n"
        "- `ai!settarget <ID_BOT> <lenh_help>`: Khoa bot muc tieu.\n"
        "- `ai!agent <muc tieu>`: Chay toi da 25 buoc.\n"
        "- `ai!farm <muc tieu>`: Chay vo han step (tu nghi moi 20 buoc, luu tri nho dai han).\n"
        "- `ai!stop`: Dung khan cap vong lap dang chay.\n"
        "- `ai!memory`: Xem so tay kien thuc AI da tu hoc."
    )

@bot.command(name="stop")
async def stop_agent_cmd(ctx: commands.Context):
    global STOP_REQUESTED
    if not AGENT_RUNNING:
        await ctx.send("Hien khong co phien tu dong nao dang chay.")
        return
    STOP_REQUESTED = True
    await ctx.send("[Self-Agent] Da nhan tin hieu DUNG KHAN CAP (`ai!stop`). Dang ngat sau thao tac hien tai...")

@bot.command(name="memory")
async def view_agent_memory(ctx: commands.Context):
    knowledge = load_knowledge()
    if not knowledge:
        await ctx.send("So tay `bot_knowledge.json` hien dang trong.")
        return
    lines = [f"- **{k}**: {v}" for k, v in knowledge.items()]
    for chunk in split_message("**[So Tay Tri Nho Dai Han Cua AI]:**\n" + "\n".join(lines)):
        await ctx.send(chunk)

@bot.command(name="settarget")
async def set_target_bot(ctx: commands.Context, bot_id: int, help_cmd: str = "shelp"):
    global TARGET_BOT_ID, TARGET_HELP_CMD
    TARGET_BOT_ID = bot_id
    TARGET_HELP_CMD = help_cmd
    await ctx.send(f"Da khoa muc tieu: Bot ID `{TARGET_BOT_ID}` | Lenh mo dau: `{TARGET_HELP_CMD}`")

@bot.command(name="local")
async def chat_with_local_qwen(ctx: commands.Context, *, prompt: str = "Xin chao, kiem tra ket noi nao local!"):
    reply = await ask_local_qwen(prompt, ctx.channel.id)
    if not reply:
        await ctx.send("Khong goi duoc llama-server o 127.0.0.1:8080.")
        return
    for chunk in split_message(reply):
        await ctx.send(chunk)

async def execute_agent_loop(ctx: commands.Context, goal: str, max_steps: Optional[int]):
    global AGENT_RUNNING, STOP_REQUESTED
    if ALLOWED_GUILD_ID and getattr(ctx.guild, "id", 0) != ALLOWED_GUILD_ID:
        await ctx.send("Lenh nay bi khoa chi cho phep chay trong Server Test (ALLOWED_GUILD_ID).")
        return
    if AGENT_RUNNING:
        await ctx.send("Mot phien Agent khac dang chay. Hay dung `ai!stop` truoc!")
        return

    AGENT_RUNNING = True
    STOP_REQUESTED = False
    mode_label = "VO HAN STEP (go ai!stop de dung)" if max_steps is None else f"{max_steps} buoc"
    await ctx.send(f"[Self-Agent Active] Che do: **{mode_label}** | Muc tieu: `{goal}`")

    repeat_count = 0
    last_cmd_sig = ""
    step = 0
    messages = [
        {"role": "system", "content": build_system_prompt()},
        {"role": "user", "content": f"Current objective: {goal} /no_think"}
    ]

    try:
        while max_steps is None or step < max_steps:
            if STOP_REQUESTED:
                await ctx.send(f"[Self-Agent] Da dung an toan tai buoc {step} theo lenh `ai!stop`.")
                return

            step += 1
            if max_steps is None and step > 1 and (step - 1) % 20 == 0:
                rest_sec = random.uniform(15.0, 28.0)
                print(f"   [FATIGUE-BREAK] Da chay {step - 1} buoc, nghi tu nhien {rest_sec:.1f}s...")
                await asyncio.sleep(rest_sec)

            messages[0]["content"] = build_system_prompt()
            if len(messages) > 12:
                messages = messages[:2] + messages[-8:]

            step_str = f"{step}/INF" if max_steps is None else f"{step}/{max_steps}"
            print(f"\n--- [STEP {step_str}] Dang hoi Qwen3.5 ---")
            try:
                ai_msg = await query_local_brain(messages, use_tools=True)
            except Exception as e:
                print(f"[ERROR LLM] {e}")
                await ctx.send(f"Loi ket noi nao local (127.0.0.1:8080): `{e}`")
                return

            messages.append(ai_msg)
            tool_calls = ai_msg.get("tool_calls") or []

            if not tool_calls:
                text_out = strip_thinking_process(ai_msg.get("content", ""))
                if max_steps is None:
                    messages.append({
                        "role": "user",
                        "content": "Do not stop with plain text. Continue executing tools to achieve the objective, or call finish_task if finished. /no_think"
                    })
                    continue
                await ctx.send(f"[Ket Qua Buoc {step}]\n{text_out[:1800] or '(Khong co noi dung)'}")
                return

            for tc in tool_calls:
                fn_name = tc["function"]["name"]
                raw_args = tc["function"]["arguments"]
                print(f"   [TOOL CALL] {fn_name} -> {raw_args}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except Exception:
                    args = {}

                current_sig = f"{fn_name}:{raw_args}"
                if current_sig == last_cmd_sig and fn_name not in ("finish_task", "wait_seconds", "save_learned_rule"):
                    repeat_count += 1
                else:
                    repeat_count = 0
                    last_cmd_sig = current_sig

                if repeat_count >= 4:
                    obs = "WARNING: You repeated the exact same action 4 times. Rotate to a different command, save what you learned, or call `finish_task`."
                elif fn_name == "send_discord_cmd":
                    obs = await send_and_wait_target_bot(ctx.channel, args.get("command", TARGET_HELP_CMD).strip(), TARGET_BOT_ID)
                elif fn_name == "loop_discord_cmd":
                    obs = await handle_loop_cmd(
                        ctx.channel,
                        args.get("command", TARGET_HELP_CMD).strip(),
                        args.get("iterations", 5),
                        args.get("delay_seconds", 4.5),
                        args.get("stop_on_keywords", "captcha,ban,het luot,het tien,error"),
                        TARGET_BOT_ID
                    )
                elif fn_name == "save_learned_rule":
                    obs = save_knowledge_entry(args.get("topic", "general"), args.get("rule", ""))
                elif fn_name == "read_recent_messages":
                    obs = await handle_read_recent(ctx.channel, args.get("limit", 5), TARGET_BOT_ID)
                elif fn_name == "wait_seconds":
                    sec = min(max(float(args.get("seconds", 5)), 1.0), 120.0)
                    print(f"   [WAIT] Tam nghi {sec}s...")
                    await asyncio.sleep(sec + random.uniform(0.2, 0.8))
                    obs = await handle_read_recent(ctx.channel, 3, TARGET_BOT_ID)
                elif fn_name == "click_button":
                    obs = await handle_click_button(ctx.channel, int(args["message_id"]), args["button_label"])
                elif fn_name == "select_dropdown":
                    obs = await handle_select_dropdown(ctx.channel, int(args["message_id"]), args["option_value"])
                elif fn_name == "submit_modal":
                    obs = await handle_submit_modal(ctx.channel, args.get("fields_json", "{}"))
                elif fn_name == "finish_task":
                    for chunk in split_message(f"[Bao Cao Self-Agent - Buoc {step}]\n{args.get('report', 'Hoan tat.')}"):
                        await ctx.send(chunk)
                    return
                else:
                    obs = "Invalid tool name."

                print(f"   [OBSERVATION] {obs[:240].replace(chr(10), ' ')}...")
                messages.append({"role": "tool", "tool_call_id": tc["id"], "name": fn_name, "content": obs})

        await ctx.send(f"[Self-Agent] Da chay xong phien gioi han ({max_steps} buoc).")
    finally:
        AGENT_RUNNING = False
        STOP_REQUESTED = False

@bot.command(name="agent")
async def run_local_agent(ctx: commands.Context, *, goal: str = "Doc shelp, luu luat choi va thu nghiem cac lenh"):
    await execute_agent_loop(ctx, goal, max_steps=25)

@bot.command(name="farm")
async def run_infinite_farm(ctx: commands.Context, *, goal: str = "Tu dong kham pha lenh, luu luat vao so tay va xoay vong cay tai nguyen (sjfm, scauca, sdaomo, ssanthu) lien tuc"):
    await execute_agent_loop(ctx, goal, max_steps=None)

@bot.event
async def on_message(message):
    if message.author.id == bot.user.id and message.content.startswith(("[Self-Agent", "[Bao Cao", "[Ket Qua", "⚠️")):
        return
    if message.author.id in (OWNER_ID, bot.user.id):
        ctx = await bot.get_context(message)
        if ctx.valid:
            await bot.invoke(ctx)

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        return
    await ctx.send(f"Loi lenh: `{error}`")

@bot.event
async def on_ready():
    print("==================================================")
    print("Self-Agent (Local Qwen3.5 - Stateful Infinite) da san sang!")
    print(f"Tai khoan: {bot.user} (ID: {bot.user.id})")
    print(f"Target Bot ID: {TARGET_BOT_ID} | Help Cmd: {TARGET_HELP_CMD}")
    print("==================================================")

if __name__ == '__main__':
    bot.run(USER_TOKEN)
