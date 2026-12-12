import asyncio
import json
import random
import discord
from local_brain import query_local_brain, strip_thinking_process

FARMER_SYSTEM_PROMPT = (
    "You are an autonomous Discord game-playing agent. "
    "Analyze the latest bot messages, embeds, and buttons in the channel. "
    "Use the provided tools to farm resources, handle cooldowns with wait_seconds, "
    "click interactive buttons, or loop commands efficiently. "
    "If you encounter a captcha, ban warning, or complete the user's goal, immediately call finish_task."
)

def serialize_channel_history(messages: list[discord.Message]) -> str:
    lines = []
    for m in reversed(messages):
        parts = [f"[MsgID: {m.id}] {m.author.name}: {m.content}"]
        for emb in m.embeds:
            emb_text = f"Title: {emb.title or ''} | Desc: {emb.description or ''}"
            if emb.fields:
                fields_str = " ; ".join(f"{f.name}: {f.value}" for f in emb.fields)
                emb_text += f" | Fields: {fields_str}"
            parts.append(f"  [Embed] {emb_text}")
        if m.components:
            btns = []
            for row in m.components:
                for child in row.children:
                    if isinstance(child, discord.Button):
                        btns.append(f"Button(label='{child.label}', disabled={child.disabled})")
                    elif isinstance(child, discord.SelectMenu):
                        opts = [f"{o.label}(val={o.value})" for o in child.options]
                        btns.append(f"Dropdown({', '.join(opts)})")
            if btns:
                parts.append(f"  [Components] {' | '.join(btns)}")
        lines.append("\n".join(parts))
    return "\n---\n".join(lines)

async def execute_tool_call(channel: discord.TextChannel, tool_name: str, args: dict) -> str:
    if tool_name == "send_discord_cmd":
        cmd = args.get("command", "").strip()
        await channel.send(cmd)
        await asyncio.sleep(random.uniform(2.0, 3.2))
        recent = [m async for m in channel.history(limit=4)]
        return f"Sent '{cmd}'. Latest channel state:\n{serialize_channel_history(recent)}"

    if tool_name == "loop_discord_cmd":
        cmd = args.get("command", "").strip()
        iterations = min(int(args.get("iterations", 5)), 50)
        delay = max(float(args.get("delay_seconds", 3.5)), 1.5)
        raw_kw = args.get("stop_on_keywords", "")
        stop_kws = [k.strip().lower() for k in raw_kw.split(",") if k.strip()]
        logs = []
        for i in range(1, iterations + 1):
            await channel.send(cmd)
            jitter = random.uniform(0.3, 1.2)
            await asyncio.sleep(delay + jitter)
            recent = [m async for m in channel.history(limit=3)]
            snapshot = serialize_channel_history(recent)
            logs.append(f"Turn {i}: {snapshot[:300]}")
            lower_snap = snapshot.lower()
            hit_kw = next((kw for kw in stop_kws if kw in lower_snap), None)
            if hit_kw:
                logs.append(f"Stopped early at turn {i} due to keyword: '{hit_kw}'")
                break
        return "\n".join(logs[-5:])

    if tool_name == "read_recent_messages":
        limit = min(max(int(args.get("limit", 5)), 1), 15)
        recent = [m async for m in channel.history(limit=limit)]
        return serialize_channel_history(recent)

    if tool_name == "wait_seconds":
        sec = min(max(float(args.get("seconds", 5)), 1.0), 120.0)
        await asyncio.sleep(sec + random.uniform(0.2, 0.8))
        recent = [m async for m in channel.history(limit=4)]
        return f"Waited {sec}s. Current channel state:\n{serialize_channel_history(recent)}"

    if tool_name == "click_button":
        msg_id = int(args.get("message_id", 0))
        target_label = args.get("button_label", "").strip().lower()
        target_msg = await channel.fetch_message(msg_id)
        for row in target_msg.components:
            for child in row.children:
                if isinstance(child, discord.Button) and child.label and target_label in child.label.lower():
                    await child.click()
                    await asyncio.sleep(2.0)
                    recent = [m async for m in channel.history(limit=3)]
                    return f"Clicked button '{child.label}'. Updated state:\n{serialize_channel_history(recent)}"
        return f"Button '{target_label}' not found on message {msg_id}."

    if tool_name == "select_dropdown":
        msg_id = int(args.get("message_id", 0))
        opt_val = args.get("option_value", "").strip().lower()
        target_msg = await channel.fetch_message(msg_id)
        for row in target_msg.components:
            for child in row.children:
                if isinstance(child, discord.SelectMenu):
                    matched = next(
                        (o for o in child.options if opt_val in o.value.lower() or opt_val in o.label.lower()),
                        None
                    )
                    if matched:
                        await child.choose(matched)
                        await asyncio.sleep(2.0)
                        recent = [m async for m in channel.history(limit=3)]
                        return f"Selected '{matched.label}'. Updated state:\n{serialize_channel_history(recent)}"
        return f"Dropdown option '{opt_val}' not found on message {msg_id}."

    return f"Unknown tool: {tool_name}"

async def run_autonomous_farm(channel: discord.TextChannel, user_goal: str, max_steps: int = 30) -> str:
    initial_msgs = [m async for m in channel.history(limit=5)]
    history_window = [
        {"role": "system", "content": FARMER_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Goal: {user_goal}\n\nInitial channel context:\n{serialize_channel_history(initial_msgs)}"
        }
    ]

    for step in range(max_steps):
        if len(history_window) > 12:
            history_window = history_window[:2] + history_window[-8:]

        assistant_msg = await query_local_brain(history_window, use_tools=True)
        history_window.append(assistant_msg)

        tool_calls = assistant_msg.get("tool_calls")
        if not tool_calls:
            content = strip_thinking_process(assistant_msg.get("content", ""))
            history_window.append({
                "role": "user",
                "content": "Do not stop with plain text. Call a tool to continue farming or call finish_task if done."
            })
            if step >= max_steps - 1:
                return content or "Reached max steps."
            continue

        for tc in tool_calls:
            fn_name = tc["function"]["name"]
            raw_args = tc["function"].get("arguments", "{}")
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args

            if fn_name == "finish_task":
                return args.get("report", "Task finished.")

            observation = await execute_tool_call(channel, fn_name, args)
            history_window.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "name": fn_name,
                "content": observation
            })

    return "Stopped after reaching maximum autonomous steps."
