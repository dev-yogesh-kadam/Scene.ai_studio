"""Task 29 Fix 14: the skills' original titles again (their ids stay), a chat step that says which skill was picked and
why ("Script to Video · you picked it"), and a greeting that never starts a video skill."""

import pytest

from orgs_help import quick_id
from scene import internals, runs, skills
from test_agent_shots import hosted
from test_api import console, register

# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

ORIGINAL = {"story-to-screen": "Script to Video", "narrative": "Craft Script Writer", "look-book": "Craft Asset Designer",
            "shot-planner": "Craft Director", "blocking": "Craft Anchor", "still-grid": "Craft Continuity Board",
            "clip-relay": "Craft Continuity Chain", "callback-frames": "Craft Continuity Recall",
            # Task 37A: Studio's own files name the prompters "Craft Prompter · <model>", and Location Plates "Scene Craft"
            "seedance-2-shots": "Craft Prompter · Seedance 2.0", "seedance-2-5-shots": "Craft Prompter · Seedance 2.5 and 2.6",
            "wan-3-shots": "Craft Prompter · Wan 3", "minimax-h3-shots": "Craft Prompter · MiniMax H3",
            "copyright-guard": "Craft Copyright Guard", "location-plates": "Scene Craft"}
NEWER = {"story-to-screen": "Story to Screen", "narrative": "Narrative Draft", "look-book": "Look Book",
         "shot-planner": "Shot Planner", "blocking": "Blocking Frames", "still-grid": "Still Grid", "clip-relay": "Clip Relay",
         "callback-frames": "Callback Frames", "seedance-2-shots": "Seedance 2.0 Shot Writer",
         "seedance-2-5-shots": "Seedance 2.5 Shot Writer", "wan-3-shots": "Wan 3 Shot Writer",
         "minimax-h3-shots": "MiniMax H3 Shot Writer", "copyright-guard": "Copyright Guard", "location-plates": "Location Plates"}


def ready(client, monkeypatch, missing=()):
    async def check(*args, **kwargs):
        return {"ready": not missing, "missing": list(missing), "unsupported": [], "adaptation": "", "message": ""}
    monkeypatch.setattr(client.app.state.agent, "preflight", check)


def rows(plan):
    return [e["text"] for e in plan["activity"] if e.get("type") == "activity"]


def skill_rows(plan):
    return [t for t in rows(plan) if " · " in t or t == "No skill used"]


def test_the_fourteen_skills_have_their_original_titles_and_ids(client):
    found = {s["id"]: s for s in skills.load()}
    for sid, title in ORIGINAL.items():
        assert found[sid]["title"] == title, sid                       # the file keeps its id and its name
    other = {s["id"]: s["title"] for s in skills.load() if s["id"] not in ORIGINAL}
    assert other["ad-film"] == "Ad film" and "product-ad" not in other   # the others keep theirs (product-ad is ad-film now)
    register(client)
    listed = {s["id"]: s for s in client.get("/api/skills").json()["skills"] if not s["mine"]}
    for sid, title in ORIGINAL.items():
        if skills.hidden(found[sid]):   # Task 37A: a craft skill is not in a user's list at all
            assert sid not in listed, sid
            continue
        assert listed[sid]["title"] == title
        assert NEWER[sid] in listed[sid]["aka"], sid                  # the menu finds it by the newer title too
    assert "script-to-video" in listed["story-to-screen"]["aka"] and "shot-planner" not in listed
    consoled = {s["id"]: s["title"] for s in console(client).get("/api/admin/skills").json()["skills"]}
    assert all(consoled[sid] == title for sid, title in ORIGINAL.items())


def test_old_and_new_commands_find_the_skill_and_the_step_says_you_picked_it(client, monkeypatch):
    register(client)
    ready(client, monkeypatch)
    for command in ("/story-to-screen", "/script-to-video", "/craft-script-to-video"):
        hosted(monkeypatch, client, {"tool": "finish", "reply": "ok"})
        plan = client.post("/api/agent/plan", json={"instruction": command + " a girl and her dog"}).json()
        assert skill_rows(plan) == ["Script to Video · you picked it"], command
    for command, title in (("/shot-planner", "Craft Director"), ("/director", "Craft Director"), ("/craft-anchor", "Craft Anchor"),
                           ("/narrative", "Craft Script Writer")):
        hosted(monkeypatch, client, {"tool": "finish", "reply": "ok"})
        plan = client.post("/api/agent/plan", json={"instruction": command + " the kite festival"}).json()
        assert skill_rows(plan)[0] == title + " · you picked it", command
    # picked in the panel, not typed: picked too
    hosted(monkeypatch, client, {"tool": "finish", "reply": "ok"})
    plan = client.post("/api/agent/plan", json={"instruction": "the kite festival", "skills": ["look-book"]}).json()
    assert skill_rows(plan)[0] == "Craft Asset Designer · you picked it"


def test_the_step_says_why_studio_chose_it_or_carried_it_on_or_that_none_was_used(client, monkeypatch):
    register(client)
    ready(client, monkeypatch)
    hosted(monkeypatch, client, {"tool": "finish", "reply": "ok"})
    plan = client.post("/api/agent/plan", json={"instruction": "make a 30 second video from my script about a girl and her dog",
                                                "run": "s2v-1"}).json()
    assert skill_rows(plan) == ["Script to Video · chosen by Studio, the default for making a video"]
    assert not any(t.startswith(("No skill picked", "Read the skill “Script to Video”")) for t in rows(plan))
    hosted(monkeypatch, client, {"tool": "finish", "reply": "ok"})
    plan = client.post("/api/agent/plan", json={"instruction": "go", "run": "s2v-1"}).json()
    assert skill_rows(plan) == ["Script to Video · carried on from before in this conversation"]
    hosted(monkeypatch, client, {"tool": "finish", "reply": "Paris."})
    plan = client.post("/api/agent/plan", json={"instruction": "what is the capital of France?"}).json()
    assert skill_rows(plan) == ["No skill used"]


