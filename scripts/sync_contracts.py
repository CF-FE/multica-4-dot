"""手动发布已推送的交付契约、作业手册和执行模板。默认预演，不写入共享知识库。"""
import argparse
from dataclasses import dataclass
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path
import posixpath
import re
import subprocess
import sys
from urllib.parse import urlsplit
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
WS = "e25be43b-82b6-419d-9085-bb5c5700b1af"
PROJECT = "be3d81b3-9bbd-4b58-98f6-6180911cea96"
FOLDER = "ebe16dc2-b84b-4bb9-aa42-df85c32664b7"
COMMON = "10a5c090-f38a-4085-bad1-44c40115ba56"
SPECIFIC = "2032cd0d-d0c4-421f-a320-2cfa7619af96"
# Each category has a workspace folder and a project folder of the same name.
FOLDERS = {
    "contracts": ("交付契约", COMMON, SPECIFIC),
    "manuals": ("作业手册", "96afd630-61ad-4834-b33d-d15f580b12b6", "4dc6e685-5ed0-45ab-b2f0-96ef2d35b204"),
    "templates": ("执行模板", "bb0bfcdb-63cc-4e4b-8a4c-e0c64d503167", "c9ca3913-c983-4bd6-884c-eac25fdda49e"),
}
HOME = "b6c1968b-62be-460c-b044-6f6a4742eb8d"
HOME_TITLE = "凡人项目制作与验收入口"
ANCHOR = "## 从单集原卡开始"
NAV = "## 交付契约速查"
SOURCES = {
    "docs/v3/contracts/delivery.md": "通用交付契约",
    "docs/contracts/audio.md": "音频制作交付契约",
    "docs/contracts/subtitle.md": "字幕制作交付契约",
    "docs/contracts/cover.md": "封面制作交付契约",
    "docs/contracts/character-art.md": "角色绘画素材契约",
    "docs/v3/manuals/leaf-task.md": "通用叶子任务作业手册",
    "docs/manuals/subtitle.md": "凡人字幕作业手册",
    "docs/manuals/audio.md": "凡人音频作业手册",
    "docs/v3/templates/leaf-task.md": "通用叶子任务执行模板",
    "docs/templates/subtitle.md": "凡人字幕执行模板",
    "docs/templates/audio.md": "凡人音频执行模板",
}
# Pin IDs after initial publication. A missing pinned page must never be recreated.
IDS = {
    "docs/v3/contracts/delivery.md": "a3212dd9-112d-47fd-a81c-34d459101c42",
    "docs/contracts/audio.md": "677bc072-c61a-40e4-a9f5-d8bfba4c9ae9",
    "docs/contracts/subtitle.md": "6598d673-1b43-4375-b029-7cd38bff14e4",
    "docs/contracts/cover.md": "6193c152-1ea4-471e-8900-8d76262d2e2d",
    "docs/contracts/character-art.md": "d06faa95-a2cb-404c-b83d-aca0b01ce2f6",
    "docs/v3/manuals/leaf-task.md": "4aeb4ac7-6797-4545-bedb-9d73407c4e2a",
    "docs/manuals/subtitle.md": "c48d605d-0093-42cc-9667-4e42d619258e",
    "docs/manuals/audio.md": "36547c6b-5a3b-4b39-8dc7-7d7ea76ed816",
    "docs/v3/templates/leaf-task.md": "889a05a5-eb3f-4b3d-8eee-cb693650b3ec",
    "docs/templates/subtitle.md": "15064690-21ef-4321-a67e-8d7bf7546cca",
    "docs/templates/audio.md": "b1e3c934-e628-49eb-bcb3-dad556b2a449",
}
COMMIT = re.compile("[0-9a-f]{40}")


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], timeout=40)


def published(repo, name):
    remote = git(repo, "remote", "get-url", "origin").decode().strip()
    require(
        remote.removesuffix(".git") in ("git@github.com:CF-FE/" + name, "https://github.com/CF-FE/" + name),
        "仓库来源不符 " + name,
    )
    head = git(repo, "rev-parse", "refs/remotes/origin/main").decode().strip()
    live = git(repo, "ls-remote", "--exit-code", "origin", "refs/heads/main").decode().split()
    require(live == [head, "refs/heads/main"], "本地 origin/main 落后，请先核对远端 " + name)
    return head


