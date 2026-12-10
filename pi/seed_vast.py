#!/usr/bin/env python3
"""Vast, neutral launch content for Sakinah.

This module replaces the old religiously-branded seed with a broad,
everyday-content platform: many communities, many members, and a thousand
plus posts spread across them. Nothing here is faith-specific. The product
still enforces consent-based audiences and calm-by-design moderation
behind the scenes; that is the platform's operating principle, not its
branding.

Everything is idempotent: rows carry deterministic ids, so re-running the
seed adds only what is missing and never duplicates or rewrites content.
"""

import hashlib
import json
import random

import db

# ---------------------------------------------------------------- members

# (username, display_name, bio, interests, avatar colour)
MEMBERS = [
    ("ada", "Ada Whitfield", "Builds small tools. Likes clean problems.",
     ["tech", "makers"], "#0f766e"),
    ("brin", "Brin Okoye", "Running coach, reluctant early riser.",
     ["fitness", "outdoors"], "#b45309"),
    ("cleo", "Cleo Marsh", "Photography and long walks.",
     ["photography", "outdoors"], "#7c3aed"),
    ("dara", "Dara Nwosu", "Reading three books at once, always.",
     ["books", "study"], "#1d4ed8"),
    ("elo", "Eloise Rand", "Garden state: tomatoes winning.",
     ["gardening", "food"], "#15803d"),
    ("farr", "Farreid Malik", "Translating things for a living.",
     ["language", "travel"], "#c2410c"),
    ("gwen", "Gwen Halversdottir", "Knits in public, argues in private.",
     ["crafts", "games"], "#be123c"),
    ("hana", "Hana Sato", "Ceramics studio, mostly mugs.",
     ["crafts", "art"], "#a16207"),
    ("ines", "Ines Delgado", "Recipe tester. Sweet or savoury, both.",
     ["food", "health"], "#0e7490"),
    ("jonah", "Jonah Petersen", "Fixes bikes, rides badly.",
     ["makers", "outdoors"], "#4d7c0f"),
    ("kiya", "Kiya Adeyemi", "Sound engineer. Listens too closely.",
     ["music", "art"], "#6d28d9"),
    ("lars", "Lars Bergstrom", "Carpentry, and the occasional bench.",
     ["makers", "crafts"], "#92400e"),
    ("mina", "Mina Petrov", "Studies cognition. Naps strategically.",
     ["science", "study"], "#1e40af"),
    ("nour", "Nour Haddad", "Writes about cities and how they feel.",
     ["travel", "books"], "#0f766e"),
    ("oria", "Omar Reyes", "Coffee, keyboards, and long replies.",
     ["tech", "food"], "#b45309"),
    ("priya", "Priya Raman", "Teaches maths to teenagers patiently.",
     ["study", "science"], "#7c3aed"),
    ("quinn", "Quinn Fletcher", "Trail maps and bad sandwiches.",
     ["outdoors", "food"], "#15803d"),
    ("raha", "Raha Suli", "Watercolours, mostly rain.",
     ["art", "crafts"], "#c2410c"),
    ("samir", "Samir Aziz", "Repairs anything with a circuit board.",
     ["tech", "makers"], "#be123c"),
    ("tova", "Tova Lindqvist", "Board games, and keeping score.",
     ["games", "books"], "#a16207"),
    ("ulya", "Ulya Karim", "Language exchange partner, patient.",
     ["language", "travel"], "#0e7490"),
    ("veda", "Veda Marks", "Veterinary nurse. Softest hands in the ward.",
     ["health", "outdoors"], "#4d7c0f"),
    ("wale", "Wale Aminu", "Grows chillies nobody ordered.",
     ["gardening", "food"], "#6d28d9"),
    ("xio", "Xio Martinez", "Film camera enthusiast, digital skeptic.",
     ["photography", "art"], "#92400e"),
    ("yasu", "Yasu Tanaka", "Runs a small community library.",
     ["books", "crafts"], "#1e40af"),
    ("zein", "Zeinab Osman", "Physio exercises, daily, no excuses.",
     ["fitness", "health"], "#0f766e"),
    ("ari", "Ari Solberg", "Sails badly, complains well.",
     ["outdoors", "games"], "#b45309"),
    ("bex", "Bex Turner", "Mends clothes instead of replacing them.",
     ["crafts", "makers"], "#7c3aed"),
    ("casper", "Casper Nyman", "Documents everything with photos.",
     ["photography", "books"], "#1d4ed8"),
    ("dina", "Dina Farouk", "Bakes bread at unreasonable hours.",
     ["food", "crafts"], "#15803d"),
    ("efra", "Efra Mendez", "Piano, badly, every evening.",
     ["music", "art"], "#c2410c"),
    ("farah", "Farah Qureshi", "Garden planner, spreadsheet enthusiast.",
     ["gardening", "study"], "#be123c"),
    ("guido", "Guido Ferri", "Cooks by feel, measures never.",
     ["food", "travel"], "#a16207"),
    ("hoyt", "Hoyt Barrera", "Builds furniture from salvaged wood.",
     ["makers", "crafts"], "#0e7490"),
    ("iva", "Iva Novak", "Chess puzzles and terrible openings.",
     ["games", "study"], "#4d7c0f"),
    ("juno", "Juno Park", "Sketchbooks full of strangers' backs.",
     ["art", "photography"], "#6d28d9"),
    ("kofi", "Kofi Mensah", "Runs a repair cafe on Saturdays.",
     ["makers", "tech"], "#92400e"),
    ("lena", "Lena Fischer", "Grows herbs on a windowsill.",
     ["gardening", "food"], "#1e40af"),
    ("milo", "Milo Grant", "Studies sleep. Sleeps poorly.",
     ["science", "health"], "#0f766e"),
    ("nina", "Nina Volkov", "Translates poetry, argues about commas.",
     ["language", "books"], "#b45309"),
    ("ossa", "Ossa Diarra", "Trains for a marathon she regrets.",
     ["fitness", "outdoors"], "#7c3aed"),
    ("paz", "Paz Alvarez", "Sews costumes for a small theatre.",
     ["crafts", "art"], "#1d4ed8"),
    ("quer", "Quer Rolon", "Records city sounds at night.",
     ["music", "photography"], "#15803d"),
    ("rema", "Rema Selim", "Teaches swimming, mostly adults.",
     ["health", "outdoors"], "#c2410c"),
    ("rui", "Rui Costa", "Repairs radios for nostalgia.",
     ["tech", "makers"], "#be123c"),
    ("sanaa", "Sanaa Idris", "Reads two novels a week somehow.",
     ["books", "study"], "#a16207"),
    ("theo", "Theo Lindo", "Keeps a vegetable journal.",
     ["gardening", "science"], "#0e7490"),
    ("uma", "Uma Krish", "Puzzle hunts and long bus rides.",
     ["games", "travel"], "#4d7c0f"),
    ("vera", "Vera Sten", "Paints kitchens for a living.",
     ["art", "crafts"], "#6d28d9"),
    ("wim", "Wim de Vries", "Cycles to work in any weather.",
     ["outdoors", "fitness"], "#92400e"),
    ("xima", "Ximena Roes", "Knows every plant by its weeds.",
     ["gardening", "outdoors"], "#1e40af"),
    ("yusuf", "Yusuf Bakri", "Fixes laptops, explains nothing.",
     ["tech", "study"], "#0f766e"),
    ("zola", "Zola Mthembu", "Runs a neighbourhood reading group.",
     ["books", "games"], "#b45309"),
]