def test_a_run_saved_before_the_change_carries_on_with_its_skill_by_its_original_title(client, monkeypatch):
    register(client)
    ready(client, monkeypatch)
    runs.keep_skill(client.app.state.db, 1, "old-run", quick_id(client), "script-to-video")   # the id it kept before 22 Nov
    hosted(monkeypatch, client, {"tool": "finish", "reply": "ok"})
    plan = client.post("/api/agent/plan", json={"instruction": "go", "run": "old-run"}).json()
    assert skill_rows(plan) == ["Script to Video · carried on from before in this conversation"]


def test_a_skill_that_needs_more_says_so_in_one_short_step(client, monkeypatch):
    register(client)
    ready(client, monkeypatch, missing=["What you are starting from: a script, an idea or a sound, and how long the film is"])
    hosted(monkeypatch, client, {"tool": "finish", "reply": "ok"})
    plan = client.post("/api/agent/plan", json={"instruction": "/story-to-screen"}).json()
    assert "Script to Video needs more from you" in rows(plan)
    assert not any("What you are starting from" in t for t in rows(plan))   # the details are in the reply only
    assert "What you are starting from" in plan["reply"]


def test_another_persons_private_skill_stays_a_private_skill_in_the_step():
    said = "“Chai ad for Diwali” · you picked it"
    assert internals.clean(said, private={"Chai ad for Diwali"}) == "a private skill · you picked it"
    assert internals.clean(said) == said   # its owner reads its name


GREETINGS = ["hi", "Hi!", "hello", "hey there", "hii", "good morning", "thanks", "thank you!", "thanks a lot", "ok thanks",
             "what is this?", "who are you?", "how are you?", "namaste", "namaste ji", "shukriya", "dhanyavaad",
             "kya hai ye?", "ye kya hai", "kaise ho?", "hello bhai", "🙏",
             # the review of 27 December: Devanagari, a greeting with a question, more spellings, praise
             "नमस्ते", "धन्यवाद", "हाय", "ये क्या है?", "hi, how are you?", "hi, what is this?", "namaste, kaise ho",
             "hii how r u", "hey, what's up", "thnx", "hlo", "whats this", "kya hal hai bhai", "kya kar sakte ho",
             "what is scene ai", "hello scene.ai", "good job", "well done", "morning"]
REFUSALS = ["no", "no thanks", "nahi", "stop", "cancel", "wait", "नहीं"]   # never a yes to the message before
ANSWERS = ["yes, portrait", "go", "30 seconds", "haan, kar do", "ok go ahead", "portrait please", "make it 9:16", "ok go",
           "haan", "thanks, now do 9:16"]
VIDEO = "Please make a video about Diwali for our brand, with five shots of a family lighting diyas, and music."
MOTION = "Please make a logo reveal for our brand Chai Co, five seconds, with a whoosh"


def test_a_greeting_never_takes_over_the_message_before_and_a_short_answer_still_does():
    after_video = [{"instruction": VIDEO, "reply": "On it."}]
    after_motion = [{"instruction": MOTION, "reply": "On it."}]
    assert skills.wants_video(VIDEO) and skills.wants_motion(MOTION)
    for said in GREETINGS + REFUSALS:
        assert skills.small_talk(said), said
        assert not skills.wants_video(said, after_video), said
        assert not skills.wants_video(said), said
        assert not skills.wants_motion(said, after_motion), said
        assert not skills.wants_motion(said), said
        assert not skills.wants_directing(said, after_video), said
    for said in ANSWERS + ["hi, make a 30 s video"]:
        assert not skills.small_talk(said), said
        assert skills.wants_video(said, after_video), said
        assert skills.wants_motion(said, after_motion) or said == "hi, make a 30 s video", said
    for said in ANSWERS:
        assert not skills.wants_video(said), said                     # after no video request, no video skill
    # words that only look like small talk are the work: a refusal of one thing, a wait in the cut
    for said in ("no music please", "wait 5 seconds then cut", "stop at 20 seconds", "hi " * 9):
        assert not skills.small_talk(said), said


def test_a_greeting_with_a_script_or_a_sound_attached_still_gets_the_default():
    after_video = [{"instruction": VIDEO, "reply": "On it."}]
    for kind in ("audio", "text"):
        assert skills.wants_video("hi", after_video, [kind]) and skills.wants_video("thanks, here it is", after_video, [kind])
        assert not skills.wants_video("hi", [], [kind])               # with nothing asked before, still no video skill
    assert not skills.wants_video("hi", after_video, ["image"])        # a picture is not the material for the work


def test_hi_after_the_scene_directors_long_message_is_answered_without_a_video_skill(client, monkeypatch):
    register(client)
    ready(client, monkeypatch)
    hosted(monkeypatch, client, {"tool": "finish", "reply": "Hello! What would you like to make?"})
    plan = client.post("/api/agent/plan", json={"instruction": "hi", "history": [
        {"instruction": "Scene Director here. Module 2 is ready for the Diwali film. " + VIDEO, "reply": "On it."}]}).json()
    assert skill_rows(plan) == ["No skill used"] and plan["reply"].startswith("Hello")
