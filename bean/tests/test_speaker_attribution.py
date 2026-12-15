import unittest
from types import SimpleNamespace
from bean.speaker_attribution import attribute, diarize_audio
from bean.runtime.inbox_handlers import make_handlers


class SpeakerAttributionTests(unittest.TestCase):
    def test_distinct_and_ambiguous(self):
        segments = [{"start": 0, "end": 2, "speaker": "a"},
                    {"start": 2, "end": 4, "speaker": "b"}]
        rows = [{"start": a, "end": b, "text": "same words"}
                for a, b in [(0, 1), (2, 3), (1, 3), (4, 5), (3, 5)]]
        result = attribute("recording", segments, rows, backend="fixture")
        self.assertEqual([x["speaker_id"] for x in result["transcript"]],
                         ["speaker_1", "speaker_2", None, None, None])
        self.assertFalse(result["identity_verified"])

    def test_overlap_gap_and_invalid(self):
        rows = [{"start": 0, "end": 3, "text": "test"}]
        for segments in [
            [{"start": 0, "end": 3, "speaker": "a"},
             {"start": 1, "end": 2, "speaker": "b"}],
            [{"start": 0, "end": 1, "speaker": "a"},
             {"start": 2, "end": 3, "speaker": "a"}],
        ]:
            self.assertIsNone(attribute("r", segments, rows, backend="fixture")
                              ["transcript"][0]["speaker_id"])
        with self.assertRaises(ValueError):
            attribute("r", [{"start": 0, "end": float("nan"), "speaker": "a"}],
                      [], backend="fixture")

    def test_injected_audio_backend(self):
        class FakeAnnotation:
            def itertracks(self, yield_label):
                yield SimpleNamespace(start=0, end=1), None, "label"
        calls = []
        def pipeline(audio):
            calls.append(audio)
            return FakeAnnotation()
        result = diarize_audio("fixture.wav", pipeline, recording_id="r",
                               transcript=[{"start": 0, "end": 1, "text": "hello"}],
                               backend="fixture")
        self.assertEqual(calls, ["fixture.wav"])
        self.assertEqual(result["transcript"][0]["speaker_id"], "speaker_1")

    def test_shared_runtime_handler(self):
        handler = make_handlers()["attribute_speakers"]
        msg = SimpleNamespace(args={"recording_id": "r", "segments": [],
                                    "transcript": [], "backend": "fixture"})
        self.assertEqual(handler(msg, "session")["schema"],
                         "bean.speaker_attribution.v1")