# ------------------------------------------------------------ communities

# (name, icon, description, topic)
COMMUNITIES = [
    ("Small Tools & Scripts", "\U0001f527", "Tiny programs that solve one problem well.", "tech"),
    ("Keyboard Club", "⌨️", "Layouts, switches, and regrettable purchases.", "tech"),
    ("Repair Cafe", "\U0001f50c", "Fix it instead of replacing it.", "tech"),
    ("Linux Corner", "\U0001f427", "Distros, terminals, and patience.", "tech"),
    ("Home Network", "\U0001f4e1", "Routers, mesh, and where to put the box.", "tech"),
    ("Privacy Basics", "\U0001f512", "Practical protection without the paranoia.", "tech"),
    ("Woodshop", "\U0001fa9a", "Hand tools, joints, and sawdust.", "makers"),
    ("Ceramics Studio", "\U0001f3fa", "Kilns, glazes, and wobbly mugs.", "crafts"),
    ("Sewing Room", "\U0001f9f5", "Mending, patterns, and visible mending.", "crafts"),
    ("Paper & Fold", "\U0001f4c4", "Origami, bookbinding, and flat things.", "crafts"),
    ("Menders", "\U0001faa1", "Clothing repaired rather than retired.", "crafts"),
    ("Miniature Makers", "\U0001f3d7️", "Small scale, large patience.", "makers"),
    ("3D Printers", "\U0001f5b2️", "Slicers, settings, and failed prints.", "makers"),
    ("Electronics Bench", "⚡", "Solder, multimeters, and burnt fingers.", "makers"),
    ("Salvage Builds", "\U0001f32f️", "Furniture from what was thrown out.", "makers"),
    ("Marathon Training", "\U0001f3c3", "Miles, pacing, and questionable knees.", "fitness"),
    ("Strength Room", "\U0001f3cb️", "Lifting, programming, and rest days.", "fitness"),
    ("Mobility & Stretch", "\U0001f9ce", "The exercises everyone skips.", "health"),
    ("Early Risers", "\U0001f324️", "Before six, voluntarily.", "fitness"),
    ("Trail Notes", "\U0001f97e", "Routes, elevation, and muddy boots.", "outdoors"),
    ("Camping & Wild", "⛺", "Pitches, weather, and cooking outside.", "outdoors"),
    ("Cycling Club", "\U0001f6b2", "Road, gravel, and weather excuses.", "outdoors"),
    ("Sailing Log", "⛵", "Small boats and bigger complaints.", "outdoors"),
    ("Window Gardens", "\U0001fab4", "Herbs on a sill, city style.", "gardening"),
    ("Allotments", "\U0001f30b", "Shared plots and communal disputes.", "gardening"),
    ("Seed Swaps", "\U0001f331", "Seeds for seeds, no money involved.", "gardening"),
    ("Compost Talk", "\U0001f342", "Waste in, soil out.", "gardening"),
    ("Weeknight Cooking", "\U0001f373", "Fast, cheap, and edible.", "food"),
    ("Sourdough Club", "\U0001f35e", "Starters, schedules, and crumb shots.", "food"),
    ("Pantry Rules", "\U0001fad6", "What to do with what is already open.", "food"),
    ("Recipe Testing", "\U0001f9ea", "Cooked twice, written once.", "food"),
    ("Coffee Table", "☕", "Grind, ratio, and mild snobbery.", "food"),
    ("Language Exchange", "\U0001f5e3️", "Practice with a patient stranger.", "language"),
    ("Translation Notes", "\U0001f4dd", "Words that refuse to cross over.", "language"),
    ("Slow Reading", "\U0001f4d6", "One book, no rush.", "books"),
    ("Genre Shelf", "\U0001f4da", "Everything except literary fiction.", "books"),
    ("Neighbourhood Library", "\U0001f3db️", "Small rooms, large collections.", "books"),
    ("Study Hall", "\U0001f4d4", "Timers, notes, and honest progress.", "study"),
    ("Exams & Certs", "\U0001f4dd", "What actually worked last term.", "study"),
    ("Teaching Shop", "\U0001f3feb", "Explaining things to teenagers.", "study"),
    ("Field Notes", "\U0001f52c", "Observations from anywhere outside.", "science"),
    ("Cognition & Sleep", "\U0001f9e0", "How heads work, badly at night.", "science"),
    ("City Sketches", "\U0001f306", "Streets, light, and long lenses.", "photography"),
    ("Film Cameras", "\U0001f4f7", "Grain, patience, and expired stock.", "photography"),
    ("Darkroom", "\U0001f67e", "Red light and chemical smells.", "photography"),
    ("Watercolour", "\U0001f3a8", "Wet paper, happy accidents.", "art"),
    ("Sketchbook Daily", "✏️", "One page, however bad.", "art"),
    ("Studio Musicians", "\U0001f3b9", "Tracks, takes, and mix notes.", "music"),
    ("Piano Practice", "\U0001f3b9", "Evening scales, public suffering.", "music"),
    ("City Sounds", "\U0001f39b️", "Recorded at night, played at noon.", "music"),
    ("Board Game Night", "\U0001f3b2", "Rules arguments and scorekeeping.", "games"),
    ("Puzzle Hunt", "\U0001f9e9", "Crosswords, cryptics, and patience.", "games"),
    ("Chess Corner", "♟️", "Openings that do not work.", "games"),
    ("Long Trips", "\U0001f683", "Trains, buses, and window seats.", "travel"),
    ("Cheap Getaways", "\U0001f3d6️", "Two nights, no flights.", "travel"),
    ("Neighbourhood Guides", "\U0001f5fa️", "Written by people who live there.", "travel"),
    ("Desk Health", "\U0001fa91", "Ergonomics for people who ignore it.", "health"),
    ("Sleep Lab", "\U0001f634", "Schedules, mattresses, and regrets.", "health"),
    ("Budgeting Plain", "\U0001f4b5", "Spreadsheets without the judgement.", "finance"),
    ("First Job Notes", "\U0001f4bc", "Contracts, emails, and expectations.", "career"),
    ("Side Projects", "\U0001f6e0️", "Nights and weekends, shipped slowly.", "career"),
    ("Second Hand", "\U0001f6d2", "Buy used, fix first, sell on.", "finance"),
    ("Renters' Rights", "\U0001f3e0", "Deposits, repairs, and paperwork.", "career"),
    ("Quiet Hours", "\U0001f509", "Rest without apologising for it.", "health"),
    ("Walking Meetings", "\U0001f6b6", "Talk outside instead of indoors.", "health"),
    ("Home Office", "\U0001f4bb", "Chairs, cables, and boundaries.", "career"),
    ("Freelance Rates", "\U0001f4b0", "What to charge and how to say it.", "career"),
    ("Garden Plots", "\U0001f340", "Raised beds and shared compost.", "gardening"),
    ("Foraging Walks", "\U0001f344", "What is safe, what is not.", "outdoors"),
    ("Bird Tables", "\U0001f426", "Feeders, scopes, and identification.", "outdoors"),
    ("Cold Weather kit", "🧊", "Layers that actually work.", "outdoors"),
    ("Pantry Ferments", "\U0001fad9", "Jars, burping, and patience.", "food"),
    ("Bread & Dough", "\U0001f956", "Hydration percentages, endlessly.", "food"),
    ("Lunch Prep", "\U0001f371", "Five days, one evening.", "food"),
    ("Food Waste", "\U0001f9c4", "Stalks, skins, and second use.", "food"),
    ("Tea & Infusions", "\U0001f375", "Temperatures and steeping times.", "food"),
    ("Grilling & Smoke", "\U0001f525", "Heat control and low-and-slow.", "food"),
    ("Code Reading", "\U0001f4d3", "Reading other people's source.", "tech"),
    ("Version Control", "\U0001f33f", "Branches, merges, and regret.", "tech"),
    ("Self-Hosting", "\U0001f5a5️", "Small servers, small services.", "tech"),
    ("Retro Computing", "\U0001f4be", "Floppy disks and fond memories.", "tech"),
    ("Automation at Home", "\U0001f3e1", "Timers, sensors, and the odd switch.", "tech"),
    ("Phone Settings", "\U0001f4f1", "Battery, notifications, and calm.", "tech"),
    ("Beginners Coding", "\U0001f468‍\U0001f4bb‍\U0001f9b3", "No judgement, slow pace.", "study"),
    ("Maths Help", "\U0001f4d0", "Show the working, get unstuck.", "study"),
    ("Note Taking", "\U0001f4d2", "Systems that survive a term.", "study"),
    ("Lab Reports", "\U0001f9ea", "Method, result, and honesty.", "science"),
    ("Weather Watch", "\U0001f326️", "Local patterns and odd readings.", "science"),
    ("Garden Birds", "\U0001fab2️", "Nests, visits, and feeders.", "science"),
    ("Street Light", "\U0001f4a1", "Long exposure and city glow.", "photography"),
    ("Portrait Sessions", "\U0001f9d1", "Light, consent, and patience.", "photography"),
    ("Landscape Prints", "\U0001f5bb️", "Paper, contrast, and patience.", "photography"),
    ("Oil Painting", "\U0001f3a8", "Solvents, layers, and drying time.", "art"),
    ("Print Club", "\U0001f58A️", "Screen, lino, and ink.", "art"),
    ("Clay Figures", "\U0001f9f1", "Sculpting small and stubborn.", "crafts"),
    ("Glass & Kiln", "\U0001f525", "Hot work and cooling schedules.", "crafts"),
    ("Card Making", "\U0001f48c", "Hand-cut and sent the post.", "crafts"),
    ("Choir Practice", "\U0001f3a4", "Parts, pitches, and Wednesdays.", "music"),
    ("Guitar Restart", "\U0001f3b8", "Three chords again, slowly.", "music"),
    ("Vinyl Rooms", "\U0001f4bf", "Needles, sleeves, and crate digs.", "music"),
    ("Speedcubing", "\U0001f9ca", "Algorithms and finger tricks.", "games"),
    ("Retro Games", "\U0001f579️", "Old hardware, new arguments.", "games"),
    ("Game Nights", "\U0001f3ae", "Local, couch, and loud.", "games"),
    ("Solo Travel", "\U0001f9d3", "One bag, no itinerary.", "travel"),
    ("City Walking", "\U0001f6b6‍♂️", "No map, no plan, no harm.", "travel"),
    ("Packing Light", "\U0001f392", "Carry-on only, permanently.", "travel"),
    ("Emergency Prep", "\U0001f6a8", "Water, torches, and a plan.", "health"),
    ("First Aid Basics", "\U0001fa7a", "What to do before help arrives.", "health"),
]

