"""A transcript asked with speaker labels on a ComfyUI that can't label speakers (pyannote not installed on Zoro) is made
again without them, rather than failing (jobs.NO_SPEAKERS)."""

import asyncio
from types import SimpleNamespace

from scene import jobs
from scene.providers import base as provider_base

GRAPH = {"1": {"class_type": "LoadAudio", "inputs": {"audio": "a.wav"}},
         "12": {"class_type": "SceneTranscribe", "inputs": {"diarize": True, "language": "auto"}}}


def test_speaker_labels_are_turned_off_in_the_graph():
    assert jobs.diarizes(GRAPH) and not jobs.diarizes(jobs.without_speakers(GRAPH))
    assert jobs.without_speakers(GRAPH)["12"]["inputs"] == {"diarize": False, "language": "auto"}
    assert GRAPH["12"]["inputs"]["diarize"] is True   # the graph given is left as it was
    assert jobs.NO_SPEAKERS.search("ComfyUI stopped at SceneTranscribe: No module named 'pyannote'")
    assert not jobs.NO_SPEAKERS.search("ComfyUI stopped at SceneTranscribe: CUDA out of memory")


def run(errors):
    tries = []

    async def once(job, live, wf, settings, clip=None, **kw):
        tries.append(kw["speakers_off"])
        if errors:
            raise errors.pop(0)
        return ("made", {})

    fake = SimpleNamespace(_provider_clip_once=once, notify=lambda user, **why: None)   # why: Task 47's reasons
    wf = {"profile": {"provider": {"comfy": True, "model": "audio/transcribe"}}}
    found = asyncio.run(jobs.JobManager._provider_clip(fake, {"id": "j1", "user_id": 1}, {}, wf, {}))
    return found, tries


def test_a_transcript_without_pyannote_is_made_again_without_speakers():
    found, tries = run([provider_base.ProviderError("ComfyUI stopped at SceneTranscribe: No module named 'pyannote'")])
    assert tries == [False, True] and found[1]["speakers_off"] == jobs.SPEAKERS_OFF


def test_another_failure_or_a_second_one_still_fails():
    for errors in ([provider_base.ProviderError("ComfyUI stopped at SceneTranscribe: CUDA out of memory")],
                   [provider_base.ProviderError("No module named 'pyannote'"), provider_base.ProviderError("No module named 'pyannote'")]):
        try:
            run(list(errors))
        except provider_base.ProviderError:
            continue
        raise AssertionError("it should have failed")


def test_a_transcripts_json_and_srt_are_its_files():
    """SceneTranscribe saves its files under "transcripts" (not "files"): both come back, as text."""
    from scene.providers import comfyui
    entry = {"prompt": [0, "p", {"12": {"_meta": {"title": "Transcribe"}}}],
             "outputs": {"12": {"transcripts": [{"filename": "t_00001.json", "subfolder": "scene_ai", "type": "output"},
                                                {"filename": "t_00001.srt", "subfolder": "scene_ai", "type": "output"}]}}}
    found = comfyui.outputs_of(entry, ["12"])
    assert [(f["name"], f["type"], f["subfolder"]) for f in found] == [("transcribe.json", "text", "scene_ai"),
                                                                     ("transcribe.srt", "text", "scene_ai")]
