#!/usr/bin/env python3
"""Build sakinah-hackathon.pptx (v2: aspect-fit images, current screenshots).

Usage: python make_pptx.py <assets_dir>
Assets are 1920x1080 PNGs named feed.png, salah.png, person.png, shorts.png,
comments.png, community.png, privacy.png, settings.png, auth.png, quran.png.
"""
import sys
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

ASSETS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("ppt-assets")
OUT = Path(__file__).parent / "sakinah-hackathon.pptx"

GREEN = RGBColor(0x14, 0x53, 0x2D)
DARK = RGBColor(0x0B, 0x24, 0x1A)
INK = RGBColor(0x13, 0x2A, 0x1F)
MUTED = RGBColor(0x55, 0x70, 0x5F)
GOLD = RGBColor(0xD9, 0xA9, 0x2C)
LIGHT = RGBColor(0xF3, 0xF7, 0xF4)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LINE = RGBColor(0xD8, 0xE2, 0xDB)
SERIF = "Georgia"
SANS = "Calibri"


def add_slide(prs, bg=LIGHT):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    shape = slide.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
    shape.fill.solid(); shape.fill.fore_color.rgb = bg
    shape.line.fill.background(); shape.shadow.inherit = False
    return slide


def box(slide, x, y, w, h):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    return tf


def para(tf, text, size=18, color=INK, font=SANS, bold=False, first=False,
         space_after=10, align=PP_ALIGN.LEFT):
    p = tf.paragraphs[0] if first else tf.add_paragraph()
    p.text = text
    p.font.size = Pt(size); p.font.color.rgb = color
    p.font.name = font; p.font.bold = bold
    p.alignment = align; p.space_after = Pt(space_after)
    p.line_spacing = 1.12
    return p


def rule(slide):
    r = slide.shapes.add_shape(1, Inches(0.55), Inches(0.52), Inches(0.55), Pt(3))
    r.fill.solid(); r.fill.fore_color.rgb = GOLD
    r.line.fill.background(); r.shadow.inherit = False


def image_fit(slide, name, x, y, w, h):
    """Insert image fitted (aspect preserved, centered) inside the box."""
    path = ASSETS / name
    if not path.exists():
        shp = slide.shapes.add_shape(1, Inches(x), Inches(y), Inches(w), Inches(h))
        shp.fill.solid(); shp.fill.fore_color.rgb = WHITE
        shp.line.color.rgb = LINE; shp.line.width = Pt(1); shp.shadow.inherit = False
        tf = shp.text_frame; tf.word_wrap = True
        para(tf, "[screenshot: %s]" % name, size=13, color=MUTED, first=True,
             align=PP_ALIGN.CENTER)
        return
    iw, ih = Image.open(path).size
    scale = min(w / (iw / 96.0), h / (ih / 96.0))
    nw, nh = (iw / 96.0) * scale, (ih / 96.0) * scale
    nx, ny = x + (w - nw) / 2, y + (h - nh) / 2
    pic = slide.shapes.add_picture(str(path), Inches(nx), Inches(ny),
                                   Inches(nw), Inches(nh))
    pic.line.color.rgb = LINE; pic.line.width = Pt(1)


def content_slide(prs, eyebrow, title, bullets, image=None, notes=None):
    slide = add_slide(prs)
    rule(slide)
    tf = box(slide, 0.55, 0.62, 6.2, 0.4)
    para(tf, eyebrow.upper(), size=13, color=GREEN, bold=True, first=True, space_after=0)
    tf = box(slide, 0.55, 0.95, 6.1, 1.3)
    para(tf, title, size=30, color=GREEN, font=SERIF, bold=True, first=True, space_after=0)
    tf = box(slide, 0.55, 2.1, 5.9, 4.8)
    for i, b in enumerate(bullets):
        para(tf, "•  " + b, size=16, color=INK, first=(i == 0), space_after=12)
    if notes:
        tf = box(slide, 0.55, 6.55, 12.2, 0.6)
        para(tf, notes, size=13.5, color=MUTED, font=SERIF, first=True, space_after=0)
    if image:
        image_fit(slide, image, 6.75, 0.55, 6.05, 6.4)
    return slide