def cli(*args, body=None):
    return json.loads(
        subprocess.check_output(
            ["multica", "--workspace-id", WS, *args, "--output", "json"],
            input=None if body is None else body.encode(),
            timeout=35,
        )
    )


@dataclass(frozen=True)
class Source:
    repo: Path
    name: str
    path: str
    head: str

    @property
    def category(self):
        return Path(self.path).parent.name

    @property
    def folder(self):
        return FOLDERS[self.category][1 if self.name == "multica-4-dot" else 2]

    @property
    def destination(self):
        prefix = "" if self.name == "multica-4-dot" else self.name + "/"
        return prefix + FOLDERS[self.category][0] + "/" + self.title

    @property
    def title(self):
        return SOURCES[self.path]

    def version(self):
        rev = git(self.repo, "log", "-1", "--format=%H", self.head, "--", self.path).decode().strip()
        if not rev and not IDS[self.path]:
            return None  # Newly registered, never pushed to this repo's main.
        require(COMMIT.fullmatch(rev), "缺发布提交 " + self.path)
        require(
            git(self.repo, "rev-parse", self.head + ":" + self.path)
            == git(self.repo, "rev-parse", rev + ":" + self.path),
            "来源版本不一致",
        )
        return rev

    def url(self, rev, path):
        return f"https://github.com/CF-FE/{self.name}/blob/{rev}/{path}"

    def render(self, rev):
        require(COMMIT.fullmatch(rev), "无效的提交")
        raw = git(self.repo, "show", rev + ":" + self.path)
        text = raw.decode().strip()
        title, rest = text.split("\n", 1)
        require(
            title.startswith("# ") and re.match(r"\**v\d", rest.strip()) and "mention://" not in text,
            "文档格式或受众需复查 " + self.path,
        )

        def link(match):
            addr = match[1]
            u = urlsplit(addr)
            if addr.startswith(("#", "https://")):
                return match[0]
            require(
                not (u.scheme or u.netloc or u.query or addr.startswith("/") or "\\" in addr)
                and re.fullmatch(r"[\w./-]+", u.path),
                "不支持的引用 " + addr,
            )
            path = posixpath.normpath(posixpath.join(posixpath.dirname(self.path), u.path))
            require(not path.startswith("../") and path != "..", "引用越界")
            require(git(self.repo, "cat-file", "-t", rev + ":" + path).strip() == b"blob", "定版缺引用 " + path)
            return "](" + self.url(rev, path) + ("#" + u.fragment if u.fragment else "") + ")"

        content = re.sub(r"\]\(([^)]+)\)", link, rest.strip())
        return (
            f"[仓库定版]({self.url(rev,self.path)}) · `{rev}`\n\n"
            f"源文件 SHA-256 `{sha256(raw).hexdigest()}`\n\n"
            "本页供速查。以原任务选定的版本和范围为准，换版不改变在途约定。\n\n"
            f"{title}\n\n{content}"
        )


def check_page(page, title, folder, uid):
    require(
        page["workspace_id"] == WS
        and page["visibility"] == "workspace"
        and page["folder_id"] == folder
        and page["id"] == uid
        and page["title"] == title
        and page["revision"] >= 1,
        "页面身份或目录有变化 " + title,
    )
    return page


def listing():
    tree = cli("doc", "list", "--scope", "workspace")
    expected = [("fanren-work", None, FOLDER)]
    for title, common, specific in FOLDERS.values():
        expected.extend([(title, None, common), (title, FOLDER, specific)])
    for title, parent, uid in expected:
        folders = [i for i in tree["folders"] if i["title"] == title and i["parent_id"] == parent]
        require(
            len(folders) == 1
            and folders[0]["id"] == uid
            and folders[0]["workspace_id"] == WS
            and folders[0]["visibility"] == "workspace",
            "目录不唯一或不可见 " + uid,
        )
    return tree["docs"]


def existing(src, docs):
    uid = IDS[src.path]
    hits = [d for d in docs if (d["title"] == src.title and d["folder_id"] == src.folder) or d["id"] == uid]
    if not hits and not uid:
        require(not any(d["title"] == src.title for d in docs), "其他目录已有同名页，先核原页 " + src.title)
        return None
    require(len(hits) == 1, "查不到原页或有重名 " + src.title)
    uid = uid or hits[0]["id"]
    require(str(UUID(uid)) == uid and hits[0]["id"] == uid, "原页 ID 不一致")
    return check_page(cli("doc", "get", uid), src.title, src.folder, uid)