# ------------------------------------------------------------------ posts

# One bank of observations per topic. Posts are composed from an observation
# plus an optional closer, so the same bank yields many distinct posts without
# repeating a sentence.
TOPICS = {
    "tech": [
        "Spent the evening deleting more than I installed. The machine is faster and I understand less.",
        "A 40-line script replaced a 400-line process. Nobody noticed for three weeks.",
        "The router moved to the hall cupboard and the whole flat stopped arguing about wifi.",
        "Turned off every notification except two. The day felt longer.",
        "Backed up the laptop for the first time in two years. It took eleven minutes.",
        "Found a settings page I did not know existed after owning the phone for four years.",
        "The printer worked first try. I am checking whether it is a trick.",
        "Switched to a plain text editor for notes and lost nothing but colour.",
        "Two-factor everywhere, one password manager, zero drama since March.",
        "The update broke the audio. The rollback fixed it. I learned to wait a week.",
        "Bought a cheap keyboard and typed twice as fast for the wrong reasons.",
        "Every 'smart' feature I disabled saved me about twenty seconds a day.",
        "Self-hosted a small photo server. It is slower than the cloud and mine.",
        "The cable management took longer than the setup and was worth it.",
        "Learned that restarting the modem fixes nine out of ten complaints.",
        "Wrote down every password reset step so future me does not have to guess.",
        "A dead laptop battery is a two-minute job if you buy the right part.",
        "Turned the screen timeout down to a minute and stopped losing drafts.",
    ],
    "makers": [
        "Built a jig so the same cut comes out the same way ten times.",
        "The drawer slides were the whole problem. Shimming them cost nothing.",
        "Repaired a lamp cord instead of buying a new lamp. Twenty minutes.",
        "Soldered a replacement jack and it has held for a year.",
        "Made a plywood bench that survives being stood on.",
        "A clamp is worth three pairs of hands and one bad idea.",
        "Sharpened chisels on a weekend and every cut since has been cleaner.",
        "Salvaged a broken table into two small shelves.",
        "Printed a replacement bracket that fits better than the original.",
        "The workshop light mattered more than the new tool.",
        "Fixed a wobbly chair by cutting one leg shorter. Duh.",
        "Kept a notebook of mistakes so I stop making the same one twice.",
        "Repainted a cabinet door instead of replacing the whole cabinet.",
        "Learned that sanding is 80 percent of the finish.",
        "A cheap caliper changed how I measure and how I cut.",
        "Built a small rack for hand tools and found space in the room.",
        "The glue-up went wrong because I was impatient. It went right because I waited.",
        "Fixed a bike derailleur with a zip tie and hope, then did it properly.",
    ],
    "crafts": [
        "Mended a coat with visible stitching instead of hiding the repair.",
        "The mug came out lopsided and I like it more than the good ones.",
        "Bound a notebook by hand and it opens flat, which machines never do.",
        "Sewed a button back on before it became a lost-button story.",
        "Knitted in public for the first time and nobody stopped staring.",
        "Glazed a batch and learned that thin coats beat thick ones.",
        "Folded 200 cranes for a project nobody asked for.",
        "Cut patterns from cardboard before cutting fabric. Cheaper lessons.",
        "Darned a sock hole until it was stronger than the original fabric.",
        "The kiln schedule was wrong by 20 degrees and it showed in every piece.",
        "Made a sampler stitch by stitch to remember what I knew.",
        "Reused an old t-shirt into a cleaning cloth and a bag.",
        "Carved a stamp from a soft block and printed it on eleven things.",
        "The embroidery hoop tension was the problem, not the thread.",
        "Started a mending basket and it has become a personality.",
        "Felted a small bowl and it is the only object I own I made.",
        "Patched denim with a scrap from an older pair. It matches better.",
        "Sewed a curtain hem twice: once badly, once well, one is hanging now.",
    ],
    "fitness": [
        "Ran eight kilometres and walked the last two without shame.",
        "Added ten minutes to the long run and paid for it on day three.",
        "Strength trained twice a week for a year. The numbers moved slowly.",
        "Rest day felt like cheating until I remembered why it exists.",
        "Swam 500 metres without stopping and then rested for twenty minutes.",
        "Stretched every morning for a month and my back stopped complaining.",
        "Walked 10,000 steps a day for six weeks. It was mostly the walking.",
        "Changed shoes and the shin pain disappeared. Buy the right shoe.",
        "Climbed stairs instead of the lift for three months. Small, free.",
        "The first five kilometres hurt. The rest became routine.",
        "Lifted lighter and added reps. Joints are happier.",
        "Trained outdoors in the rain and stopped making excuses.",
        "Paced the first half properly and survived the second half.",
        "Did mobility work instead of stretching and noticed a difference.",
        "Set a timer for 30 minutes and finished most workouts early.",
        "Ran with a friend and stopped noticing the effort.",
        "Reduced volume for two weeks and came back stronger.",
        "Logged every session and the pattern was obvious by week six.",
    ],
    "outdoors": [
        "Walked the ridge in fog and could not see two metres. Went anyway.",
        "Set up a tent in the dark and it went together fine in the morning.",
        "Cycled to work in horizontal rain and arrived warm anyway.",
        "Found a trail I had walked past for years and never entered.",
        "Camped without a pitch booking and got a good spot by luck.",
        "The lake was cold enough to end the swim early and worth it.",
        "Mapped a route with too many hills and learned my limits.",
        "Sat in the same forest for an hour and noticed eight birds.",
        "Took the long way home and it added 40 minutes and none of regret.",
        "Bought a proper waterproof and stopped turning back in rain.",
        "Hiked with poles and the descent stopped ruining knees.",
        "Wild campsites are quiet until 6am, then it is tractor season.",
        "Sailed a small boat badly and complained about it well.",
        "The sun set behind the ridge and nobody spoke for a while.",
        "Carried less weight and enjoyed the walk more.",
        "Winter swimming in November is a stupid idea I repeat yearly.",
        "Marked the route on paper because the signal died anyway.",
        "Walked a new neighbourhood on foot and learned its shape.",
    ],
    "gardening": [
        "The tomatoes won the season. Everything else was practice.",
        "Moved the herbs to the sill and they grew faster than outside.",
        "Swapped seeds with a neighbour and both our beds changed.",
        "Compost turned hot enough to steam on a cold morning.",
        "Planted garlic in autumn and harvested it in July.",
        "Raised beds need less bending and more watering.",
        "The chilies are productive and nobody ordered them.",
        "Pulled nettles by hand and the plot recovered in a month.",
        "Watered deeply less often instead of shallowly every day.",
        "A mulch layer stopped the weeds before they started.",
        "Grew potatoes in bags and harvested a surprising amount.",
        "The greenhouse needs shading by noon or everything sulks.",
        "Saved seed from the best fruit and sowed it next spring.",
        "Cut the roses back hard and they came back stronger.",
        "A windowsill fennel is a compromise I am fine with.",
        "Digged around the beds once and the soil structure improved.",
        "The allotment dispute was about a footpath. We moved it.",
        "Pruned at the wrong time and learned from one bad season.",
    ],
    "food": [
        "Cooked for five days from one shopping trip and wasted nothing.",
        "The sourdough starter is alive and slightly aggressive.",
        "Used the stale bread for crumbs and it was the best part.",
        "Changed the grind and the whole cup improved.",
        "Fermented chillies in a jar and burped them for two weeks.",
        "Cooked by feel for a year and finally started measuring.",
        "Bread at midnight is a choice I keep making.",
        "The pantry rule: use the open jar before opening a new one.",
        "Roasted vegetables twice as well as boiled ones. Obvious in hindsight.",
        "Made stock from scraps and it became the week's best soup.",
        "Tested a recipe twice and wrote down where it failed.",
        "Grilled low and slow instead of hot and fast. Better result.",
        "The lunch prep took 90 minutes and covered the whole week.",
        "Salted the pasta water properly and the sauce behaved.",
        "Fermented a cabbage into something sour and excellent.",
        "Thinned the dough and stopped fighting it.",
        "Cooked one pot and cleaned one pot. The trade was fair.",
        "Tasted as I cooked and stopped guessing at seasoning.",
    ],
    "health": [
        "Fixed the chair height and stopped ending the day with a sore neck.",
        "Slept seven nights in a row and the difference is obvious.",
        "Stretched for ten minutes daily and stopped losing the morning.",
        "Walked meetings instead of booking rooms. Fewer notes, more thinking.",
        "Swimming lessons as an adult were humbling and useful.",
        "Desk stretches every hour changed how the afternoons feel.",
        "Turned off screens an hour before bed and slept sooner.",
        "Physio exercises daily for six weeks and the knee behaves.",
        "Drank water before coffee and noticed the difference in heads.",
        "Learned to say no to a third commitment without a reason.",
        "First aid course: the practical bits stuck, the theory did not.",
        "Rest days are not lazy. They are where the progress lands.",
        "Changed the mattress and stopped negotiating with the alarm.",
        "Prepared a basic kit and stopped borrowing scissors from anyone.",
        "Sat less: standing desk, walking calls, and a longer lunch.",
        "Breathing exercises before a hard conversation actually work.",
        "Tracked sleep for a month and found the pattern in week two.",
        "Quiet hours in the phone settings saved the evenings.",
    ],
    "language": [
        "Practised with a stranger for an hour and learned more than a month of app.",
        "The word does not cross over. I stopped pretending it does.",
        "Changed my phone language and read the same menus twice.",
        "Learned 20 verbs and started understanding podcasts.",
        "Translation note: the idiom is untranslatable and I have made peace.",
        "Exchanged languages weekly and both of us improved slower together.",
        "Spoke badly for a year and now speak passably. That is the order.",
        "Recorded myself and hated it, then learned from it.",
        "Learned the polite forms early and avoided early mistakes.",
        "Read a children's book and stopped feeling proud of vocabulary.",
        "The grammar was right and the sentence was still wrong.",
        "Practised ordering food until the fear disappeared.",
        "Learned numbers first because everything else depends on them.",
        "Wrote a page a day and the handwriting improved before the prose.",
        "Commas decided the meaning and I lost an argument about one.",
        "Swapped a phrasebook for a conversation partner. Different tool.",
        "Learned ten words a week and stopped reviewing them properly.",
        "The accent took a year and nobody mentioned it until then.",
    ],
    "books": [
        "Read one book slowly for a month instead of five quickly.",
        "The neighbourhood library has a room I did not know about.",
        "Started a genre I usually skip and finished three in a week.",
        "Read two novels in a week and stopped reviewing any of them.",
        "A reading group turned into an argument about the last chapter.",
        "Borrowed instead of bought and finished more books.",
        "Re-read a favourite and it was worse than I remembered.",
        "Left the phone in another room and read for two hours.",
        "The audiobook version was better than the print one.",
        "Kept a shelf of unfinished books as a reminder, not a shame.",
        "Read the short stories first and understood the collection.",
        "Followed one recommendation and it changed my year.",
        "Read about a city I visited and recognised the streets.",
        "The library card expired and renewing it took four minutes.",
        "Read a biography and skipped the parts I did not need.",
        "Finished a series and felt genuinely empty for a day.",
        "Annotated heavily and would not lend the book to anyone.",
        "Read the same passage three times until it made sense.",
    ],
    "study": [
        "Set a 25-minute timer and finished more than in whole afternoons.",
        "Wrote the notes by hand and remembered more than typing them.",
        "Studied with someone else and stayed honest about the schedule.",
        "Made one page of summary instead of twenty and used it.",
        "Took the exam twice and the second sitting was calmer.",
        "Explained it to a teenager and found the gap myself.",
        "Spaced the revision out and stopped panicking in the last week.",
        "Changed subjects and the last hour became the best hour.",
        "Practised past papers under timing and stopped running out of time.",
        "Kept a mistake log and stopped losing marks the same way.",
        "Studied in a library because the flat was too comfortable.",
        "Taught a class and learned the material better than the students.",
        "Read the question twice and answered a different question once.",
        "Took a week off between terms and came back faster.",
        "Wrote the essay plan before writing and saved three hours.",
        "Reviewed the same chapter daily until it stuck.",
        "Studied aloud and heard exactly where I was wrong.",
        "Made flashcards for the hard part instead of the easy part.",
    ],
    "science": [
        "Observed the same bird table for a month and the visit pattern changed.",
        "Logged the local weather daily and the microclimate became obvious.",
        "Ran a small experiment at home and the result held.",
        "Read a paper and understood it on the third attempt.",
        "Studied sleep and slept worse while doing it.",
        "Measured the same thing twice and got different numbers. Noted it.",
        "The cognition lecture explained why I forget names.",
        "Counted garden visitors by hour and found the quiet window.",
        "Wrote the method down properly and the result repeated.",
        "Tested a hypothesis and was wrong in an interesting way.",
        "Kept a field notebook for a year and it became a habit.",
        "Compared two sites and the difference was mostly exposure.",
        "Learned that sample size matters more than precision.",
        "Recorded temperatures at three heights and stopped guessing.",
        "Observed a full moon cycle and started noticing it everywhere.",
        "Asked a question daily for a month and had answers by week four.",
        "Ran a blind test and my own bias showed immediately.",
        "Wrote up a small study and enjoyed the writing more than the doing.",
    ],
    "photography": [
        "Shot the same street for a year and it changed completely.",
        "Loaded expired film and hoped. The grain was worth it.",
        "Asked permission before photographing a stranger. It mattered.",
        "Used a long lens and the city got smaller and tighter.",
        "Printed at home and the contrast finally looked right.",
        "Walked with no camera and came home with a plan for one.",
        "The light was twenty minutes good and I was there.",
        "Developed in the darkroom and smelled it for a week.",
        "Bought a cheap tripod and every shot got sharper.",
        "Stopped chasing gear and started chasing light.",
        "Shot portraits on a rainy day and the mood did the work.",
        "Edited one photo an evening and improved faster than expected.",
        "The wide shot needed a subject. It had none.",
        "Printed small and the detail surprised me.",
        "Photographed a market and learned to wait for the gap.",
        "Used the viewfinder instead of the screen and slowed down.",
        "Kept one roll per month and the archive became a habit.",
        "The best frame was the one I almost deleted.",
    ],
    "art": [
        "Painted the same rain for an hour and stopped fighting it.",
        "One sketch a day for a year and the hands improved.",
        "Worked wet-on-wet and lost control, then liked the result.",
        "Printed a lino block and the ink went on too thick.",
        "Sculpted a small figure and it kept its shape.",
        "Sketched strangers' backs on a train and nobody minded.",
        "Mixed colour from three tubes and stopped using the tenth.",
        "Left the painting alone for a week and saw the problem.",
        "Painted a kitchen wall and the room changed temperature.",
        "Used a cheap paper and learned restraint.",
        "Drawn from observation instead of memory and it was harder.",
        "The underpainting decided everything after it.",
        "Worked small to stop overworking it.",
        "Kept a bad sketch as a reminder that first attempts are drafts.",
        "Painted outdoors and the wind ruined two sessions.",
        "Layered glazes until the colour finally sat right.",
        "Signed a piece I did not like and stopped hiding it.",
        "Used a limited palette and made more choices with less.",
    ],
    "music": [
        "Practised piano at the same hour nightly and the fingers learned.",
        "Recorded the city at night and played it back at noon.",
        "Mixed a track badly for three hours and then heard it.",
        "Learned three chords and stopped feeling stuck.",
        "Choir on Wednesdays and the part finally clicked.",
        "Changed the microphone position and the take improved.",
        "Dug through crates for two hours and bought four records.",
        "Practised slowly and the tempo came by itself.",
        "The needle was worn and the whole collection sounded worse.",
        "Played for one person and it stopped being performance.",
        "Wrote eight bars and stopped there. It was enough.",
        "Learned the song properly instead of half of it.",
        "Tuned by ear and it took a year to stop guessing.",
        "The mix needed less, not more.",
        "Practised with a metronome and hated it, then needed it.",
        "Recorded a bad take and kept it as a baseline.",
        "Sang in a group and stopped worrying about the voice.",
        "Learned one piece a month and finished a year of music.",
    ],
    "games": [
        "Played a full board game night and the rules argument lasted an hour.",
        "Solved the cryptic and felt briefly clever.",
        "Learned an opening and lost the same way anyway.",
        "Speedcubed to two minutes and then stopped improving.",
        "Bought a retro console and argued about the hardware.",
        "Played locally on a couch and nobody looked at a screen.",
        "Kept score honestly and it changed the games.",
        "Taught a new player and understood the game better.",
        "The puzzle was hard because I read it wrong.",
        "Played a solo hunt with a map and a bus ticket.",
        "Lost the first three games and then understood the rules.",
        "Set a challenge and finished it in the third attempt.",
        "Played with strangers and it was better than expected.",
        "The strategy worked once and I stopped having ideas.",
        "Reviewed the losses instead of the wins and improved.",
        "Played a campaign through and mourned the ending.",
        "Made the table higher and the game slower and better.",
        "Learned one algorithm and the cube got faster.",
    ],
    "travel": [
        "Took the train instead of the flight and slept more.",
        "Packed one bag and stopped checking the hotel photos.",
        "Walked a city with no map and found the good part.",
        "Two nights, no flights, and it felt like a real trip.",
        "Sat in the window seat and watched the same town twice.",
        "Travelled alone for a week and learned to eat out early.",
        "Asked a local for a recommendation and it was better than the guide.",
        "Missed the connection and the detour became the memory.",
        "Learned the transport map and stopped paying for tickets twice.",
        "Went in the off season and had the whole place.",
        "Walked 20 kilometres in a city and learned its scale.",
        "Kept a notebook of places and read it before the next trip.",
        "The cheap getaway was cheap because nobody went there.",
        "Learned to pack light and stopped buying things at the end.",
        "Took the long bus ride and watched the country change.",
        "Wrote postcards instead of posting photos. Slower, better.",
        "Learned three phrases and used all of them.",
        "The trip was planned badly and it was the best one.",
    ],
    "finance": [
        "Made a spreadsheet for a year and stopped guessing at money.",
        "Bought used, fixed it, and sold it on for more than it cost.",
        "Tracked every purchase for a month and cancelled two subscriptions.",
        "Set aside a fixed amount monthly and stopped thinking about it.",
        "Read the contract twice and asked one question. Worth it.",
        "Paid off the small debt first and the motivation changed.",
        "Compared two insurers and saved money for the same cover.",
        "Kept an emergency fund and stopped borrowing at 3am.",
        "Budgeted plainly and stopped feeling judged by my own spreadsheet.",
        "Sold what I never used and bought nothing for a month.",
        "Learned the difference between a want and a plan.",
        "Changed the direct debit date and the month ended calmer.",
        "Checked the renewal price before agreeing to it.",
        "Saved for one thing and stopped saving for everything.",
        "Reviewed the yearly statement and found two errors.",
        "Set a rule: 48 hours before any non-essential purchase.",
        "Split the grocery list by price per portion and spent less.",
        "Asked for a raise with numbers instead of feelings.",
    ],
    "career": [
        "Asked for the contract in writing and stopped relying on memory.",
        "Charged properly and stopped apologising for the price.",
        "Set working hours and the evenings came back.",
        "Shipped a side project slowly and it finished anyway.",
        "Wrote the follow-up email the same day and it worked.",
        "Took the first job badly and learned what to ask next time.",
        "Negotiated the start date and arrived rested.",
        "Kept a record of work done and the review wrote itself.",
        "Turned down a project and the other work improved.",
        "Built a small portfolio and stopped explaining the skills.",
        "Learned to say 'I do not know' and lost no credibility.",
        "Changed teams and the same job felt different.",
        "Prepared for the interview and stopped improvising answers.",
        "Set a review date and stopped drifting between roles.",
        "Taught a workshop and learned the subject properly.",
        "Asked for feedback twice a year and improved steadily.",
        "Left a job early and it was the right decision.",
        "Wrote the process down and stopped being the only one who knew it.",
    ],
}

