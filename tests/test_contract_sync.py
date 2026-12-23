"""No network, workspace credentials or real Docs writes."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts"), *sys.path]):
    import sync_contracts as sync


class Publication(unittest.TestCase):
    def setUp(self):
        self.output = self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.dict(sync.IDS))
        self.enterContext(patch.dict(sync.SOURCES))
        for path, uid in sync.IDS.items():
            if not uid:
                sync.IDS[path] = str(uuid4())
        self.sources = [
            sync.Source(Path("."), "multica-4-dot" if path.startswith("docs/v3/") else "fanren-work", path, "a" * 40)
            for path in sync.SOURCES
        ]
        self.folders = [self.row(sync.FOLDER, "fanren-work", parent_id=None)]
        for title, common, specific in sync.FOLDERS.values():
            self.folders.append(self.row(common, title, parent_id=None))
            self.folders.append(self.row(specific, title, parent_id=sync.FOLDER))
        self.docs = {}
        self.changes = []
        self.lost = False
        self.enterContext(patch.object(sync, "git", self.git))
        self.enterContext(patch.object(sync, "cli", self.cli))
        for src in self.sources:
            uid = sync.IDS[src.path]
            self.docs[uid] = self.row(uid, src.title, folder_id=src.folder, content=src.render("a" * 40))
        self.front = self.row(
            sync.HOME, sync.HOME_TITLE, folder_id=sync.FOLDER, content="保留原文\n\n" + sync.ANCHOR + "\n\n保留后文"
        )
        self.docs[sync.HOME] = self.front

    @staticmethod
    def row(uid, title, **values):
        return dict(id=uid, workspace_id=sync.WS, visibility="workspace", revision=1, title=title, **values)

    @staticmethod
    def git(repo, verb, *args):
        if verb == "log":
            return b"a" * 40
        if verb == "show":
            return "# 测试\n\nv1 · 定稿\n\n[条款](../guide.md#要点)".encode()
        if verb == "cat-file":
            return b"blob\n"
        if verb in ("merge-base", "rev-parse"):
            return b"same"
        raise AssertionError(verb)

    def cli(self, kind, verb, *args, body=None):
        if kind == "project":
            return self.row(sync.PROJECT, "fanren-work")
        self.assertEqual(kind, "doc")
        if verb == "list":
            self.assertEqual(args, ("--scope", "workspace"))
            return deepcopy(dict(docs=list(self.docs.values()), folders=self.folders))
        if verb == "create":
            uid = str(uuid4())
            page = self.row(uid, args[args.index("--title")+1], folder_id=args[args.index("--folder")+1], content=body)
            self.docs[uid] = page
            self.changes.append((verb, uid))
            if self.lost:
                raise subprocess.TimeoutExpired("doc", 1)
            return deepcopy(page)
        page = self.docs[args[0]]
        if verb == "get":
            return deepcopy(page)
        self.changes.append((verb, page["id"]))
        if verb == "edit":
            old = args[args.index("--old") + 1]
            new = args[args.index("--new") + 1]
            self.assertEqual(page["content"].count(old), 1)
            page["content"] = page["content"].replace(old, new)
            self.assertNotIn(old, page["content"])
        else:
            self.assertEqual(verb, "update")
            self.assertEqual(args[args.index("--base-revision") + 1], str(page["revision"]))
            page["content"] = body
        page["revision"] += 1
        if self.lost:
            raise subprocess.TimeoutExpired("doc", 1)

    def test_preview_apply_and_no_op(self):
        self.assertEqual(sync.sync(self.sources), 1)
        self.assertEqual(self.changes, [])
        self.assertEqual(sync.sync(self.sources, True), 1)
        self.assertEqual(sync.sync(self.sources, True), 0)
        self.assertEqual(self.changes, [("edit", sync.HOME)])
        self.assertTrue(self.front["content"].startswith("保留原文"))
        self.assertTrue(self.front["content"].endswith("保留后文"))
        for item in sync.IDS.values():
            self.assertEqual(self.front["content"].count("mention://doc/" + item), 1)

    def test_lost_reply_update_by_original_id_once(self):
        src = self.sources[0]
        uid = sync.IDS[src.path]
        self.docs[uid]["content"] = src.render("b" * 40)
        self.lost = True
        sync.sync(self.sources, True)
        self.assertIn("blob/" + "a" * 40 + "/docs/v3/guide.md#要点", self.docs[uid]["content"])
        self.assertEqual(self.changes, [("update", uid), ("edit", sync.HOME)])

    def test_stale_conflicting_or_missing_doc_stops_before_write(self):
        uid = sync.IDS[self.sources[-1].path]
        for change in (
            dict(content="独立编辑"),
            dict(folder_id=sync.COMMON),
            dict(visibility="private"),
            dict(title="已改名"),
        ):
            with patch.dict(self.docs[uid], change), self.assertRaises(ValueError):
                sync.sync(self.sources, True)
        del self.docs[uid]
        with self.assertRaises(ValueError):
            sync.sync(self.sources, True)
        self.assertEqual(self.changes, [])

    def test_ambiguous_or_moved_folders_stop(self):
        with patch.dict(self.folders[-1], parent_id=None), self.assertRaises(ValueError):
            sync.sync(self.sources, True)
        self.folders.append(self.folders[1].copy())
        with self.assertRaises(ValueError):
            sync.sync(self.sources, True)
        self.assertFalse(self.changes)

    def test_parallel_change_and_duplicate_name_stop(self):
        src = self.sources[1]
        prev = self.docs[sync.IDS[src.path]].copy()
        self.docs[prev["id"]]["revision"] += 1
        with self.assertRaises(ValueError):
            sync.publish(src, prev, "不得覆盖")
        self.docs["duplicate"] = dict(prev, id="duplicate")
        with self.assertRaises(ValueError):
            sync.sync(self.sources, True)
        self.assertFalse(self.changes)

    def test_old_or_modified_navigation_is_not_replaced(self):
        self.front["content"] = sync.NAV + "\n\n自定义入口\n\n" + sync.ANCHOR
        with self.assertRaises(ValueError):
            sync.sync(self.sources, True)
        self.assertFalse(self.changes)

    def test_manual_blank_cancels_and_invalid_selection_never_writes(self):
        with patch("builtins.input", return_value=""):
            self.assertEqual(sync.sync(self.sources, manual=True), 0)
        for bad in ("0", "1,9", "-1", "a", "yes"):
            with patch("builtins.input", return_value=bad), self.assertRaises(ValueError):
                sync.sync(self.sources, manual=True)
        self.assertFalse(self.changes)

    def test_manual_selected_update_only_and_changed_source_stop(self):
        for src in self.sources[:2]:
            self.docs[sync.IDS[src.path]]["content"] = src.render("b" * 40)
        with patch("builtins.input", return_value="all"), patch.object(
            sync, "published", return_value="c" * 40
        ):
            with self.assertRaises(ValueError):
                sync.sync(self.sources, manual=True)
        self.assertFalse(self.changes)
        with patch("builtins.input", return_value="2"), patch.object(
            sync, "published", return_value="a" * 40
        ):
            self.assertEqual(sync.sync(self.sources, manual=True), 1)
        self.assertEqual(self.changes, [("update", sync.IDS[self.sources[1].path])])
        self.assertEqual(sync.sync(self.sources), 2)

    def test_manual_home_only_and_clean_run_no_prompt(self):
        with patch("builtins.input", return_value="1"):
            self.assertEqual(sync.sync(self.sources, manual=True), 1)
        self.assertEqual(self.changes, [("edit", sync.HOME)])
        with patch("builtins.input", side_effect=AssertionError("unexpected prompt")):
            self.assertEqual(sync.sync(self.sources, manual=True), 0)

    def test_retired_sources_stay_out_of_publication(self):
        self.assertEqual({Path(s.path).stem for s in self.sources},
                         {"delivery", "script", "audio", "subtitle", "cover", "character-art", "assembly"})
        self.assertEqual({src.category for src in self.sources}, {"contracts"})
        self.assertEqual(set(sync.FOLDERS), {"contracts"})
        for title in ("作业手册", "执行模板"):
            self.front["content"] = f"## {title}速查\n\n" + sync.ANCHOR
            with self.assertRaisesRegex(ValueError, "旧导航"):
                sync.sync(self.sources, True)
        self.assertFalse(self.changes)

    def legacy_home(self):
        block = sync.navigation({src: self.docs[sync.IDS[src.path]] for src in self.sources})
        self.front["content"] = self.front["content"].replace(sync.ANCHOR, block)
        # Synthetic new contracts exercise first publication without registering retired sources.
        self.new_paths = ["docs/contracts/example-a.md", "docs/contracts/example-b.md"]
        for path in self.new_paths:
            sync.SOURCES[path] = Path(path).stem
            sync.IDS[path] = ""
            self.sources.append(sync.Source(Path("."), "fanren-work", path, "a" * 40))
        return block

    def test_pending_sources_keep_existing_contracts_usable(self):
        self.legacy_home()
        for path in self.new_paths:
            sync.IDS[path] = ""

        def pending(repo, verb, *args):
            if verb == "log" and args[-1] in self.new_paths:
                return b""
            return self.git(repo, verb, *args)
        with patch.object(sync, "git", pending):
            self.assertEqual(sync.sync(self.sources), 0)
            self.assertEqual(self.output.getvalue().count("待首次推送"), len(self.new_paths))
            sync.IDS[self.new_paths[0]] = str(uuid4())
            with self.assertRaises(ValueError):
                sync.sync(self.sources, True)
        self.assertFalse(self.changes)

    def test_unpinned_page_in_different_folder_is_not_recreated(self):
        self.legacy_home()
        uid = str(uuid4())
        self.docs[uid] = self.row(uid, sync.SOURCES[self.new_paths[0]], folder_id=sync.FOLDER)
        with self.assertRaisesRegex(ValueError, "其他目录已有同名页"):
            sync.sync(self.sources, True)
        self.assertFalse(self.changes)

    def test_contract_partial_selection_lost_create_and_navigation(self):
        old = self.legacy_home()
        home_index = len(self.new_paths) + 1
        self.assertEqual(sync.sync(self.sources), home_index)
        self.assertFalse(self.changes)
        self.lost = True
        with patch("builtins.input", return_value=f"2,{home_index}"), patch.object(sync, "published", return_value="a"*40):
            self.assertEqual(sync.sync(self.sources, manual=True), 2)
        self.assertIn("fanren-work/交付契约/example-b", self.output.getvalue())
        self.assertEqual(self.docs[self.changes[0][1]]["folder_id"], sync.FOLDERS["contracts"][2])
        self.assertIn(old.split(sync.ANCHOR)[0].rstrip(), self.front["content"])
        self.assertNotIn("执行模板速查", self.front["content"])
        self.assertEqual(sync.sync(self.sources, True), len(self.new_paths))
        self.assertEqual(sync.sync(self.sources), 0)
        self.assertEqual([v for v, _ in self.changes].count("create"), len(self.new_paths))
        self.assertEqual(self.front["content"].count("mention://doc/"), len(self.sources))
        self.assertIn("example-a", self.front["content"])
        self.assertIn("example-b", self.front["content"])
        for src in self.sources:
            page, = [row for row in self.docs.values() if row["title"] == src.title]
            self.assertEqual(page["folder_id"], sync.FOLDERS[src.category][1 if src.path.startswith("docs/v3/") else 2])

    def test_skip_home_and_refuse_edited_navigation(self):
        self.legacy_home()
        before = self.front["content"]
        with patch("builtins.input", return_value="1"), patch.object(sync, "published", return_value="a"*40):
            self.assertEqual(sync.sync(self.sources, manual=True), 1)
        self.assertEqual(self.front["content"], before)
        self.front["content"] = before.replace(sync.ANCHOR, "已有维护说明\n" + sync.ANCHOR)
        with self.assertRaises(ValueError):
            sync.sync(self.sources, True)
        self.assertEqual(len(self.changes), 1)
