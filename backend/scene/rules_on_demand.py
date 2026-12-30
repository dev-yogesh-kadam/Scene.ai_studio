"""Task 39C: rules that serve one kind of work, out of the fixed prompt, and back with the message when that work starts.

The user's safeguards (29 Dec 2026), each held here:
1. Tools never leave: only rule TEXT moved (out of agent.SYSTEM and the rules workspace.py added) or got shorter (five
   tool descriptions; their full text is the rule "tool-<name>", agent_tools.FULL_DESCRIPTIONS).
2. An index stays in the fixed prompt (SYSTEM's "Rules that come with the work": id, when, how to get it), and the
   agent can read any rule itself at any moment with read_skill (op: its id). A missed trigger is never a dead end.
3. Triggers are generous: on any doubt the rule is sent. Hindi in Latin letters and Hinglish count; so do motion, logo,
   animation and text-on-screen words, and any mention of a model or a prompt. A rule sent once in a conversation is
   sent again after every compaction (the thread keeps "rules_given").
4. The system prompt and the tool list never change within a conversation: the rules arrive as parts of the message
   ("rule:<id>"), which agent.follow_up sends once a session.

The texts are rules_texts.TEXTS (word for word as they were) and agent_tools.FULL_DESCRIPTIONS."""

import re

from . import agent_tools, rules_texts, skills

TITLES = {
    "motion-rules": "Words and shapes on screen, motion graphics and HyperFrames",
    "many-pictures": "One video from many pictures",
    "premiere": "A Premiere project or an editable timeline",
    "clean-voice": "Lip-sync over a voice track with music or noise under it",
    "hindi-speech": "Hindi, Hinglish and Marathi spoken in a video",
    "research": "Research on the web",
    "presets": "Presets",
    "tool-film": "The film tool's full rules",
    "tool-book_save": "The book_save tool's full rules",
    "tool-render_html": "The render_html tool's full rules",
    "tool-page_build": "The page_build tool's full rules",
    "tool-look": "The look tool's full rules",
}
IDS = tuple(TITLES)

MOTION_WORDS = re.compile(
    r"motion|animat|logo|title|intro|outro|kinetic|typograph|lower[- ]?third|caption|subtitle|text on|on[- ]screen|words? on|"
    r"lettering|font|hyper ?frames?|html|page|explainer|infographic|chart|teaser|promo|reel|sting|ident|brand|overlay|"
    r"credits|end card|slide|lyric|template|banner|poster|countdown|counter|transition|graphic", re.IGNORECASE)
HINDI_WORDS = re.compile(
    r"[ऀ-ॿ]|\b(hindi|hinglish|marathi|urdu|bhojpuri|desi|bollywood|"
    r"hai|hain|kya|kyu|kyun|nahi|nahin|nhi|mera|meri|mere|tera|teri|tum|tumhara|aap|aapka|hum|hamara|bhai|yaar|yar|"
    r"acha|accha|achha|chalo|chal|bas|abhi|kal|aaj|jaldi|bahut|bohot|thoda|sab|kuch|kaise|kaisa|kaha|kahan|wala|wali|"
    r"karo|karna|kar|ho|hoga|tha|thi|ji|beta|mummy|papa|dost|pyaar|pyar|dil|zindagi|shukriya|dhanyavad|namaste|"
    r"bolo|bol|suno|dekho|chai|ghar|paisa|rupaye|mumbai|pune|delhi|voice ?over|voiceover|dialogue|narrat|"
    r"ek|do|teen|banao|bana|banado|hoon|hun|aur|bhi|toh|to|mein|main|haan|han|theek|thik|bolegi|bolega|boli|bola|rahi|raha|"
    r"rahe|gaya|gayi|aaya|aayi|apna|apni|wahi|yahi|lekin|par|sirf|zyada|kam|naya|nayi|purana|khana|pani|baat|log|ladki|"
    r"ladka|aadmi|aurat|bachcha|gaana|gana|geet|kahani|desh|bharat|india|indian|tamil|telugu|kannada|bengali|gujarati|punjabi)\b",
    re.IGNORECASE)
MODEL_OR_PROMPT = re.compile(r"\bmodel|prompt|preset|style|look|cinematic|shot|video|picture|image|photo|still|"
                             r"render|generate|make|create|ad\b|film|scene|clip|poster|thumbnail", re.IGNORECASE)
RESEARCH_WORDS = re.compile(r"research|look up|search|find out|google|latest|news|today|current|trend|fact|source|"
                            r"reference|competitor|website|web|http|www\.|\.com|wiki|stat|data|price|market|brand|who is|"
                            r"what is|when (is|was)|where (is|was)|stud(y|ies)|analy[sz]|compar|review|company|product|site|"
                            r"page|link|ads?\b|campaign|dekh|pata karo|khojo|batao|kaun|kya hai", re.IGNORECASE)
PREMIERE_WORDS = re.compile(r"premiere|timeline|layer|xml|edl|fcp|final cut|davinci|resolve|after effects|\.prproj|"
                            r"editable|project file|export", re.IGNORECASE)
# "one video" alone is any video ("ek 8 second ka video"): it counts only beside the pictures it is made from
PICTURE_NOUNS = r"(pictures|photos|images|stills|pics|tasveer\w*|photo)"
PICTURES_WORDS = re.compile(r"(all|these|my|those|every|the|sab|saari|sare) (\w+ ){0,2}(pictures|photos|images|stills|shots|pics|"
                            r"product shots)|all of (them|these|those)|slide ?show|montage|collage|"
                            r"(one|single|ek) (\w+ ){0,3}video\b.{0,60}\b" + PICTURE_NOUNS + r"|" + PICTURE_NOUNS + r"\b.{0,60}\b(one|single|ek) (\w+ ){0,3}video|"
                            r"from (my|these|the|all) (\w+ )?(pictures|photos|images)|photos se|pictures se|images se", re.IGNORECASE)