def inspect_page(src, docs):
    rev = src.version()
    prev = existing(src, docs)
    if not rev:
        require(prev is None, "已有知识页但主线无来源 " + src.path)
        print("待首次推送，跳过", src.destination)
        return None
    new = src.render(rev)
    if prev and prev["content"] != new:
        old = re.match(r"\[仓库定版\]\(https://github.com/CF-FE/[\w.-]+/blob/([a-f0-9]{40})/", prev["content"])
        require(old and prev["content"] == src.render(old[1]), "独立编辑或来源不符 " + src.title)
        git(src.repo, "merge-base", "--is-ancestor", old[1], rev)
    return prev, new


def publish(src, prev, body):
    # One writer. Never resend a create/update after a missing response.
    require(existing(src, listing()) == prev, "写前页面变化 " + src.title)
    if prev:
        cmd = ["update", prev["id"], "--base-revision", str(prev["revision"])]
    else:
        cmd = ["create", "--title", src.title, "--visibility", "workspace"]
        if src.folder:
            cmd.extend(["--folder", src.folder])
    try:
        cli("doc", *cmd, "--content-stdin", "--message", "同步仓库定版 " + src.title, body=body)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        current = existing(src, listing())
        if not current or current["content"] != body:
            raise
        return current
    current = existing(src, listing())
    require(current and current["content"] == body, "发布读回不符 " + src.title)
    return current


def home():
    return check_page(cli("doc", "get", HOME), HOME_TITLE, FOLDER, HOME)


def navigation(pages):
    blocks = []
    for category, (title, _, _) in FOLDERS.items():
        links = [f"[{s.title}](mention://doc/{p['id']})" for s, p in pages.items() if p and s.category == category]
        if links:
            blocks.extend(["## " + title + "速查", " · ".join(links)])
    return "\n\n".join([*blocks, ANCHOR])


def previous_navigation(front, pages):
    """Accept only the exact generated block, including earlier partial releases."""
    require(front.count(ANCHOR) == 1 and front.count(NAV) <= 1, "首页锚点变化")
    start = front.index(NAV) if NAV in front else front.index(ANCHOR)
    old = front[start:front.index(ANCHOR) + len(ANCHOR)]
    linked = {s: p for s, p in pages.items() if p and "mention://doc/" + p["id"] in old}
    require(old == navigation(linked), "首页导航需合并")
    if NAV in front:
        require(
            all(s in linked for s in pages if s.category == "contracts" and IDS[s.path]),
            "首页原契约链接缺失",
        )
    for title, _, _ in FOLDERS.values():
        header = "## " + title + "速查"
        require(front.count(header) == old.count(header), "首页已有其他导航 " + title)
    return old


def choose(plan, nav_needed):
    """One explicit choice for this exact preview. An empty answer always cancels."""
    items = []
    for src, (prev, body) in plan.items():
        old = prev["content"] if prev else ""
        if old == body:
            continue
        items.append(src)
        print(f"\n[{len(items)}] {src.destination}")
        print(
            "\n".join(unified_diff(old.splitlines(), body.splitlines(), "知识库原页", "已推送定版", lineterm="", n=2))
        )
    if nav_needed:
        items.append(HOME)
        print(f"\n[{len(items)}] {HOME_TITLE} · 补入已发布页与本次新建页的导航，保留其他内容")
    if not items:
        return set()
    choice = input("发布到 cloud-work 共享知识库。输入要发布的序号（逗号分隔），全部输入 all，回车取消：").strip()
    if not choice:
        return set()
    if choice == "all":
        return set(items)
    numbers = [s.strip() for s in choice.replace("，", ",").split(",")]
    require(all(s.isdecimal() and 1 <= int(s) <= len(items) for s in numbers), "序号无效，未发布")
    return {items[int(s) - 1] for s in numbers}