CLOSERS = [
    "Curious how other people handle this.",
    "Happy to hear if this worked for you.",
    "Would like advice from anyone who has tried it.",
    "Sharing in case it saves someone an evening.",
    "Tell me if I am doing this wrong.",
    "Taking suggestions before I make it worse.",
    "For anyone starting this week.",
    "Not sure yet, but it is working so far.",
]

QUESTION_STEMS = [
    "What is the one change that mattered most?",
    "Which part do people get wrong here?",
    "How do you keep this going past a month?",
    "What would you do differently first time?",
    "Is there a cheaper way to start?",
    "How do you measure whether it is working?",
]

# ------------------------------------------------------------------ shorts

# Short-form vertical content. Members author these; the viewer pages them two
# dozen at a time. Each entry is (text, palette index).
SHORTS = [
    ("One clamp. Three hands. Zero excuses.", 0),
    ("The router goes in the hall cupboard. That is the whole fix.", 1),
    ("Salt the pasta water. Then taste before you add more.", 2),
    ("Rest day is where the progress actually lands.", 3),
    ("Sharpen it. Everything after that gets easier.", 4),
    ("Turn off every notification except two. Try a week.", 5),
    ("Sand is 80 percent of the finish.", 6),
    ("Read the question twice. Answer a different question once.", 7),
    ("Mulch first. Weeds never start.", 8),
    ("Thin coats beat thick coats, every glaze.", 9),
    ("Walk the long way home. It costs 40 minutes.", 10),
    ("Measure once. Cut twice. Buy the right shoe.", 11),
    ("Use the open jar before you open a new one.", 12),
    ("Practise slowly and the tempo arrives on its own.", 13),
    ("Ask permission first. It changes the photo.", 14),
    ("One page a day. However bad it looks.", 15),
    ("Deep water less often beats shallow water daily.", 16),
    ("Change the grind. The whole cup improves.", 17),
    ("48 hours before any non-essential purchase.", 18),
    ("Stand up every hour. Your afternoon will thank you.", 19),
    ("Back it up now. Eleven minutes, once.", 20),
    ("Leave the phone in another room. Two hours, gone.", 21),
    ("Mend it visibly. The stitch is the story.", 22),
    ("Pack one bag and stop checking the hotel photos.", 23),
    ("Log every session. The pattern shows by week six.", 24),
    ("Say no to the third commitment. No reason needed.", 25),
]