LIPS_WORDS = re.compile(r"lip|talking|speak|says|voice|sing|song|dub|avatar|mouth|dialogue|narrat|interview", re.IGNORECASE)
FILM_WORDS = re.compile(r"trim|cut|split|join|merge|shorten|speed|slow|fast|reverse|crop|reframe|resize|loop|retime|"
                        r"frame|still|board|grid|beat|music|sound|audio|mute|volume|subtitle|caption|karaoke|shot|scene|"
                        r"detect|extend|edit|clip|video|film|multicam|camera|push|zoom|pan", re.IGNORECASE)
KEEP_WORDS = re.compile(r"keep|save|remember|neuralcore|character|cast|location|prop|outfit|voice|style|sheet|"
                        r"reference|asset|book|library|same (person|face|look)", re.IGNORECASE)


def text(rule_id):
    """A rule's whole text, or None for an unknown id."""
    if rule_id in rules_texts.TEXTS:
        return rules_texts.TEXTS[rule_id]
    if rule_id.startswith("tool-") and rule_id[5:] in agent_tools.FULL_DESCRIPTIONS:
        return agent_tools.FULL_DESCRIPTIONS[rule_id[5:]]
    return None


def part(rule_id):
    """A rule as a part of the message: ("rule:<id>", its words)."""
    return ("rule:" + rule_id, "Rule: {} ({}). It applies to the work in this conversation; follow it as part of your "
                               "instructions:\n{}".format(rule_id, TITLES.get(rule_id, rule_id), text(rule_id)))


def triggered(instruction, earlier=(), selection=(), offers=(), picked=(), motion_work=False, web=False, motion_project=False,
              book=(), direction=""):
    """The rules this message's work may need: generous, on any doubt the rule is sent. `earlier`: the user's turns before
    it (their words count too); `selection`: what is attached ({"kind"}); `offers`: "Workflows" as offered; `picked`:
    the skills in use; `book`: NeuralCore's entries; `direction`: the conversation's notes."""
    attached = " ".join("{} {} {} {}".format(s.get("name") or "", s.get("prompt") or "", s.get("shows") or "", s.get("begins") or "")
                        for s in selection or () if isinstance(s, dict))
    kept = " ".join("{} {} {}".format(e.get("name") or "", e.get("shows") or "", e.get("use") or "")
                    for e in book or () if isinstance(e, dict))
    words = " ".join([str(instruction or ""), *[str(t or "") for t in earlier], str(direction or ""), attached])
    small = skills.small_talk(instruction) and not earlier
    picked_ids = {skills.canonical(s.get("id")) for s in picked or ()}
    images = [s for s in selection or () if s.get("kind") == "image"]
    videos = [s for s in selection or () if s.get("kind") == "video"]
    found = set()
    motion = motion_work or motion_project or bool(MOTION_WORDS.search(words)) \
        or bool(picked_ids & {"motion-graphics", "html-scenes", "hyperframes", "ad-film", "reel", "captions", "plain-cards"})
    if motion:
        found |= {"motion-rules", "tool-render_html", "tool-page_build"}
    if HINDI_WORDS.search(words) or HINDI_WORDS.search(kept) \
            or picked_ids & {"indian-languages", "narrative", "story-to-screen", "ad-film", "reel", "sound-voice", "captions"}:
        found.add("hindi-speech")
    if not small and (MODEL_OR_PROMPT.search(words) or picked or selection or offers and not small):
        found.add("presets")
    # research: whenever the web can be read (web_fetch is the studio's own tool) and the message is more than small
    # talk; small talk too when it names research words. Generous: a brand, a product, "study", "compare", Hinglish
    # "dekho unke ads" all count, and a miss is caught by web_fetch itself (research_net)
    if web and (not small or RESEARCH_WORDS.search(words)):
        found.add("research")
    if PREMIERE_WORDS.search(words):
        found.add("premiere")
    book_images = sum(1 for e in book or () if isinstance(e, dict) and e.get("kind") == "image")
    if len(images) >= 2 or PICTURES_WORDS.search(words) or (book_images >= 2 and re.search(r"video|film|reel|clip", words, re.I)):
        found.add("many-pictures")
    lips_offered = any("clean_voice" in o for o in offers or () if isinstance(o, dict))
    if LIPS_WORDS.search(words) and (lips_offered or videos or "sound-voice" in picked_ids) or lips_offered and selection:
        found.add("clean-voice")
    if videos or FILM_WORDS.search(words) or picked:
        found.add("tool-film")
    if not small and (KEEP_WORDS.search(words) or selection or picked):
        found.add("tool-book_save")
    if not small and (selection or picked or re.search(r"look|see|check|review|what('?s| is) in|describe", words, re.IGNORECASE)):
        found.add("tool-look")
    return [r for r in IDS if r in found]


def first_after_39c(thread):
    """A conversation whose Claude session began before Task 39C (its thread has an id and no "rules_given"): its old
    system prompt held every rule, so the first message after gets them all once."""
    return bool(thread) and bool(thread.get("id")) and "rules_given" not in thread


def index_ids():
    """The ids SYSTEM's index names (a test keeps the two the same)."""
    return IDS