def sync(sources, apply=False, *, manual=False):
    require(
        set(IDS) == set(SOURCES)
        and len(sources) == len(SOURCES)
        and [s.path for s in sources] == list(SOURCES),
        "发布清单与页面映射不一致",
    )
    project = cli("project", "get", PROJECT)
    require(
        project["id"] == PROJECT
        and project["workspace_id"] == WS
        and project["title"] == "fanren-work"
        and project["visibility"] == "workspace"
        and not project.get("archived_at"),
        "项目或可见范围不符",
    )
    docs = listing()
    plan = {}
    for src in sources:
        item = inspect_page(src, docs)
        if item is not None:
            plan[src] = item
    front = home()["content"]
    pages = {s: p for s, (p, _) in plan.items()}
    old_nav = previous_navigation(front, pages)
    nav_needed = old_nav != navigation(pages) or not all(pages.values())
    if manual:
        selected = choose(plan, nav_needed)
        if not selected:
            print(
                "未选中任何变更。"
                if nav_needed or any(not p or p["content"] != body for p, body in plan.values())
                else "已推送的登记页和首页均一致。"
            )
            return 0
        # Never replace the reviewed preview with a newer commit after selection.
        for repo, name, head in {(s.repo, s.name, s.head) for s in sources if s in selected}:
            require(published(repo, name) == head, "远端提交已变，请重新预演")
        require(home()["content"] == front, "首页已变，请重新预演")
        docs = listing()
        for src in sources:
            if src in selected:
                require(existing(src, docs) == pages[src], "知识页已变，请重新预演 " + src.title)
        apply = True
    else:
        selected = {*plan, HOME}
    changes = 0
    for src, (prev, body) in plan.items():
        if src not in selected:
            continue
        change = not prev or prev["content"] != body
        if change:
            changes += 1
            if apply:
                pages[src] = publish(src, prev, body)
        page = pages[src] or {}
        print(
            src.destination,
            ("更新" if prev else "新增") if change else "一致",
            page.get("id", "-"),
            page.get("revision", "-"),
            sha256(body.encode()).hexdigest()[:12],
        )
    if HOME in selected and (old_nav != navigation(pages) or (not apply and nav_needed)):
        changes += 1
        print("首页补导航")
        if apply:
            block = navigation(pages)
            require(home()["content"] == front, "首页在发布期间变化")
            # Include the predecessor for the first insertion. ANCHOR alone survives an edit.
            old = old_nav
            if old_nav == ANCHOR:
                prefix = front[:front.index(old_nav)].rstrip().splitlines()
                require(prefix, "首页缺少导航前文")
                old = front[front.rindex(prefix[-1], 0, front.index(ANCHOR)) : front.index(ANCHOR) + len(ANCHOR)]
            updated = front.replace(old_nav, block)
            try:
                cli("doc", "edit", HOME, "--old", old, "--new", old.replace(old_nav, block),
                    "--message", "同步制作资料速查导航")
            except (subprocess.SubprocessError, json.JSONDecodeError):
                if home()["content"] != updated:
                    raise
            require(home()["content"] == updated, "首页合并后需对账")
    if manual:
        docs = listing()
        for src in sources:
            if src in selected:
                require(existing(src, docs)["content"] == plan[src][1], "读回不一致 " + src.title)
        if HOME in selected:
            require(navigation(pages) in home()["content"], "首页导航需复查")
        else:
            require(home()["content"] == front, "首页发生并发修改，请核对导航")
        print("已核对所选页面，未选项保留原状。")
    elif apply:
        require(sync(sources) == 0, "发布后不一致")
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--manual", action="store_true", help="查看逐页差异，选择要发布的条目，回车取消")
    group.add_argument("--apply", action="store_true", help="明确授权整批发布时直接写入全部差异")
    group.add_argument("--check", action="store_true", help="只读检查，不一致时返回非零")
    args = parser.parse_args()
    project = ROOT.parent / "fanren-work"
    common = published(ROOT, "multica-4-dot")
    specific = published(project, project.name)
    sources = [
        Source(ROOT, "multica-4-dot", path, common)
        if path.startswith("docs/v3/")
        else Source(project, "fanren-work", path, specific)
        for path in SOURCES
    ]
    count = sync(sources, args.apply, manual=args.manual)
    print("本次变更" if args.apply or args.manual else "待同步", count)
    return int(args.check and count > 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (EOFError, KeyboardInterrupt):
        sys.exit("已停止。若中断发生在发布期间，先用 --check 核对结果。")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"同步停止。{error}。先核对原页与 origin/main，禁止盲目重发。")
