"""Generate and insert six same-sex demo DM conversations.

Each conversation is written by one free OpenRouter agent and inserted between
the four judge demo accounts. Run with PGDSN set.
"""

import concurrent.futures
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = Path(os.environ.get(
    "OPENROUTER_KEY_FILE",
    r"C:\Users\User\AppData\Local\Temp\opencode\openrouter_key.txt",
))
DSN = os.environ["PGDSN"]

MODEL = "meta/muse-ember-1.1:free"
SYSTEM = (
    "You write one private direct-message conversation between two women who "
    "know each other from Sakinah, a Muslim community forum. Write like real "
    "people texting: short, specific, warm, occasionally messy. Never mention AI "
    "or prompts. No lectures. Output JSON only."
)

PREMISES = [
    ("Amina", "Zainab", "Zainab checked in after Amina missed a community walk; Amina admits she is exhausted from caring for her mother and asks for help with Thursday."),
    ("Zainab", "Aisha", "Aisha asks Zainab to look over a job application; Zainab notices Aisha has undersold herself and says so."),
    ("Aisha", "Fatima", "Fatima is anxious about hosting her first iftar since moving flats; Aisha offers to come early and bring a dish."),
    ("Amina", "Aisha", "Amina needs a reference for a volunteering role; Aisha is happy to help but needs the dates and a reminder."),
    ("Zainab", "Fatima", "Fatima's mother-in-law has opinions about the wedding menu; Zainab helps her rehearse one kind, firm sentence."),
    ("Amina", "Fatima", "Fatima checks on Amina after a forum post about guilt; Amina admits she has not slept and they make a small plan for Saturday."),
]

FORMAT = """Return exactly:
{"messages":["message 1","message 2",... exactly 10 strings ...]}
The messages alternate: 1 from the first person, 2 from the second, and so on.
Each message is 8-30 words. No speaker labels. No text outside the JSON."""


def load_key():
    return KEY_FILE.read_text(encoding="utf-8").strip()


def clean_json(raw):
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON")
    return json.loads(s[start:end + 1])


def generate(item):
    i, (a, b, premise) = item
    user = (
        f"Conversation {i + 1}: {a} and {b}. {premise}\n"
        "They are both women, both members, and comfortable being honest with "
        "each other. Include one concrete time, place, or task. End on a warm, "
        "ordinary note, not a motivational quote.\n\n" + FORMAT
    )
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": user},
        ],
        "max_tokens": 1400,
        "temperature": 0.85,
        "reasoning": {"effort": "low"},
    }
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + load_key(),
            "Content-Type": "application/json",
            "HTTP-Referer": "https://sakinah.clankerresearch.org",
            "X-Title": "Sakinah demo DMs",
        },
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                d = json.load(r)
            content = (d.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            msgs = clean_json(content).get("messages")
            if not isinstance(msgs, list) or len(msgs) != 10:
                raise ValueError("need 10 messages")
            msgs = [str(m).strip() for m in msgs]
            if any(not (4 <= len(m.split()) <= 45) for m in msgs):
                raise ValueError("message length")
            if any(re.search(r"\b(as an ai|language model|prompt)\b", m, re.I) for m in msgs):
                raise ValueError("meta")
            return i, msgs
        except Exception as e:
            if attempt == 3:
                raise
            time.sleep(3 + attempt * 4)


def main():
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        results = dict(ex.map(generate, list(enumerate(PREMISES))))
    for i in sorted(results):
        print(f"--- DM {i + 1}: {PREMISES[i][0]} / {PREMISES[i][1]} ---")
        for j, m in enumerate(results[i]):
            print(("A" if j % 2 == 0 else "B") + f"{j}: {m}")

    with psycopg.connect(DSN) as con:
        people = {}
        for email in ("amina@sakinah.demo", "zainab@sakinah.demo",
                      "aisha@sakinah.demo", "fatima@sakinah.demo"):
            row = con.execute(
                "SELECT p.id FROM profiles p JOIN users u ON u.id = p.id WHERE u.email = %s",
                (email,),
            ).fetchone()
            if not row:
                raise RuntimeError(f"missing demo user {email}")
            people[email.split("@")[0]] = row[0]
        order = ["amina", "zainab", "aisha", "fatima"]
        pairs = [(0, 1), (1, 2), (2, 3), (0, 2), (1, 3), (0, 3)]
        now = datetime.now(timezone.utc)
        conv_count = msg_count = 0
        for i, (a, b) in enumerate(pairs):
            cid = hashlib.md5(f"or-dm-{i}".encode()).hexdigest()
            start = now - timedelta(days=12 - i, hours=(i * 5) % 9, minutes=(i * 17) % 60)
            con.execute(
                "INSERT INTO conversations (id,a,b,created_at) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (id) DO NOTHING",
                (cid, people[order[a]], people[order[b]], start.isoformat()),
            )
            for j, text in enumerate(results[i]):
                mid = hashlib.md5(f"or-dm-{i}-{j}".encode()).hexdigest()
                sender = people[order[a]] if j % 2 == 0 else people[order[b]]
                at = start + timedelta(minutes=7 + j * 13 + (i + j) % 9)
                read_at = None if j == 9 else at.isoformat()
                con.execute(
                    "INSERT INTO messages (id,conversation_id,sender_id,text,created_at,read_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                    (mid, cid, sender, text, at.isoformat(), read_at),
                )
                msg_count += 1
            conv_count += 1
        con.commit()
    print(f"inserted conversations={conv_count} messages={msg_count}")


if __name__ == "__main__":
    main()