# ----------------------------------------------------------------- seeding

# Seed members cannot sign in: the stored hash is deliberately unparseable so
# auth.verify_password() rejects every attempt without running PBKDF2.
_LOCKED = "!seed-member-no-login!"

SEED_SEED = 20261208
TARGET_POSTS = 1150
PALETTES = 26


def _rng():
    """A fresh deterministic RNG.

    Every seeding function draws from its own fresh RNG, so each pass over the
    database is repeatable and independent of call order or early returns.
    Rows key on deterministic ids or (content, user) pairs, so repeated passes
    INSERT OR IGNORE their way to a fixed point instead of drifting.
    """
    return random.Random(SEED_SEED)


def _member_id(i):
    return "vast-u-%03d" % i


def _community_id(i):
    return "vast-c-%03d" % i


def ensure_members(con):
    """Create the extra member profiles. Idempotent by deterministic id."""
    added = 0
    for i, (username, name, bio, interests, color) in enumerate(MEMBERS):
        uid = _member_id(i)
        if not con.execute("SELECT 1 FROM users WHERE id = ?", (uid,)).fetchone():
            con.execute(
                "INSERT INTO users (id, email, password_hash, created_at) "
                "VALUES (?,?,?,?)",
                (uid, username + "@sakinah.invalid", _LOCKED, db.ago(days=90)),
            )
            added += 1
        con.execute(
            "INSERT OR IGNORE INTO profiles (id, username, display_name, bio, "
            "interests, avatar_color, role, is_bot, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (uid, username, name, bio, db.jdump(interests), color,
             "member", 0, db.ago(days=90)),
        )
    con.commit()
    return added


