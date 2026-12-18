"""What a series can be made of: topics, art styles, caption styles, music moods, lengths.

Everything here is Mindalgi's own wording. No popularity numbers are shown or invented: a topic's description
says what it is, not how many views it "gets".
"""
from __future__ import annotations

# ---------------------------------------------------------------- topics
# key: (name, one-line description, guidance for Claude, suggested art style, suggested voice, suggested moods)
NICHES: dict[str, dict] = {
    "history_people": {
        "name": "History in 60 seconds", "icon": "landmark",
        "description": "The life of one remarkable person from history, told as a story.",
        "guidance": "One real historical figure per episode. Open on the most surprising moment of their life, then "
                    "tell the story in order. Only well-documented facts; say 'reportedly' for anything disputed.",
        "art": "oil_painting", "voice": "calm_narrator_m", "moods": ["epic", "wonder"]},
    "myths": {
        "name": "Myths & legends", "icon": "zap",
        "description": "Gods, heroes and monsters from world mythology: Greek, Norse, Egyptian and more.",
        "guidance": "One myth per episode, retold as a dramatic story with a clear hero, conflict and ending. Say "
                    "which culture it comes from. Vary the mythologies across episodes.",
        "art": "epic_myth", "voice": "mystery_m", "moods": ["epic", "mystery"]},
    "true_stories": {
        "name": "Unbelievable true stories", "icon": "book-open",
        "description": "Real events so strange they sound made up: survivals, coincidences, escapes.",
        "guidance": "One documented true event per episode. Hook with the strangest fact in the first sentence. "
                    "No speculation presented as fact; no graphic violence.",
        "art": "cinematic_real", "voice": "calm_narrator_f", "moods": ["mystery", "tense"]},
    "mysteries": {
        "name": "Unsolved mysteries", "icon": "search",
        "description": "Disappearances, strange signals and puzzles nobody has explained.",
        "guidance": "One mystery per episode. Present the known facts, then the main theories, clearly labelled as "
                    "theories. End with an open question for the comments. Avoid naming private individuals.",
        "art": "dark_comic", "voice": "mystery_f", "moods": ["mystery", "tense"]},
    "scary": {
        "name": "Spooky stories", "icon": "moon",
        "description": "Short original campfire-style horror stories with a twist.",
        "guidance": "An ORIGINAL short fictional horror story each episode (say it is a story). Build dread, end on "
                    "a twist. Unsettling, never gory; nothing about real victims.",
        "art": "dark_comic", "voice": "mystery_m", "moods": ["tense", "mystery"]},
    "stoic": {
        "name": "Stoic lessons", "icon": "brain",
        "description": "Ideas from Marcus Aurelius, Seneca and Epictetus applied to modern life.",
        "guidance": "One stoic idea per episode: the quote or principle (attribute it correctly), a short story that "
                    "shows it, and one practical way to use it today.",
        "art": "oil_painting", "voice": "calm_narrator_m", "moods": ["calm", "epic"]},
    "science": {
        "name": "Mind-bending science", "icon": "atom",
        "description": "Space, the body and the natural world, explained so they stick.",
        "guidance": "One surprising, well-established scientific fact per episode, explained with a vivid comparison. "
                    "Use round, correct numbers; no exaggeration.",
        "art": "dreamlike", "voice": "energetic_f", "moods": ["wonder", "bright"]},
    "events": {
        "name": "Moments that changed history", "icon": "scroll",
        "description": "Turning points from ancient times to today, told as they happened.",
        "guidance": "One historical event per episode, told minute by minute or day by day, with why it mattered. "
                    "Only well-documented facts.",
        "art": "ink_comic", "voice": "calm_narrator_m", "moods": ["epic", "tense"]},
    "morals": {
        "name": "Fables with a lesson", "icon": "heart",
        "description": "Short original fables and parables that end with a lesson worth sharing.",
        "guidance": "An ORIGINAL short fable or parable each episode (animals or simple characters), ending with "
                    "a one-line lesson. Warm, family-friendly.",
        "art": "storybook_anime", "voice": "calm_narrator_f", "moods": ["calm", "bright"]},
}