def dark_slide(prs, eyebrow, title, sub, foot):
    slide = add_slide(prs, bg=DARK)
    tf = box(slide, 1.2, 2.0, 10.9, 0.5)
    para(tf, eyebrow.upper(), size=15, color=GOLD, bold=True, first=True,
         align=PP_ALIGN.CENTER, space_after=0)
    tf = box(slide, 1.2, 2.55, 10.9, 1.7)
    para(tf, title, size=54, color=WHITE, font=SERIF, bold=True, first=True,
         align=PP_ALIGN.CENTER, space_after=0)
    tf = box(slide, 1.2, 4.3, 10.9, 0.7)
    para(tf, sub, size=22, color=RGBColor(0xB9, 0xD2, 0xC4), font=SERIF,
         first=True, align=PP_ALIGN.CENTER, space_after=0)
    tf = box(slide, 1.2, 6.35, 10.9, 0.5)
    para(tf, foot, size=14, color=RGBColor(0x7F, 0x9B, 0x8B), first=True,
         align=PP_ALIGN.CENTER, space_after=0)
    return slide


def main():
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # 1 — title (native)
    dark_slide(prs, "Sakinah", "A calmer social space.",
               "Consent, not attention.",
               "Hackathon demo  ·  December 2026  ·  sakinah.clankerresearch.org")

    # 2 — problem
    slide = add_slide(prs)
    rule(slide)
    tf = box(slide, 0.55, 0.62, 8, 0.4)
    para(tf, "THE PROBLEM", size=13, color=GREEN, bold=True, first=True, space_after=0)
    tf = box(slide, 0.55, 0.95, 12.2, 1.6)
    para(tf, "Feeds are built to keep you scrolling,\nnot to help you belong.", size=33,
         color=GREEN, font=SERIF, bold=True, first=True, space_after=0)
    cards = [
        ("Attention first", "Ranking optimizes for rage, envy, and time-on-site — not for anything you would thank the app for."),
        ("No consent", "Visibility is all-or-nothing. Audiences, boundaries, and “only me” are afterthoughts in most products."),
        ("Never-ending", "Infinite scroll has no natural stop. Leaving feels like missing out, by design."),
    ]
    for i, (h, b) in enumerate(cards):
        x = 0.55 + i * 4.15
        shp = slide.shapes.add_shape(5, Inches(x), Inches(3.0), Inches(3.85), Inches(2.2))
        shp.fill.solid(); shp.fill.fore_color.rgb = WHITE
        shp.line.color.rgb = LINE; shp.line.width = Pt(1); shp.shadow.inherit = False
        tf = shp.text_frame; tf.word_wrap = True
        para(tf, h, size=19, color=GREEN, font=SERIF, bold=True, first=True, space_after=8)
        para(tf, b, size=14.5, color=MUTED, space_after=0)
    tf = box(slide, 0.55, 5.7, 12.2, 0.9)
    para(tf, "Sakinah flips the defaults: consent-based audiences, transparent moderation, and a feed that is allowed to end.",
         size=19, color=INK, font=SERIF, first=True, space_after=0)

    # 3 — feed
    content_slide(prs, "The feed", "Consent, not attention", [
        "You choose the audience for every post — public, connections, or only you. Nothing boosts reach.",
        "Forum threads, community posts, and shorts all live in one feed.",
        "The longer you stay, the slower pages load — and around prayer times too. A lazy attempt to prevent doomscrolling.",
        "The feed ends on purpose. Then it waits for you.",
    ], "feed.png")

    # 4 — salah + quran
    content_slide(prs, "Faith, in rhythm", "Salah times & Quran Daily", [
        "Salah Reminders is a normal account (@salah) posting the five daily prayers — no pinned card, no fake clock.",
        "Quran Daily posts one verse a day with a simple explanation (Uthmani text + Muhammad Asad translation), written for the general reader.",
        "Countdowns from Quran Daily: days to Ramadan, Eid al-Fitr, and Eid al-Adha.",
        "Times vary by location — every post says so and points to your local mosque or prayer app.",
    ], "salah.png")

    # 5 — search & profiles
    content_slide(prs, "Discovery", "Search everything public", [
        "One search across people, communities, and posts — guests included, no account needed.",
        "Public profiles show real members and their public posts.",
        "Private communities stay private; held content never appears in results.",
    ], "person.png")

    # 6 — shorts + comments
    content_slide(prs, "Shorts", "Short posts, screened comments", [
        "Members post short vertical updates — a thought, a tip, a small win.",
        "Every short has a comment section, and comments are reviewed before they appear.",
        "Harmful comments are held back; the public list only shows what passed.",
        "Moderation is visible in the interface, not buried in a policy page.",
    ], "comments.png")

    # 7 — communities
    content_slide(prs, "Community", "108 focused spaces", [
        "Repair cafés, gardens, language exchanges, maker groups — each with its own feed and forum.",
        "Posts keep the community they came from, so context travels with them.",
        "A community page shows that community's own posts, newest first — no algorithmic filler.",
    ], "community.png")

    # 8 — trust & privacy
    content_slide(prs, "Trust & safety", "Plain-language rules", [
        "Terms of Service and a Privacy Policy linked from sign-in, the rail, and Settings.",
        "New posts and comments are screened before publishing; AI review informs, humans decide reports and appeals.",
        "The policy says what is stored, why, and who processes it — no ad trackers, no selling data.",
        "Questions: legal@clankerresearch.org",
    ], "privacy.png")

    # 9 — account controls
    content_slide(prs, "Account controls", "Settings you control", [
        "Edit your profile and set a default post audience once, instead of every time.",
        "Change your password — your other sessions are signed out automatically.",
        "See every active session and revoke strangers in one tap.",
        "Download your data as JSON, any time.",
        "Delete account: password-confirmed, permanent, and thorough.",
    ], "settings.png")

    # 10 — judge demo accounts (credentials shared privately — not on this slide)
    content_slide(prs, "For judges", "Demo members, ready to go", [
        "Four demo members (Demo Human 1–4) plus a moderator account, Moderator Khan — with real posts, shorts, and comments.",
        "Logins are shared with judges privately before the session; accounts are already logged-in-ready with content in the feed.",
        "Everything you do is moderated and visible exactly like a real member's account — try posting, replying, and checking Settings.",
    ], "auth.png")

    # 11 — curated pipeline + AI videos
    slide = add_slide(prs)
    rule(slide)
    tf = box(slide, 0.55, 0.62, 10, 0.4)
    para(tf, "CONTENT PIPELINE", size=13, color=GREEN, bold=True, first=True, space_after=0)
    tf = box(slide, 0.55, 0.95, 12.2, 1.1)
    para(tf, "Scrape, grade, ingest — plus AI video", size=31, color=GREEN,
         font=SERIF, bold=True, first=True, space_after=0)
    steps = [
        ("1 · STREAM", "Public datasets on Hugging Face — Reddit, Bluesky, X, and CC-BY YouTube videos — streamed row by row."),
        ("2 · GRADE", "Barakah Score 1–10 on knowledge, tranquility, and family-friendliness. Only ≥7 survives, with a reflection prompt."),
        ("3 · INGEST", "Survivors upload through a keyed ingest API as moderated feed posts, embeds, and shorts — deduped by id."),
        ("4 · AI VIDEO", "Motif-Video-2B renders short clips on cloud GPUs (agents write prompts, edits extend shots); clips land on the server's SD card."),
    ]
    for i, (h, b) in enumerate(steps):
        x = 0.55 + i * 3.18
        shp = slide.shapes.add_shape(5, Inches(x), Inches(2.4), Inches(2.95), Inches(2.7))
        shp.fill.solid(); shp.fill.fore_color.rgb = WHITE
        shp.line.color.rgb = LINE; shp.line.width = Pt(1); shp.shadow.inherit = False
        tf = shp.text_frame; tf.word_wrap = True
        para(tf, h, size=16, color=GREEN, bold=True, first=True, space_after=8)
        para(tf, b, size=13.5, color=MUTED, space_after=0)
        if i < 3:
            tf = box(slide, x + 2.9, 3.35, 0.35, 0.6)
            para(tf, "›", size=28, color=GOLD, bold=True, first=True, space_after=0)
    tf = box(slide, 0.55, 5.55, 12.2, 1.2)
    para(tf, "Everything is checkpointed and resumable: scrape jobs save progress continuously, and re-uploads dedupe instead of duplicating.",
         size=17, color=INK, font=SERIF, first=True, space_after=0)

    # 12 — production engineering
    content_slide(prs, "Under the hood", "Built to stay up", [
        "Single self-hosted Python service + SQLite (WAL) behind a Cloudflare Tunnel — no database server to babysit.",
        "Services auto-restart on failure and on boot; the SD card holds generated media, root disk stays lean.",
        "Strict CSP, hashed passwords and sessions, role-gated moderation, uniform 404s that never leak what exists.",
        "The public read API was retired; access is through the website and a private ingest key only.",
    ], None,
        notes="Standalone Colab/FigJam pipeline: sakinah_colab_curator.ipynb + lightning_gen.py")

    # 13 — closing (native)
    dark_slide(prs, "Sakinah", "Less noise.",
               "More room for the people in front of you.",
               "sakinah.clankerresearch.org  ·  Demo · December 2026")

    prs.save(str(OUT))
    print("saved %s (%d slides)" % (OUT, len(prs.slides._sldIdLst)))


if __name__ == "__main__":
    main()
