import json
import os
import re
import sys
import random
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo-threads.jsonl")
URL = "http://127.0.0.1:11434/api/generate"
MODEL = "qwen2.5:0.5b"

TOPICS = [
    ("Balancing a demanding job with the five prayers", "Yusuf", "Amina"),
    ("Struggling to wake up for Fajr in winter", "Bilal", "Khadija"),
    ("How do you keep your phone from eating your evenings?", "Omar", "Safiya"),
    ("Learning tajweed as an adult without a teacher nearby", "Ibrahim", "Maryam"),
    ("Building a halal freelance business from home", "Hamza", "Zainab"),
    ("Dealing with gossip at work without being rude", "Ali", "Fatima"),
    ("Saving money for Hajj while supporting family", "Musa", "Aisha"),
    ("Finding a good halaqa in a small town", "Idris", "Sumayya"),
    ("Healthy routines during Ramadan with a newborn", "Tariq", "Hafsa"),
    ("Managing anxiety with dhikr and practical steps", "Yasir", "Ruqayya"),
    ("Choosing between two job offers", "Sami", "Layla"),
    ("Keeping family ties when relatives disagree with you", "Adnan", "Nadia"),
    ("Learning to cook simple, healthy meals", "Faisal", "Hana"),
    ("The etiquette of giving advice to a friend", "Rashid", "Sara"),
    ("How to study for exams without burning out", "Khalid", "Iman"),
    ("Building a habit of reading Quran daily", "Anas", "Asma"),
    ("What to look for in a good roommate", "Junaid", "Salma"),
    ("Handling a difficult boss with patience", "Umar", "Rabia"),
    ("Starting a community garden at the masjid", "Zayd", "Nusayba"),
    ("Limiting social media without losing friends", "Talha", "Hibah"),
    ("Preparing for marriage conversations with family", "Saad", "Arwa"),
    ("Volunteering without neglecting your own family", "Ayman", "Sana"),
    ("Learning a trade after years in another career", "Faruq", "Warda"),
    ("Keeping a clean home when both spouses work", "Nabil", "Thana"),
    ("Teaching children salah without constant nagging", "Imran", "Lubna"),
    ("Dealing with comparison and envy online", "Shafiq", "Muna"),
    ("Finding halal entertainment for a family night", "Rauf", "Huda"),
    ("Exercise routines that fit around prayer times", "Fahim", "Basma"),
    ("Writing a will and sorting family paperwork", "Munir", "Ghada"),
    ("Supporting a friend through grief", "Haris", "Rahma"),
]

INSTRUCTIONS = """You are simulating a thoughtful Muslim community forum on Sakinah.
Write a realistic discussion thread between two members, {a} and {b}, about: {topic}.
Rules:
- Exactly 12 messages, alternating A and B, starting with A.
- Each message is 2-4 sentences, warm, specific, and practical.
- No preachiness, no fatwas, no quotes of hadith you are unsure about.
- Use markdown sparingly: one reply may use **bold**, one may include 2-3 bullet points starting with "- ".
- End with a brief, grounded closing reply.
Output only lines beginning with "TITLE:" then "A:" or "B:". No other text.
TITLE: <short title>
A: <message>
B: <message>
"""

def call(topic, a, b, seed):
    prompt = INSTRUCTIONS.format(topic=topic, a=a, b=b)
    body = json.dumps({
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.9, "top_p": 0.92, "num_predict": 900, "seed": seed},
    }).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.loads(r.read().decode())
    text = data.get("response", "")
    title = ""
    msgs = []
    who = None
    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"^TITLE:\s*(.+)$", line, re.I)
        if m:
            title = m.group(1).strip().strip('"')[:110]
            continue
        m = re.match(r"^([AB]):\s*(.+)$", line)
        if m:
            who = 0 if m.group(1) == "A" else 1
            msgs.append({"who": who, "text": m.group(2).strip()})
            continue
        if who is not None and line and not re.match(r"^[A-Z][a-z]+:", line):
            if msgs and len(msgs[-1]["text"]) < 1200:
                msgs[-1]["text"] += " " + line
    msgs = [m for m in msgs if len(m["text"]) > 25][:16]
    if len(msgs) < 6:
        return None
    alt = []
    for i, m in enumerate(msgs):
        alt.append({"who": i % 2, "text": m["text"]})
    return {"title": title or topic, "topic": topic, "a": a, "b": b, "messages": alt}

def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 90
    jobs = []
    for i in range(count):
        topic, a, b = TOPICS[i % len(TOPICS)]
        if i >= len(TOPICS):
            topic = topic + " (part %d)" % (i // len(TOPICS) + 1)
        jobs.append((topic, a, b, 1000 + i))
    done = 0
    with open(OUT, "w", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(call, *j): j for j in jobs}
        for fut in as_completed(futs):
            try:
                item = fut.result()
            except Exception as e:
                print("ERR", e, flush=True)
                continue
            if not item:
                continue
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
            f.flush()
            done += 1
            if done % 10 == 0:
                print(f"done {done}", flush=True)
    print(f"FINISHED {done}", flush=True)

if __name__ == "__main__":
    main()