def ensure_communities(con):
    """Create the community set. Idempotent by deterministic id."""
    added = 0
    for i, (name, icon, desc, topic) in enumerate(COMMUNITIES):
        cur = con.execute(
            "INSERT OR IGNORE INTO communities (id, name, icon, description, "
            "visibility, owner_id, created_at) VALUES (?,?,?,?,?,?,?)",
            (_community_id(i), name, icon, desc, "public", None,
             db.ago(days=70 - (i % 30))),
        )
        added += cur.rowcount
    con.commit()
    return added


def ensure_memberships(con):
    """Put every member in a few topic-matched communities.

    Picks are seeded per user, so a new signup cannot shift the choices for
    everyone else, and members who already belong to enough communities are
    left alone. This keeps restarts genuinely idempotent.
    """
    members = [r["id"] for r in con.execute(
        "SELECT id FROM profiles WHERE is_bot = 0 ORDER BY id")]
    by_topic = {}
    for i, (_name, _icon, _desc, topic) in enumerate(COMMUNITIES):
        by_topic.setdefault(topic, []).append(_community_id(i))
    topics = sorted(by_topic)
    counts = {r["user_id"]: r["n"] for r in con.execute(
        "SELECT user_id, COUNT(*) AS n FROM community_members "
        "GROUP BY user_id").fetchall()}
    added = 0
    for uid in members:
        if counts.get(uid, 0) >= 3:
            continue
        rng = random.Random("%d:%s" % (SEED_SEED, uid))
        for topic in rng.sample(topics, 3):
            cid = rng.choice(by_topic[topic])
            cur = con.execute(
                "INSERT OR IGNORE INTO community_members (community_id, user_id, "
                "created_at) VALUES (?,?,?)", (cid, uid, db.ago(days=40)),
            )
            added += cur.rowcount
    con.commit()
    return added


