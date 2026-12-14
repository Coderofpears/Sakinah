import json, os, random, hashlib, datetime
import psycopg

DSN = os.environ["PGDSN"]
random.seed(42)
NOW = datetime.datetime.now(datetime.timezone.utc)
threads = [json.loads(l) for l in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo-threads.jsonl"), encoding="utf-8") if l.strip()]

def rid(seed):
    return hashlib.md5(seed.encode()).hexdigest()

def iso(dt):
    return dt.isoformat()

with psycopg.connect(DSN) as con:
    people = con.execute("select id, display_name from profiles where is_bot=0 and role='member' order by created_at limit 40").fetchall()
    names = [p[0] for p in people]
    demo = con.execute("select id, display_name from profiles where display_name like 'Demo Human %' order by display_name").fetchall()
    print("people", len(names), "demos", len(demo))

    inserted_posts = inserted_comments = 0
    for ti, th in enumerate(threads):
        msgs = [m for m in th["messages"] if len(m.get("text", "")) > 20]
        if len(msgs) < 5:
            continue
        post_id = rid(f"demo-post-{ti}")
        author = names[ti % len(names)]
        created = NOW - datetime.timedelta(days=(ti % 6), hours=(ti * 3) % 20, minutes=(ti * 7) % 60)
        text = f"**{th['title'].strip().rstrip('.')}**\n\n{msgs[0]['text'].strip()}\n\n- What has actually helped you here?\n- What would you add for someone in the same situation?"
        con.execute(
            "insert into posts (id,author_id,type,text,audience,custom_to,recommend,media_url,community_id,moderation_state,moderation_note,ai_review,ai_models,ai_rationale,created_at)"
            " values (%s,%s,'post',%s,'public','[]',1,'',null,'active','','','','',%s)"
            " on conflict (id) do nothing",
            (post_id, author, text, iso(created)),
        )
        inserted_posts += 1
        c_author = names[(ti + 1) % len(names)]
        if c_author == author:
            c_author = names[(ti + 2) % len(names)]
        for mi, m in enumerate(msgs[1:], start=1):
            cid = rid(f"demo-comment-{ti}-{mi}")
            at = created + datetime.timedelta(minutes=mi * (7 + (ti + mi) % 19))
            con.execute(
                "insert into comments (id,post_id,author_id,text,parent_id,created_at) values (%s,%s,%s,%s,null,%s) on conflict (id) do nothing",
                (cid, post_id, c_author if mi % 2 == 0 else author, m["text"].strip(), iso(at)),
            )
            inserted_comments += 1

    # Demo-account DM threads (visible only after logging in as a demo human).
    dm_pairs = [(0, 1), (1, 2), (2, 3), (0, 2), (1, 3), (0, 3)]
    inserted_conv = inserted_msg = 0
    for pi, (a, b) in enumerate(dm_pairs):
        th = threads[(pi * 5 + 2) % len(threads)]
        msgs = [m for m in th["messages"] if len(m.get("text", "")) > 20][:10]
        if len(msgs) < 6:
            continue
        conv_id = rid(f"demo-dm-{pi}")
        created = NOW - datetime.timedelta(days=2, hours=pi * 3)
        con.execute("insert into conversations (id,a,b,created_at) values (%s,%s,%s,%s) on conflict (id) do nothing",
                    (conv_id, demo[a][0], demo[b][0], iso(created)))
        inserted_conv += 1
        for mi, m in enumerate(msgs):
            mid = rid(f"demo-dm-msg-{pi}-{mi}")
            sender = demo[a][0] if mi % 2 == 0 else demo[b][0]
            at = created + datetime.timedelta(minutes=mi * 11)
            con.execute("insert into messages (id,conversation_id,sender_id,text,created_at,read_at) values (%s,%s,%s,%s,%s,null) on conflict (id) do nothing",
                        (mid, conv_id, sender, m["text"].strip(), iso(at)))
            inserted_msg += 1

    con.commit()
    print("posts", inserted_posts, "comments", inserted_comments, "conversations", inserted_conv, "messages", inserted_msg)