# ---------------------------------------------------------------- art styles
# prompt: appended to every scene's image prompt. local: palette name for the free placeholder renderer.
ART_STYLES: dict[str, dict] = {
    "epic_myth": {"name": "Epic myth", "prompt": "epic mythological fantasy painting, dramatic storm lighting, marble "
                  "and bronze, heroic scale, rich detail", "local": "epic"},
    "bold_cartoon": {"name": "Bold cartoon", "prompt": "bold modern cartoon illustration, thick clean outlines, flat "
                     "vivid colours, expressive characters", "local": "playful"},
    "oil_painting": {"name": "Oil painting", "prompt": "classical oil painting, visible brush strokes, warm "
                     "chiaroscuro lighting, museum quality portrait composition", "local": "warm"},
    "dark_comic": {"name": "Dark comic", "prompt": "eerie graphic-novel illustration, heavy ink shadows, muted "
                   "greens and browns, unsettling atmosphere", "local": "dark"},
    "dark_fantasy": {"name": "Dark fantasy", "prompt": "dark fantasy concept art, moody fog, lantern light, deep "
                     "blues and teals, cinematic depth", "local": "fantasy"},
    "cinematic_real": {"name": "Cinematic real", "prompt": "photorealistic cinematic still, natural golden light, "
                       "shallow depth of field, 35mm film look", "local": "cinematic"},
    "dreamlike": {"name": "Dreamlike", "prompt": "luminous dreamlike digital painting, glowing light rays, surreal "
                  "scale, soft saturated colours", "local": "wonder"},
    "ink_comic": {"name": "Ink comic", "prompt": "vintage comic book panel, bold ink lines, halftone shading, "
                  "limited palette", "local": "retro"},
    "storybook_anime": {"name": "Storybook anime", "prompt": "hand-painted storybook anime background art, soft "
                        "watercolour textures, gentle natural light, whimsical detail", "local": "soft"},
}

# ---------------------------------------------------------------- caption styles (rendered by services/render.py)
CAPTION_STYLES: dict[str, dict] = {
    "bold_outline": {"name": "Bold outline", "font": "Arial Black", "size": 78, "upper": True, "words": 3,
                     "outline": 7, "shadow": 2, "colour": "&H00FFFFFF", "highlight": "colour", "accent": "&H0000E5FF"},
    "red_pop": {"name": "Red pop", "font": "Impact", "size": 90, "upper": True, "words": 2,
                "outline": 6, "shadow": 2, "colour": "&H00FFFFFF", "highlight": "colour", "accent": "&H003030FF"},
    "clean": {"name": "Clean", "font": "Bahnschrift", "size": 70, "upper": False, "words": 4,
              "outline": 3, "shadow": 3, "colour": "&H00FFFFFF", "highlight": "none", "accent": "&H00FFFFFF"},
    "karaoke": {"name": "Karaoke", "font": "Arial Black", "size": 76, "upper": True, "words": 3,
                "outline": 5, "shadow": 1, "colour": "&H00B4B4B4", "highlight": "box", "accent": "&H00FF5C7C"},
    "headline": {"name": "Headline", "font": "Impact", "size": 104, "upper": True, "words": 1,
                 "outline": 6, "shadow": 3, "colour": "&H00FFFFFF", "highlight": "pop", "accent": "&H00FFFFFF"},
    "storyteller": {"name": "Storyteller", "font": "Georgia", "size": 72, "upper": False, "words": 4,
                    "outline": 3, "shadow": 2, "colour": "&H00E8F1F5", "highlight": "colour", "accent": "&H0047B5FF"},
    "retro_pixel": {"name": "Retro pixel", "font": "Consolas", "size": 74, "upper": True, "words": 3,
                    "outline": 5, "shadow": 0, "colour": "&H00FFFFFF", "highlight": "colour", "accent": "&H00C6E000"},
    "soft": {"name": "Soft", "font": "Segoe UI Semibold", "size": 72, "upper": False, "words": 3,
             "outline": 0, "shadow": 4, "colour": "&H00FFFFFF", "highlight": "colour", "accent": "&H00FFD08A"},
}

# ---------------------------------------------------------------- music moods (generated by providers/audio_synth)
MUSIC_MOODS: dict[str, str] = {
    "epic": "Epic: slow, wide and heroic",
    "mystery": "Mystery: low and curious",
    "tense": "Tense: a slow-building pulse",
    "dark": "Dark: deep, eerie drones",
    "wonder": "Wonder: warm and spacious",
    "calm": "Calm: soft and reflective",
    "bright": "Bright: light and hopeful",
}

LENGTHS = {"short": {"label": "30-40 seconds", "seconds": 35}, "long": {"label": "60-70 seconds", "seconds": 65}}
RENDER_LEAD_H = 6  # start each episode this long before its post time, so there is time to review


def public() -> dict:
    """The catalogue as the wizard shows it (no prompts or internals)."""
    from ...providers.voice import VOICE_STYLES

    return {
        "niches": [{"key": k, "name": v["name"], "description": v["description"], "icon": v["icon"],
                    "suggest": {"art": v["art"], "voice": v["voice"], "moods": v["moods"]}} for k, v in NICHES.items()],
        "art_styles": [{"key": k, "name": v["name"]} for k, v in ART_STYLES.items()],
        "caption_styles": [{"key": k, "name": v["name"], "font": v["font"], "upper": v["upper"],
                            "highlight": v["highlight"]} for k, v in CAPTION_STYLES.items()],
        "voices": [{"key": k, "name": v[0], "gender": v[4]} for k, v in VOICE_STYLES.items()],
        "music_moods": [{"key": k, "name": v.split(":")[0], "description": v.split(": ", 1)[1]}
                        for k, v in MUSIC_MOODS.items()],
        "lengths": [{"key": k, "label": v["label"]} for k, v in LENGTHS.items()],
        "render_lead_hours": RENDER_LEAD_H,
    }
