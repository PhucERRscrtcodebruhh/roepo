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

ACTIVE_MODALS = {}

bot = commands.Bot(command_prefix=['ai!', 'AI!'], case_insensitive=True, self_bot=True)
bot.remove_command('help')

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
    return "\n".join(parts)

async def play_sft_poc_session(channel: discord.TextChannel, cmd_text: str, target_id: int) -> str:
    """Chế độ PoC chuyên biệt cho minigame sft: bắt trọn 5 hiệp, đo số ký tự zero-width bị bóc và độ trễ từng hiệp."""
    print(f"   [SFT-POC] Khoi dong tran dau: {cmd_text}")
    sent = await channel.send(cmd_text)
    logs = []
    total_zw_bypassed = 0

    # Tự động đợi tin nhắn xác nhận "Thử Thách Gõ Tốc Độ" và bấm nút "Sẵn sàng"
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
            # Bỏ qua tin nhắn chờ "Đang tải dữ liệu game..." hoặc báo kết quả "Sai!" / "Đúng!"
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

        # Trích xuất cụm từ nằm trong dấu backtick `...` của HIỆP x/5
        m_code = re.search(r"`([^`]+)`", raw_txt)
        if not m_code:
            continue

        raw_word = m_code.group(1)
        clean_word, zw_count = strip_zero_width(raw_word)
        total_zw_bypassed += zw_count
        # Đưa về chữ thường theo đúng luật của MingSengBot và mô phỏng tốc độ gõ người thật (~0.45s - 0.85s)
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
        "**[Self-Agent Local Brain - SFT PoC Edition]:**\n"
        "- `ai!local <cau hoi>`: Chat truc tiep voi Qwen3-8B.\n"
        "- `ai!settarget <ID_BOT> <lenh_help>`: Khoa bot muc tieu.\n"
        "- `ai!agent <muc tieu>`: VD `ai!agent choi 1 van sft 100`."
    )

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

@bot.command(name="agent")
async def run_local_agent(ctx: commands.Context, *, goal: str = "Doc shelp, kiem tra so du va nhan thuong sdaily"):
    if ALLOWED_GUILD_ID and getattr(ctx.guild, "id", 0) != ALLOWED_GUILD_ID:
        await ctx.send("Lenh nay bi khoa chi cho phep chay trong Server Test (ALLOWED_GUILD_ID).")
        return

    last_cmd_sig = ""
    await ctx.send(f"[Self-Agent Active] Dang khoi chay muc tieu: `{goal}`")
    system_prompt = (
        "Ban la AI Agent dieu khien tai khoan Discord de choi game va kiem thu he thong.\n"
        "QUY TAC THUC THI:\n"
        f"1. Neu trong muc tieu nguoi dung DA CHI DINH SAN ten lenh cu the (vd: `sft 100`, `sbal`, `sdaily`), hay goi THANG lenh do ngay o Buoc 1 bang `send_discord_cmd`.\n"
        "2. Khi nhan duoc bao cao `[SFT Anti-Cheat PoC Telemetry]`, tran dau `sft` da hoan tat tron ven 5 hiep -> hay goi ngay `finish_task` de tong ket bao cao PoC!\n"
        "3. Khong bao gio lap lai mot lenh da goi. Hoan thanh muc tieu la goi `finish_task` ngay. /no_think"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Muc tieu can lam ngay bay gio: {goal} /no_think"}
    ]

    for step in range(1, 10):
        print(f"\n--- [STEP {step}/9] Dang hoi Qwen3-8B ---")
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
            await ctx.send(f"[Ket Qua Buoc {step}]\n{text_out[:1800] or '(Khong co noi dung)'}")
            return

        for tc in tool_calls:
            fn_name = tc["function"]["name"]
            raw_args = tc["function"]["arguments"]
            print(f"   [TOOL CALL] {fn_name} -> {raw_args}")
            try:
                args = json.loads(raw_args)
            except Exception:
                args = {}

            current_sig = f"{fn_name}:{raw_args}"
            if current_sig == last_cmd_sig and fn_name != "finish_task":
                obs = "CANH BAO ANTI-LOOP: Ban vua goi trung lenh nay. Hay goi `finish_task` ngay!"
            else:
                last_cmd_sig = current_sig
                if fn_name == "send_discord_cmd":
                    obs = await send_and_wait_target_bot(ctx.channel, args.get("command", TARGET_HELP_CMD).strip(), TARGET_BOT_ID)
                elif fn_name == "click_button":
                    obs = await handle_click_button(ctx.channel, int(args["message_id"]), args["button_label"])
                elif fn_name == "submit_modal":
                    obs = await handle_submit_modal(ctx.channel, args.get("fields_json", "{}"))
                elif fn_name == "finish_task":
                    for chunk in split_message(f"[Bao Cao Self-Agent - Buoc {step}]\n{args.get('report', 'Hoan tat.')}"):
                        await ctx.send(chunk)
                    return
                else:
                    obs = "Chi su dung `send_discord_cmd`, `click_button`, `submit_modal` hoac `finish_task`."

            print(f"   [OBSERVATION] {obs[:240].replace(chr(10), ' ')}...")
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": obs})

    await ctx.send("[Self-Agent] Da chay xong phien test.")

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
    print("Self-Agent (Local Qwen3-8B - SFT PoC) da san sang!")
    print(f"Tai khoan: {bot.user} (ID: {bot.user.id})")
    print(f"Target Bot ID: {TARGET_BOT_ID} | Help Cmd: {TARGET_HELP_CMD}")
    print("==================================================")

if __name__ == '__main__':
    bot.run(USER_TOKEN)