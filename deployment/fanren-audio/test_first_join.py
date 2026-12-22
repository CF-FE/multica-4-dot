"""Temporary local fixtures only. Real quota, source mapping, review protocol and PCM joins."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID
import first_join as j
import first_quota as q
from first_episode import canonical, digest
from role_source import source_slot


def uid(n):
    return str(UUID(int=n))


class JoinTests(TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.turn="019"
        self.row=dict(spoken_text="甲。乙。",speaker="甲")
        self.parent=source_slot(self.turn,self.row,0,4)
        self.slots=[source_slot(self.turn,self.row,a,a+2) for a in (0,2)]
        self.plan={"version":"fixture"}
        self.parts=parts={}
        self.profile=dict(freeze_sha256="c"*64,segments=dict(parts=parts))
        self.spec=dict(issue_id=uid(3),reviewer=uid(4),lead=uid(5),writer=uid(6),selected={},decisions={})
        self.children={}
        self.notes={}
        self.runs=[]
        self.pcm=[b"aa"*5,b"bb"*9]
        for i,s in enumerate(self.slots):
            key=s["id"]
            parts[key]=dict(parent=self.parent,slot=s,sibling=self.slots[1-i],projection="a"*64,
                            units=1,plan_sha256=digest(canonical(self.plan)),byte_range=[6*i,6*i+6])
            b=dict(workspace_id=uid(1),project_id=uid(2),issue_id=uid(3),registration_id=uid(10+i),
                   grant_id=uid(15),episode="09-01",freeze_sha256="c"*64,slot_id=key,units=1,
                   text_sha256=s["sha256"],segment=parts[key])
            q.reserve(self.folder,b,q.PRODUCE,180,q.LIMITS)
            wav=self.folder/(key+".wav")
            wav.write_bytes(j._render(self.pcm[i],b""))
            self.spec["selected"][key]=0
            prior=dict(status="complete",slot_id=key,registration_id=b["registration_id"],
                       generation_plan=self.plan,run_id=uid(20+i),wav_path=str(wav),
                       terminal_sha256="e"*64,wav_sha256=digest(wav.read_bytes()),disposition="review_candidate",
                       job=dict(actual_exit_code=0,own_job_active_processes_after=0))
            self.children[key]=SimpleNamespace(spec=self.spec,profile=self.profile,folder=self.folder,
                root=self.folder,slot=key,scope=dict(rows={self.turn:self.row}),retry=0,binding=b,
                read=self.read,output=self.folder,ensure_ready=Mock(),observed=Mock(return_value=prior),
                recording_action=q.PRODUCE)
            notes=self.spec["decisions"][key]={"0":{}}
            for n,(kind,decision,author) in enumerate((("review","pass",4),("adoption","adopt",5))):
                ref=30+2*i+n
                notes["0"][kind]=uid(ref)
                body=dict(issue=uid(3),decision=decision,slot=key,registration=b["registration_id"],
                          wav=prior["wav_sha256"],terminal=prior["terminal_sha256"])
                self.notes[uid(ref)]=dict(id=uid(ref),issue_id=uid(3),author_type="agent",author_id=uid(author),
                     revision=1,source_task_id=uid(100+ref),created_at="2026-01-01T00:00:01Z",
                     content="/note\n\nFIRST-TAKE/1 "+canonical(body).decode())
                self.runs.append(dict(id=uid(100+ref),agent_id=uid(author),status="completed",issue_id=uid(3),
                     started_at="2026-01-01T00:00:00Z",completed_at="2026-01-01T00:00:03Z"))
        self.card=dict(assignee_type="agent",assignee_id=uid(6),status="in_progress",blocked_count=0)
        self.enterContext(patch.object(j.fc,"installed",return_value=self.spec))
        self.enterContext(patch.object(j.fc,"EpisodeCast",side_effect=lambda issue,k,n,*args:self.children[k]))
        self.enterContext(patch.object(j.first_division,"ISSUE",uid(3)))
        self.enterContext(patch.object(j.first_division,"RULE",dict(parent=self.parent["id"],turn=self.turn,cuts=[0,2,4],sha256=self.parent["sha256"])))
        self.second=self.children[self.slots[1]["id"]]
        self.second.live=Mock()
        self.second.claim=self.folder
        self.attempt=self.folder/"attempt.json"
        self.attempt.write_bytes(canonical(dict(ticket=dict(run_id=uid(21),window_id=uid(51),
                            dispatch_id=uid(52),registration_id=uid(11)))))
        self.window=self.enterContext(patch.object(j,"_window",return_value=dict(slot_id=self.slots[1]["id"],registration_id=uid(11))))
        self.enterContext(patch.object(j.fc,"current_project",return_value=self.card))
        self.enterContext(patch.object(j.fc,"attest"))
        self.enterContext(patch.object(j,"_actor"))

    def read(self,*cmd):
        return self.runs if cmd[1]=="runs" else list(self.notes.values())

    def join(self):
        return j.join(uid(3),self.parent["id"],uid(21),uid(51),uid(52),"0",uid(32),uid(33))

    def test_reversed_selection_is_rendered_in_original_order_once(self):
        self.spec["selected"]=dict(reversed(list(self.spec["selected"].items())))
        r=self.join()
        self.assertEqual((r["join_frame"],r["frames"],r["added_frames"]),(5,14,0))
        self.assertEqual(r["status"],"review_candidate")
        wav=self.folder/"joined-v1/P019/parent.wav"
        self.assertEqual(j._pcm(wav,r["wav"]),b"".join(self.pcm))
        stamp=wav.stat().st_mtime_ns
        self.assertEqual(self.join(),r)
        self.assertEqual(wav.stat().st_mtime_ns,stamp)
        wav.write_bytes(b"conflict")
        with self.assertRaises(ValueError):
            self.join()
        self.assertEqual(wav.read_bytes(),b"conflict")

    def test_partial_receipt_is_never_repaired(self):
        target=self.folder/"joined-v1/P019"
        target.mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.join()
        self.assertEqual(list(target.iterdir()),[])

    def test_missing_or_unverified_child(self):
        key=self.slots[1]["id"]
        child=self.children[key]
        for source,changes in ((self.window.return_value,dict(registration_id=uid(81))), (self.parts[key],dict(byte_range=[5,12])),
                               (self.parts[key],dict(projection="b"*64)),(self.notes[uid(32)],dict(revision=2)),
                               (self.notes[uid(33)],dict(author_id=uid(4))), (self.runs[-1],dict(status="running")),
                               (child.observed.return_value,dict(status="failed")),
                               (child.observed.return_value,dict(generation_plan={})),
                               (child.binding,dict(registration_id=uid(89)))):
            with patch.dict(source,changes),self.assertRaises(ValueError):
                self.join()
        Path(child.observed.return_value["wav_path"]).write_bytes(j._render(b"cc",b""))
        with self.assertRaises(ValueError):
            self.join()
        self.assertFalse((self.folder/"joined-v1").exists())

    def test_wrong_rate(self):
        wav=self.folder/"rate.wav"
        raw=bytearray(j._render(b"cc",b""))
        raw[24:28]=(16000).to_bytes(4,"little")
        wav.write_bytes(raw)
        with self.assertRaises(ValueError):
            j._pcm(wav,digest(raw))

    def test_window_before_read_and_again_before_save(self):
        self.window.side_effect=ValueError("closed")
        with self.assertRaisesRegex(ValueError,"closed"):
            self.join()
        self.second.observed.assert_not_called()
        self.window.side_effect=None
        self.second.live.side_effect=ValueError("expired")
        with self.assertRaisesRegex(ValueError,"expired"):
            self.join()
        self.assertFalse((self.folder/"joined-v1").exists())

    def test_late_review_uses_exact_observed_original(self):
        right=self.slots[1]["id"]
        del self.spec["selected"][right], self.spec["decisions"][right]
        with patch.dict(self.notes[uid(33)],content="wrong"),self.assertRaises(ValueError):
            self.join()
        self.assertEqual(self.join()["children"][1]["adoption"],uid(33))

    def test_replacement_window_rejected_before_output_read(self):
        self.attempt.write_bytes(canonical(dict(ticket=dict(run_id=uid(21),window_id=uid(91),
                                   dispatch_id=uid(52),registration_id=uid(11)))))
        with self.assertRaisesRegex(ValueError,"original second"):
            self.join()
        self.second.observed.assert_not_called()

    def test_history_reads_only_existing_receipt_and_file_size(self):
        self.spec.update(issue_number=123,episode="09-01",directory="clou123-0901",
                         segments=dict(projection="a"*64),freeze=dict(sha256="c"*64))
        root = self.folder/self.spec["directory"]
        root.mkdir()
        def history():
            return j.history(uid(3),self.parent["id"],uid(73))
        with patch.object(j.fc.role_cast,"ROOT",self.folder):
            self.assertEqual(history()["status"],"not_observed")
            self.assertFalse((root/"joined-v1").exists())
            r=self.join()
            (self.folder/"joined-v1").rename(root/"joined-v1")
            self.window.side_effect=ValueError("window returned")
            original=Path.read_bytes
            reads=[]
            def track(p):
                reads.append(p.name)
                return original(p)
            with patch.object(Path,"read_bytes",track):
                result=history()
            self.assertEqual(reads,["receipt.json"])
            self.assertEqual(result["reported_wav_sha256"],r["wav"])
            self.assertFalse(result["wav_verified"] or result["execution_permitted"])
            (root/"joined-v1/P019/parent.wav").write_bytes(b"short")
            with self.assertRaises(ValueError):
                history()

    def test_late_same_slot_requires_current_window_and_exact_lead_note(self):
        current=dict(run_id=uid(71),window_id=uid(72),dispatch_id=uid(73))
        original=dict(run_id=uid(21),window_id=uid(51),dispatch_id=uid(52))
        def late():
            return j.join(uid(3),self.parent["id"],uid(71),uid(72),uid(73),"0",uid(32),uid(33),uid(75))
        self.notes[uid(75)]=dict(self.notes[uid(33)],id=uid(75),content="ok")
        with self.assertRaises(ValueError):
            late()
        record=dict(issue=uid(3),purpose="join_only",slot=self.second.slot,registration=uid(11),
                    projection="a"*64,original=original,current=current,
                    decisions=dict(review=uid(32),adoption=uid(33)))
        self.notes[uid(75)]["content"]="/note\n\nFIRST-JOIN/1 "+canonical(record).decode()
        with patch.dict(self.notes[uid(75)],author_id=uid(4)),self.assertRaises(ValueError):
            late()
        with patch.dict(self.notes[uid(32)],revision=2),self.assertRaises(ValueError):
            late()
        self.window.side_effect=ValueError("no eligible window")
        with self.assertRaises(ValueError):
            late()
        self.window.side_effect=None
        r=late()
        self.assertEqual(r["children"][1]["run"],uid(21))
        self.assertEqual(r["join_run"],uid(71))

    def test_second_decisions_changed_during_live_are_rejected_without_audio_reread(self):
        for note in (uid(32),uid(33)):
            with self.subTest(note=note),patch.dict(self.notes[note]),patch.object(j,"_pcm",wraps=j._pcm) as pcm:
                self.second.live.side_effect=lambda:self.notes[note].update(revision=2)
                self.second.observed.reset_mock()
                with self.assertRaisesRegex(ValueError,"predecessor"):
                    self.join()
                self.assertEqual(pcm.call_count,2)
                self.second.observed.assert_called_once()
                self.assertFalse((self.folder/"joined-v1").exists())

    def test_unselected_take_reconciles_newer_debit_even_after_live(self):
        del self.spec["selected"][self.second.slot]
        later=dict(self.second.binding,registration_id=uid(97))
        self.second.live.side_effect=lambda:q.reserve(self.folder,later,q.REWORK,180,q.LIMITS)
        with self.assertRaisesRegex(ValueError,"reconcile"):
            self.join()
        self.second.observed.reset_mock()
        with self.assertRaisesRegex(ValueError,"reconcile"):
            self.join()
        self.second.observed.assert_not_called()
        self.assertFalse((self.folder/"joined-v1").exists())

    def test_managed_join_requires_service_history(self):
        from first_reconcile import FIRST_ISSUE
        item=next(iter(self.children.values()))
        item.spec["issue_id"]=item.binding["issue_id"]=FIRST_ISSUE
        item.spec["selected"].clear()
        def result(key):
            return dict(key=key,binding_sha256=digest(canonical(item.binding)),
                        pending=None,latest=True,debited=True)
        with patch("first_supervision.source") as service, patch.object(q,"confirm",side_effect=AssertionError):
            provider=service.return_value
            provider.ledger_history.side_effect=result
            j._confirm(item)
            for change in (dict(latest=False),dict(pending={}),dict(debited=False),
                           dict(key={}),dict(binding_sha256="0"*64)):
                provider.ledger_history.side_effect=lambda key:dict(result(key),**change)
                with self.assertRaises(ValueError):
                    j._confirm(item)
            service.side_effect=ValueError("no provider")
            with self.assertRaisesRegex(ValueError,"no provider"):
                j._confirm(item)