# Moderation copy, kept free of religious terminology: the principle stays,
# the vocabulary does not.
NOTE_HOLD = ("Held for review: the detector was not confident enough to act on "
             "its own. A person will look at it.")
NOTE_RESTRICT = ("Kept out of recommendation feeds. Still visible to the people "
                 "who follow it. You can appeal.")
NOTE_REMOVE = ("Removed: the harm signal was severe and repeated. You can "
               "appeal — a human decides.")

# Roughly 3% of the launch posts sit in a moderated state so the moderation
# queue, appeals, and the author-only notes have something real to show.
STATE_MIX = ["active"] * 97 + ["held", "restricted", "removed"]


def _post_variants(rng):
    """Every (observation, suffix) pair, deterministically shuffled."""
    combos = []
    for topic in sorted(TOPICS):
        for obs in TOPICS[topic]:
            for closer in CLOSERS:
                combos.append((topic, obs, closer))
            for stem in QUESTION_STEMS:
                combos.append((topic, obs, stem))
    rng.shuffle(combos)
    return combos


def ensure_posts(con, target=TARGET_POSTS):
    """Compose and insert the launch posts across every topic."""
    existing = con.execute("SELECT COUNT(*) AS n FROM posts").fetchone()["n"]
    if existing >= target:
        return 0
    members = [r["id"] for r in con.execute(
        "SELECT id FROM profiles ORDER BY id")]
    interests = {r["id"]: db.jlist(r["interests"]) for r in con.execute(
        "SELECT id, interests FROM profiles")}
    by_topic = {}
    for i, (_name, _icon, _desc, topic) in enumerate(COMMUNITIES):
        by_topic.setdefault(topic, []).append(_community_id(i))

    rng = _rng()
    added = 0
    for n, (topic, obs, suffix) in enumerate(_post_variants(rng)):
        if added >= target - existing:
            break
        text = obs + " " + suffix
        # Prefer an author whose interests overlap the topic, else anyone.
        matching = [m for m in members if topic in interests.get(m, [])]
        author = rng.choice(matching) if matching else rng.choice(members)
        cid = rng.choice(by_topic.get(topic, [None]))
        state = rng.choice(STATE_MIX)
        note = {"held": NOTE_HOLD, "restricted": NOTE_RESTRICT,
                "removed": NOTE_REMOVE}.get(state, "")
        audience = "public"
        if n % 23 == 0:
            audience = "connections"
        if n % 41 == 0:
            audience = "onlyme"
        pid = "vast-p-%04d" % n
        con.execute(
            "INSERT OR IGNORE INTO posts (id, author_id, type, text, audience, "
            "custom_to, recommend, community_id, moderation_state, "
            "moderation_note, ai_review, ai_models, ai_rationale, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, author, "post", text, audience, "[]",
             1 if state == "active" else 0, cid, state, note, "", "", "",
             db.ago(hours=6 + (n % 900), days=n // 60)),
        )
        added += 1
    con.commit()
    return added


def ensure_shorts(con):
    """Seed short-form content. Authorship is always a member, never a bot."""
    members = [r["id"] for r in con.execute(
        "SELECT id FROM profiles WHERE is_bot = 0 ORDER BY id")]
    if not members:
        return 0
    rng = _rng()
    added = 0
    for n, (text, palette) in enumerate(SHORTS):
        sid = "vast-s-%02d" % n
        cur = con.execute(
            "INSERT OR IGNORE INTO shorts (id, author_id, text, palette, "
            "audience, moderation_state, moderation_note, views, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (sid, rng.choice(members), text, palette % PALETTES, "public",
             "active", "", rng.randrange(40, 900), db.ago(days=n + 1)),
        )
        added += cur.rowcount
    con.commit()
    return added


