import os
import re
import json
import aiohttp
from typing import Optional
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, '.env'))

LOCAL_LLM_URL = os.getenv("LOCAL_LLM_URL", "http://127.0.0.1:8080/v1/chat/completions").strip()
LOCAL_MODEL_NAME = os.getenv("LOCAL_MODEL_NAME", "Huihui-Qwen3.5-9B-abliterated.Q6_K.gguf").strip()

CHAT_MEMORIES = {}

def get_chat_memory(channel_id: int) -> list:
    if channel_id not in CHAT_MEMORIES:
        CHAT_MEMORIES[channel_id] = []
    return CHAT_MEMORIES[channel_id]

def strip_thinking_process(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<(thought|thinking|reasoning|think)>[\s\S]*?</\1>", "", text, flags=re.IGNORECASE)
    return text.strip()

def split_message(text: str, limit: int = 1900) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks, current_chunk, current_length = [], [], 0
    for line in text.split("\n"):
        if len(line) > limit:
            if current_chunk:
                chunks.append("\n".join(current_chunk))
                current_chunk, current_length = [], 0
            for i in range(0, len(line), limit):
                chunks.append(line[i:i+limit])
            continue
        if current_length + len(line) + 1 > limit:
            chunks.append("\n".join(current_chunk))
            current_chunk, current_length = [line], len(line)
        else:
            current_chunk.append(line)
            current_length += len(line) + 1
    if current_chunk:
        chunks.append("\n".join(current_chunk))
    return chunks

AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "send_discord_cmd",
            "description": "Gui mot lenh chat don le vao kenh Discord hien tai (vi du: shelp, sdaily, sbal, shunt) va doc ket qua phan hoi.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Chuoi lenh chinh xac muon gui vao kenh"
                    }
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "loop_discord_cmd",
            "description": "Tu dong chay lap di lap lai mot lenh Discord nhieu lan lien tuc, tu dong doc phan hoi sau moi luot, xu ly cooldown va dung lai khi dat so luot hoac gap dieu kien dung.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Chuoi lenh muon chay lap lai (vi du: shunt, sfish, swork)"
                    },
                    "iterations": {
                        "type": "integer",
                        "description": "So lan muon lap lai toi da (mac dinh 5, toi da 50)"
                    },
                    "delay_seconds": {
                        "type": "number",
                        "description": "Thoi gian nghi giua cac lan gui lenh tinh bang giay (vi du: 3.5)"
                    },
                    "stop_on_keywords": {
                        "type": "string",
                        "description": "Cac tu khoa phan cach boi dau phay; neu tin nhan phan hoi cua bot chua tu khoa nay thi lap tuc dung vong lap (vi du: het luot, captcha, ban, error, het tien)"
                    }
                },
                "required": ["command", "iterations", "delay_seconds"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_recent_messages",
            "description": "Doc danh sach cac tin nhan va embed gan nhat trong kenh Discord hien tai de kiem tra trang thai, ket qua lenh hoac cooldown cua bot muc tieu.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "So luong tin nhan gan nhat muon doc (tu 1 den 15)"
                    }
                },
                "required": ["limit"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "wait_seconds",
            "description": "Tam dung agent trong mot khoang thoi gian (giay) de cho bot muc tieu hoi cooldown hoac hoan tat xu ly truoc khi doc/gui lenh tiep.",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {
                        "type": "number",
                        "description": "So giay can cho (tu 1 den 120)"
                    }
                },
                "required": ["seconds"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "click_button",
            "description": "Bam that mot nut (Button) tren tin nhan cua bot muc tieu theo nhan (label) cua nut.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message_id": {"type": "string", "description": "ID tin nhan chua nut can bam"},
                    "button_label": {"type": "string", "description": "Ten hien thi tren nut"}
                },
                "required": ["message_id", "button_label"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "select_dropdown",
            "description": "Chon mot muc trong menu tha xuong (Select Menu) cua bot muc tieu.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message_id": {"type": "string", "description": "ID tin nhan chua menu tha xuong"},
                    "option_value": {"type": "string", "description": "Gia tri (val=...) hoac ten hien thi (label) cua muc muon chon"}
                },
                "required": ["message_id", "option_value"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "submit_modal",
            "description": "Dien va gui bieu mau Modal that neu thao tac bam nut mo ra hop thoai nhap lieu.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fields_json": {"type": "string", "description": "Chuoi JSON anh xa ten o nhap lieu voi gia tri muon dien"}
                },
                "required": ["fields_json"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "finish_task",
            "description": "Ket thuc phien tuong tac va xuat bao cao tong ket.",
            "parameters": {
                "type": "object",
                "properties": {
                    "report": {"type": "string", "description": "Bao cao chi tiet ket qua"}
                },
                "required": ["report"]
            }
        }
    }
]

async def query_local_brain(messages: list, use_tools: bool = True) -> dict:
    payload = {
        "model": LOCAL_MODEL_NAME,
        "messages": messages,
        "temperature": 0.2,
        "top_p": 0.9,
        "presence_penalty": 0.0 if use_tools else 1.1,
        "max_tokens": 2048
    }
    if use_tools:
        payload["tools"] = AGENT_TOOLS
        payload["tool_choice"] = "auto"

    async with aiohttp.ClientSession() as session:
        async with session.post(LOCAL_LLM_URL, json=payload, timeout=60.0) as resp:
            if resp.status != 200:
                err_body = await resp.text()
                raise RuntimeError(f"llama-server HTTP {resp.status}: {err_body}")
            data = await resp.json()
            return data["choices"][0]["message"]

async def ask_local_qwen(prompt: str, channel_id: int) -> Optional[str]:
    messages = [{"role": "system", "content": "Ban la tro ly AI thong minh, tra loi ngan gon bang tieng Viet."}]
    for turn in get_chat_memory(channel_id)[-10:]:
        messages.append(turn)
    messages.append({"role": "user", "content": prompt})

    try:
        msg = await query_local_brain(messages, use_tools=False)
        clean_reply = strip_thinking_process(msg.get("content", ""))
        if clean_reply:
            return clean_reply + f"\n\n*(Local GPU: {LOCAL_MODEL_NAME})*"
    except Exception as e:
        print(f"[Local Qwen Error]: {e}")
    return None
