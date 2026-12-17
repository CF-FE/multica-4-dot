from base64 import b64encode
from copy import deepcopy
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import wave
from zipfile import ZipFile

import win_assembly as win
from selection_plan import digest, encode, merge, parse, receipt, require, selected_audio, validate_wav, verify_repair


class AssemblyTest(TestCase):
    def setUp(self):
        self.key = "T013_000_039"
        self.index = {"issue_id":"i", "freeze_sha256":"f","pieces":[],
                      "unresolved":[{"source_slot":self.key}]}
        self.added = {self.key:dict(source_slot=dict(id=self.key,turn="013",start=0,end=39))}
        b = io.BytesIO()
        with wave.open(b, "wb") as f:
            f.setparams((1,2,24000,0,"NONE","not compressed"))
            f.writeframes(b"\x01\x02"*4800)
        self.wav = b.getvalue()
        self.slot = dict(slot=self.key,frames=4800,sha256=digest(self.wav),voice="Ryan/42",source_sha256="raw")
        self.scope = dict(issue_id="i",project_id="p",workspace_id="w",scope="internal_assembly_only",
                          selections={self.key:self.slot["sha256"]})
        self.config = dict(episodes={"i":dict(episode="11-07",version="v1",directory="ep",freeze_sha256="f")},
                           workspace_id="w",project_id="p",owner="lead")
        self.confirmation = "11111111-1111-4111-8111-111111111111"

    def test_older_audio_is_not_replaced_or_overlapped(self):
        new = merge(self.index,self.added)
        self.assertEqual(len(self.index["pieces"]),0)
        self.assertEqual(len(new["pieces"]),1)
        with self.assertRaises(ValueError):
            merge(new,self.added)
        with self.assertRaises(ValueError):
            merge(dict(self.index,pieces=[dict(source_slot=dict(id="T013_022_040",turn="013",
                                                               start=22,end=40))]), self.added)

    def test_two_receipt_schemas_and_foreign_card(self):
        for r in [dict(selection=self.scope,agent="lead",freeze="f",items=[self.slot],
                       formal_index="base",formal_count=0,signed_count=1),
                  dict(self.scope,owner_id="lead",episode="11-07 v1",receipts=[self.slot],
                       base_index_sha256="base",indexed=0,signed=1)]:
            r["confirmation"] = self.confirmation
            def verify(x):
                return receipt(self.config,"i",self.scope,x,self.confirmation)
            self.assertEqual(verify(r)[0],"base")
            with self.assertRaises(ValueError):
                verify(dict(r,confirmation="other"))
            with self.assertRaises(ValueError):
                verify(dict(r,agent="other",owner_id="other"))
            bad = deepcopy(r)
            bad.get("items",bad.get("receipts"))[0]["sha256"]="different"
            with self.assertRaises(ValueError):
                verify(bad)

    def test_corrupt_or_quarantined_record(self):
        validate_wav(self.wav,self.slot)
        with self.assertRaises(ValueError):
            validate_wav(self.wav[:-4],self.slot)
        with self.assertRaises(ValueError):
            parse(b'{"a":1,"a":2}')
        stream = io.BytesIO()
        with ZipFile(stream,"w") as z:
            z.writestr("manifest.json",encode(dict(scope="internal_listening_review_only",
                       items=[dict(slot=self.key,review_sha256=digest(self.wav),hold="bad",status="technical_hold")])))
            z.writestr("review/"+self.key+".wav",self.wav)
        with self.assertRaises(ValueError):
            selected_audio(stream.getvalue(),dict(self.scope,review_package_sha256=digest(stream.getvalue())))

    def test_separately_reviewed_copy_never_releases_the_source(self):
        stream = io.BytesIO()
        cut = dict(start=1200, end=1440, join_frame=1200)
        with ZipFile(stream, "w") as z:
            z.writestr("source/"+self.key+".wav", self.wav)
            z.writestr("cuts.json", encode(dict(source_sha256=digest(self.wav), cuts=[cut])))
        package = stream.getvalue()
        source = dict(wav_sha256=digest(self.wav), disposition="quality_hold",
                      integrity=dict(status="technical_hold", audio=dict(frames=4800)))
        candidate = b"\x01\x02" * 4560
        pin = dict(slot=self.key, source_sha256=digest(self.wav), review_sha256="reviewed",
                   package_sha256=digest(package), confirmation=self.confirmation, review=dict(id="audit"))
        proof = dict(repair_review=pin["review"], confirmation=self.confirmation,
                     choice=dict(selections={self.key:"reviewed"}))
        verify_repair(pin, proof, self.key, source, package, candidate)
        self.assertEqual(source["disposition"], "quality_hold")
        for change in (dict(repair_review=None), dict(confirmation="other"),
                       dict(choice=dict(selections={self.key:"other"}))):
            with self.assertRaises(ValueError):
                verify_repair(pin, dict(proof, **change), self.key, source, package, candidate)
        for wrong in (None, dict(pin, slot="other"), dict(pin, package_sha256="stale"),
                      dict(pin, source_sha256="other")):
            with self.assertRaises(ValueError):
                verify_repair(wrong, proof, self.key, source, package, candidate)
        with self.assertRaisesRegex(ValueError, "remaining samples"):
            verify_repair(pin, proof, self.key, source, package, candidate[:-1]+b"x")

    def test_atomic_publish_recovery_and_original_tamper(self):
        temp = self.enterContext(TemporaryDirectory())
        root = Path(temp).resolve()
        folder = root/"ep"
        folder.mkdir()
        proof = dict(choice=self.scope,owner_comment="receipt",confirmation=self.confirmation,issue_id="i",
                     owner_id="lead")
        self.scope["review_package_sha256"]=digest(b"archive")
        document = encode(dict(selection=self.scope,items=[self.slot],confirmation=self.confirmation,
                               formal_index=digest(encode(self.index)),agent="lead"))
        proof["receipt_sha256"]=digest(document)
        payload = dict(proof=proof,document=b64encode(document).decode(),package=b64encode(b"archive").decode())
        nonce="a"*64
        response=dict(nonce=nonce,proof_sha256=digest(encode(proof)),run_id=self.confirmation)

        def prepare(*args):
            stage=args[-1]
            (stage/"selected").mkdir()
            (stage/"selected"/(self.key+".wav")).write_bytes(self.wav)
            added=deepcopy(self.added)
            added[self.key].update(frames=4800,voice="Ryan",sha256=digest(self.wav),
                adoption=dict(owner_comment="receipt",source_sha256="raw",voice="Ryan/42"))
            return merge(self.index,added),added

        def readfile(path,checksum=None):
            raw=path.read_bytes()
            require(not checksum or digest(raw)==checksum,"tamper")
            return raw

        self.enterContext(patch.object(win,"ROOT",root))
        self.enterContext(patch.object(win,"read_base",return_value=self.index))
        self.enterContext(patch.object(win,"file",side_effect=readfile))
        self.enterContext(patch.object(win,"validate_media",return_value="held"))
        prep=self.enterContext(patch.object(win,"prepare",side_effect=prepare))
        self.enterContext(patch.dict("os.environ",SSH_CONNECTION="lab"))
        self.enterContext(patch.object(win.secrets,"token_hex",return_value=nonce))
        self.enterContext(patch("builtins.print"))
        from types import SimpleNamespace
        self.enterContext(patch.object(win,"HERE",root))
        (root/"dispatch.cer").write_bytes(b"fixture")
        from unittest.mock import Mock
        op = Mock(return_value="exec")
        loader = self.enterContext(patch.object(win.runpy,"run_path",return_value={"operation":op}))
        with patch.object(win,"read_line",side_effect=[payload,dict(response)]):
            with self.assertRaises(ValueError):
                win.process(self.config,"i","adopt-role")
        self.assertEqual(list(folder.iterdir()),[])
        response["dispatch_signature"]="A"*512
        with patch.object(win,"read_line",side_effect=[payload,dict(response,nonce="wrong")]):
            with self.assertRaises(ValueError):
                win.process(self.config,"i","adopt-role")
        with patch.object(win.subprocess,"run",return_value=SimpleNamespace(returncode=1,stdout=b"")):
            with patch.object(win,"read_line",side_effect=[payload,dict(response)]):
                with self.assertRaises(ValueError):
                    win.process(self.config,"i","adopt-role")
        self.assertEqual(list(folder.iterdir()),[])
        with patch.object(win.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout=b"verified")) as verify:
            with patch.object(win,"read_line",side_effect=[payload,dict(response)]):
                result=win.process(self.config,"i","adopt-role")
            self.assertEqual(verify.call_args.kwargs["timeout"],30)
            self.assertEqual(parse(verify.call_args.kwargs["input"])["message"],
                             b64encode(("guard.dispatch/v1\n"+nonce+"\n"+self.confirmation+"\nexec").encode()).decode())
        with patch.object(win,"read_line",side_effect=[payload]):
            duplicate=win.process(self.config,"i","adopt-role")
        self.assertEqual(result["index_sha256"],duplicate["index_sha256"])
        self.assertEqual(duplicate["status"],"already_applied")
        self.assertEqual(loader.call_args.args[0],str(root/"guard_writer.py"))
        action, subject, project = op.call_args.args
        self.assertEqual((action, project, subject["resource"]), ("sample.adopt", self.config["project_id"], "i"))
        self.assertEqual(prep.call_count,4)
        Path(result["path"]).write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            win.process(self.config,"i","assembly-check")


    def test_internal_selection_preserves_raw_quality_and_suppresses_duplicate_listening(self):
        from role_reader import selected_result
        original = dict(status="complete",job_id="action",request_sha256="request",run_id="run",
                        registration_id="reg",wav_sha256="raw",disposition="awaiting_listening",
                        integrity={"status":"awaiting_evidence"})
        piece = dict(api_action="action",request_sha256="request",run_id="run",sha256="edited",
                     path="selected.wav",frames=120,adoption=dict(registration_id="reg",
                     source_sha256="raw",scope="internal_assembly_only",owner_comment="signed",
                     confirmation="consent"))
        outcome=selected_result(piece,original)
        self.assertEqual(outcome["source_disposition"],"awaiting_listening")
        self.assertEqual(outcome["integrity"],original["integrity"])
        self.assertEqual(outcome["selection"]["sha256"],"edited")
        self.assertEqual(outcome["disposition"],"adopted_internal")
        for key in ("job_id","registration_id","wav_sha256","request_sha256","run_id"):
            with self.assertRaises(ValueError):
                selected_result(piece,{**original,key:"unrelated"})

    def test_reviewed_cut_attestation_is_bound_to_source_copy_and_package(self):
        buf=io.BytesIO()
        with ZipFile(buf,"w") as z:
            z.writestr("source/"+self.key+".wav",self.wav)
            z.writestr("cuts.json",encode(dict(source_sha256=digest(self.wav),
                cuts=[dict(start_frame=12,end_frame_exclusive=15,join_frame=12)])))
        package=buf.getvalue()
        facts=dict(result="verified_derivation",slot=self.key,review_sha256="candidate",
                   package_sha256=digest(package),source_sha256=digest(self.wav))
        source=dict(wav_sha256=digest(self.wav),disposition="quality_hold",
                    integrity=dict(status="technical_hold",audio=dict(frames=4800)))
        proof=dict(repair_review=dict(id="r",author_type="agent",author_id="reviewer"),
                   owner_id="owner",choice=dict(selections={self.key:"candidate"}),
                   confirmation=self.confirmation,derivation=facts)
        signature=dict(repair_review="r",confirmation=self.confirmation)
        def verify(data):
            verify_repair(None,data,self.key,source,package,b"\x01\x02"*4797,signature)
        verify(proof)
        for key in facts:
            with self.assertRaises(ValueError):
                verify(dict(proof,derivation={**facts,key:"other"}))
        for bad in (dict(id="other"),dict(author_id="owner"),dict(author_type="member")):
            with self.assertRaises(ValueError):
                verify(dict(proof,repair_review=dict(proof["repair_review"],**bad)))

    def test_sign_to_apply_with_two_lost_acks_then_reentry(self):
        import audio_cycle  # Configure the same shared import path as the installed entry.
        import role_adopt as adapter
        from types import SimpleNamespace
        from unittest.mock import Mock
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        (root/"production").mkdir()
        (root/"production/.lock").touch()
        (root/"production/active").write_text("release")
        (root/"audio-speed-bridge").mkdir()
        (root/"audio-speed-bridge/audio-speed-bridge.json").write_bytes(
            encode(dict(owner_id="lead",workspace_id="w",project_id="p")))
        draft=encode(dict(test=True))
        proof=dict(issue_id="i",handoff="parent",confirmation=self.confirmation,choice=self.scope,
                   owner_attachment=None,owner_comment=self.confirmation,receipt_sha256=digest(draft))
        saved=dict(proof,owner_attachment="file",owner_comment="receipt")
        calls=[]
        def post(command):
            self.assertIn("--idempotency-key",command)
            self.assertEqual(Path(command[command.index("--attachment")+1]).read_bytes(),draft)
            calls.append("signed")
            raise TimeoutError
        def send(bridge,issue,action,payload,recheck):
            if action=="adopt-role":
                self.assertEqual(recheck(),"run")
                calls.append("applied")
                raise TimeoutError
            return dict(status="already_applied" if "applied" in calls else "preview",issue_id="i",
                        receipt=payload["proof"]["owner_comment"],selections=self.scope["selections"],index_sha256="index")
        self.enterContext(patch.object(adapter,"checked_json",side_effect=post))
        self.enterContext(patch.object(adapter,"submit",side_effect=send))
        self.enterContext(patch.object(adapter,"Owner",return_value=Mock(run="run")))
        self.enterContext(patch.object(adapter,"scopes",return_value=self.config))
        self.enterContext(patch.object(adapter,"owner_evidence",side_effect=lambda *a:(saved if calls else proof,draft,b"pkg")))
        for _ in range(2):
            with patch("sys.stdin",SimpleNamespace(buffer=io.BytesIO(draft))),patch("sys.stdout",io.StringIO()) as out:
                adapter.main(root,root/"release","sign-role","i")
            self.assertEqual(parse(out.getvalue())["status"],"already_applied")
        self.assertEqual(calls,["signed","applied"])

    def test_mac_guard_rejects_before_nonce_reply(self):
        import audio_cycle
        import role_adopt as adapter
        from unittest.mock import MagicMock
        proof=dict(owner_comment="signed",receipt_sha256="r",choice=dict(selections=["a"]))
        challenge=dict(nonce="a"*64,proof_sha256=digest(encode(proof)))
        result=dict(issue_id="issue",status="applied",receipt="signed",selections=["a"],index_sha256="index")
        proc=MagicMock(returncode=0)
        proc.__enter__.return_value=proc
        proc.stdout.readline.return_value=encode(challenge)+b"\n"
        proc.communicate.return_value=(encode(result),None)
        gate=MagicMock(side_effect=PermissionError)
        self.enterContext(patch.object(adapter,"command",return_value=["fixture"]))
        self.enterContext(patch.object(adapter.select,"select",return_value=([True],[],[])))
        self.enterContext(patch.object(adapter.subprocess,"Popen",return_value=proc))
        loader = self.enterContext(patch.object(adapter.runpy,"run_path",return_value={"run_delegated":gate}))
        args=({}, "issue", "adopt-role", {"proof":proof}, lambda:"run")
        with self.assertRaises(PermissionError):
            adapter.submit(*args)
        proc.communicate.assert_not_called()
        gate.side_effect=lambda action,subject,nonce,effect: effect("signature","stale")
        with self.assertRaises(ValueError):
            adapter.submit(*args)
        proc.communicate.assert_not_called()
        gate.side_effect=lambda action,subject,nonce,effect: effect("signature","run")
        self.assertEqual(adapter.submit(*args),result)
        self.assertEqual(loader.call_args.args[0],str(Path.home()/".config/authorization-guard/guard_writer.py"))
        self.assertEqual(gate.call_args.args[0],"sample.adopt")
        self.assertEqual(gate.call_args.args[1]["operation_id"],"signed")
        proc.communicate.assert_called_once()
        self.assertEqual(parse(proc.communicate.call_args.args[0])["dispatch_signature"], "signature")

    def test_package_only_includes_common_writer_and_public_certificates(self):
        import role_package
        expected = {"guard_writer.py", "cert.pem", "endpoint.json", "dispatch.cer"}
        with TemporaryDirectory() as home, patch.object(Path, "home", return_value=Path(home)):
            root = Path(home)/".config/authorization-guard"
            root.mkdir(parents=True)
            for name in expected:
                (root/name).write_bytes(name.encode())
            files = role_package.sources()
            self.assertEqual(set(files) - set(role_package.FILES), expected)