def ensure_engagement(con):
    """Likes, comments, bookmarks, follows and connections across the seed."""
    # Scoped to the vast seed cohort only. Bot posts land in the posts table
    # after this runs, and real accounts can appear later; scoping the pools
    # to deterministic vast ids keeps the draw identical on every restart.
    members = [r["id"] for r in con.execute(
        "SELECT id FROM profiles WHERE id LIKE 'vast-u-%' ORDER BY id")]
    posts = [r["id"] for r in con.execute(
        "SELECT id FROM posts WHERE moderation_state = 'active' "
        "AND id LIKE 'vast-p-%' ORDER BY id")]
    if not members or not posts:
        return 0
    rng = _rng()
    added = 0
    for n in range(900):
        pid = rng.choice(posts)
        uid = rng.choice(members)
        cur = con.execute(
            "INSERT OR IGNORE INTO likes (post_id, user_id, created_at) "
            "VALUES (?,?,?)", (pid, uid, db.ago(days=rng.randrange(1, 40))),
        )
        added += cur.rowcount
    for n in range(320):
        pid = rng.choice(posts)
        uid = rng.choice(members)
        con.execute(
            "INSERT OR IGNORE INTO comments (id, post_id, author_id, text, "
            "parent_id, created_at) VALUES (?,?,?,?,?,?)",
            ("vast-cm-%04d" % n, pid, uid,
             rng.choice([
                 "This matches what I found, thanks for writing it up.",
                 "Tried it last week and it held up.",
                 "The second half is where it gets harder.",
                 "Worth the evening. Thanks for sharing.",
                 "I did the opposite and it worked for me.",
                 "Saving this for when I try it properly.",
             ]), None, db.ago(days=rng.randrange(1, 30))),
        )
    for n in range(160):
        cur = con.execute(
            "INSERT OR IGNORE INTO bookmarks (post_id, user_id, created_at) "
            "VALUES (?,?,?)",
            (rng.choice(posts), rng.choice(members), db.ago(days=rng.randrange(1, 30))),
        )
        added += cur.rowcount
    for n in range(240):
        cur = con.execute(
            "INSERT OR IGNORE INTO follows (follower_id, followee_id, created_at) "
            "VALUES (?,?,?)",
            (rng.choice(members), rng.choice(members), db.ago(days=rng.randrange(5, 60))),
        )
        added += cur.rowcount
    con.commit()
    return added


def seed_vast(con):
    """Run every vast-content backfill. Returns a short report."""
    report = {}
    report["members"] = ensure_members(con)
    report["communities"] = ensure_communities(con)
    report["memberships"] = ensure_memberships(con)
    report["posts"] = ensure_posts(con)
    report["shorts"] = ensure_shorts(con)
    report["engagement"] = ensure_engagement(con)
    return report