from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest import TestCase

entry = runpy.run_path(str(Path(__file__).parent/"assembly/selected_episode.py"))


class SelectedEpisode(TestCase):
    def test_only_complete_pinned_selection_extends_native_cast(self):
        engine = SimpleNamespace(BASE_VOICES={"narrator":"A"})
        piece = dict(source_slot=dict(speaker="guest"),voice="B")
        full = dict(issue_id=entry["ISSUE"],pieces=[piece]*53,unresolved=[])
        use = entry["use_selection"]
        for bad in (dict(unresolved=["slot"]),dict(issue_id="other"),dict(pieces=[piece]*52)):
            with self.assertRaises(ValueError):
                use(engine,dict(full,**bad),entry["INDEX"])
        with self.assertRaises(ValueError):
            use(engine,full,"obsolete")
        use(engine,full,entry["INDEX"])
        self.assertEqual(engine.BASE_VOICES,{"narrator":"A","guest":"B"})
        full["pieces"][0]=dict(piece,voice="C")
        with self.assertRaises(ValueError):
            use(engine,full,entry["INDEX"])
