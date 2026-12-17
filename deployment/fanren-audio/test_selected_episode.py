"""Read-only historical path. No imports or execution of a production episode."""
import io
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from unittest import TestCase
import wave

entry = runpy.run_path(str(Path(__file__).parent/"assembly/assembly_history.py"))
digest = entry["digest"]


class SelectedEpisode(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        inputs = self.root/"inputs"
        inputs.mkdir()
        script = b"turn\tspeaker\tsource\tspoken_text\nP001\tguest\ttext\twav\n"
        (inputs/"11-07-v1.tsv").write_bytes(script)
        (inputs/"turns-v1.json").write_bytes(b"manifest")
        self.profile = dict(episode="11-07",version="v1",source_sha256=digest(script),freeze_sha256=digest(b"manifest"))
        stream = io.BytesIO()
        with wave.open(stream,"wb") as out:
            out.setparams((1,2,24000,0,"NONE",""))
            out.writeframes(b"\0\0"*8)
        raw = stream.getvalue()
        self.path = self.root/"selected.wav"
        self.path.write_bytes(raw)
        self.slot = dict(turn="001", id="T001_000_003", start=0,end=3,speaker="guest",sha256=digest(b"wav"))
        self.piece = dict(source_slot=self.slot,path=str(self.path),voice="A",sha256=digest(raw),
                          frames=8,sample_rate=24000,channels=1,bits=16,bytes=len(raw))
        self.index = dict(self.profile, text_version="v1", reading_list_sha256=digest(b"manifest"),
                          pieces=[self.piece],unresolved=[])

    def validate(self):
        return entry["validate_media"](self.root,self.profile,self.index)

    def test_no_legacy_import(self):
        self.assertEqual(self.validate(),"ready")
        self.index.update(pieces=[],unresolved=[dict(source_slot=self.slot["id"])])
        self.assertEqual(self.validate(),"held")
        self.index.update(unresolved=[])
        with self.assertRaises(ValueError):
            self.validate()

    def test_replaced_input_and_wav(self):
        self.slot["speaker"]="other"
        with self.assertRaises(ValueError):
            self.validate()
        self.slot["speaker"]="guest"
        self.path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.validate()

    def test_repair_requires_sealed_final(self):
        self.path = self.path.rename(self.root/"repaired.wav")
        self.piece.update(path=str(self.path),bytes=1000)
        with self.assertRaises(ValueError):
            self.validate()
        self.piece["adoption"] = dict(final=dict(sha256=self.piece["sha256"],frames=8))
        self.assertEqual(self.validate(),"ready")
        self.piece["adoption"]["final"]["frames"]=7
        with self.assertRaises(ValueError):
            self.validate()

    def test_no_changed_snapshot(self):
        with self.assertRaises(ValueError):
            entry["base122"](self.root,self.profile,lambda *a:b'{"pieces":[],"unresolved":[]}')
