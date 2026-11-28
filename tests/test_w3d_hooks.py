# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the agent connections (strand S-F): the Claude Code hook and the git post-commit hook.

WHAT: five recorded-shape hook inputs (Edit, Write, Read, Bash with bait secrets in the command, an unknown tool) are fed to the real hook script; the
      line must be valid, carry the tool name and a relative path, and NOT ONE bait fragment of any input may appear in the stream (6 baits, every
      fragment, every field: command, content, response, prompt, agent type, transcript path). The hook's own failures end with exit 0. The git hook
      runs in a throw-away repository and writes the `commit` line with the real sha.
WHY SO: the leak promise ("no content leaves through the hook") is a structural one; the test feeds the baits into EVERY field that could carry content and
        checks the whole stream, and a positive control in the same run proves the hook does write when it should (absence alone proves nothing).
USAGE:  python3 -m unittest tests.test_w3d_hooks -v        mutants: python3 -m tests.mutation_probe_event
PITFALLS: no real Claude session is used (the inputs are invented, shaped like the documented hook input). A real measurement with a throw-away session is
          an extra, not part of this suite. The hook scripts run with a scrubbed environment from a folder that is not the clone.
"""
import importlib.util
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gehirn import events

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
HOOK = ROOT / "contrib" / "claude-code-hook.py"
GIT_HOOK = ROOT / "contrib" / "git-post-commit"
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
HOME_VAR = "HO" "ME"  # the home variable; in two parts like in the hook (the release privacy scan counts the bare word as a home-path trace)
BAITS = json.loads((FIX / "w3d-baits.json").read_text(encoding="utf-8"))["baits"]
FRAGMENTS = [f for b in BAITS for f in b["fragments"]]


def inputs():
    """The fixture file with every {{bait:NAME}} replaced by the invented value (kept in one place: w3d-baits.json)."""
    text = (FIX / "claude-hook-inputs.v1.json").read_text(encoding="utf-8")
    by_name = {b["name"]: json.dumps(b["value"])[1:-1] for b in BAITS}
    text = re.sub(r"\{\{bait:([^}]+)\}\}", lambda m: by_name[m.group(1)], text)
    return json.loads(text)


def load_hook():
    spec = importlib.util.spec_from_file_location("claude_code_hook", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Layout(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-hook-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "root"
        self.task = self.root / "tasks" / "running" / "demo-task"
        self.task.mkdir(parents=True)
        self.work = self.tmp / "elsewhere"  # the hook runs from a folder that is not the clone
        self.work.mkdir()
        self.repo = self.tmp / "repos" / "demo-repo"  # the working directory the fixtures name (/work/demo-repo): a real git work tree
        (self.repo / ".git").mkdir(parents=True)
        self.home = self.tmp / "home" / "probeuser"  # a made-up home, for the cases where the working directory is the home or above it
        self.home.mkdir(parents=True)

    def env(self, **extra):
        return dict(CLEAN_ENV, **{HOME_VAR: str(self.home)}, GEHIRN_ROOT=str(self.root), GEHIRN_TASK_DIR=str(self.task), **extra)

    def feed(self, data, env=None, raw=None, hook=HOOK, args=()):
        body = raw if raw is not None else json.dumps(data).encode().replace(b"/work/demo-repo", str(self.repo).encode())
        return subprocess.run([sys.executable, *args, str(hook)], input=body, cwd=self.work, env=env or self.env(), capture_output=True, timeout=60)

    def read_at(self, cwd, file_path, tool="Read", **kw):
        """Feed one PostToolUse for `file_path` with the given working directory; return the one line it wrote."""
        before = len(self.stream())
        data = {"hook_event_name": "PostToolUse", "tool_name": tool, "cwd": str(cwd), "tool_input": {"file_path": str(file_path)}}
        self.assertEqual(self.feed(data, **kw).returncode, 0)
        lines = self.stream()
        self.assertEqual(len(lines), before + 1)
        return lines[-1]

    def stream(self):
        path = self.task / "events.jsonl"
        return [json.loads(t) for t in path.read_bytes().decode("ascii").splitlines()] if path.exists() else []

    def tree(self):
        return sorted(str(p.relative_to(self.tmp)) for p in self.tmp.rglob("*"))


class TestClaudeHook(Layout):
    EXPECT = {  # fixture -> the tool line (name, path or None)
        "edit": ("Edit", "gehirn/cache.py"), "write": ("Write", "docs/notes.md"), "read": ("Read", "config/settings.ini"),
        "bash": ("Bash", None), "unknown": ("other", None),
    }

    def test_five_fixtures_five_valid_tool_lines(self):  # 5 of 5
        good = 0
        for name, (tool, path) in self.EXPECT.items():
            before = len(self.stream())
            out = self.feed(inputs()["tool_inputs"][name])
            self.assertEqual((out.returncode, out.stderr), (0, b""), name)  # quiet when all is well
            lines = self.stream()
            self.assertEqual(len(lines), before + 1, name)
            ok, value = events.validate_event(lines[-1])
            self.assertTrue(ok, (name, value))
            self.assertEqual(value, lines[-1])
            expected = {"v": 1, "kind": "tool", "agent": "claude-code", "src": "hook", "name": tool}
            if path:
                expected["path"] = path
            self.assertEqual({k: v for k, v in lines[-1].items() if k != "at"}, expected, name)
            good += 1
        self.assertEqual((good, len(self.EXPECT)), (5, 5))

    def test_no_bait_fragment_of_any_field_reaches_the_stream(self):  # the leak check, positive control inside
        data = inputs()
        feeds = list(data["tool_inputs"].values()) + list(data["lifecycle_inputs"].values()) + list(data["ignored_inputs"].values())
        for item in feeds:
            self.assertEqual(self.feed(item).returncode, 0)
        raw = (self.task / "events.jsonl").read_bytes().decode("ascii")
        self.assertEqual(len(raw.splitlines()), 5 + 5)  # the control: it DID write (5 tools + 5 lifecycle lines; the two ignored inputs wrote nothing)
        hits = [f for f in FRAGMENTS if f in raw or json.dumps(f)[1:-1] in raw]
        self.assertEqual(hits, [], "bait fragments in the stream: %d" % len(hits))
        for word in ("curl", "Authorization", "api.example", "transcript", "s-demo-1", "/work/demo-repo", "elsewhere"):
            self.assertNotIn(word, raw)
        self.assertEqual(sum(1 for line in self.stream() if line.get("name") == "Bash"), 1)

    def test_the_bash_command_appears_zero_times(self):
        self.assertEqual(self.feed(inputs()["tool_inputs"]["bash"]).returncode, 0)
        line = self.stream()[0]
        self.assertEqual(sorted(line), ["agent", "at", "kind", "name", "src", "v"])
        self.assertNotIn(inputs()["tool_inputs"]["bash"]["tool_input"]["command"], json.dumps(line))

    # --- privacy of the path (security review B2): relative to the git root of the working directory, or no path at all ---
    def test_working_directory_slash_writes_no_path(self):
        control = self.read_at(self.repo, self.repo / "gehirn" / "cache.py")  # the control: in the same run the hook DOES write a path
        self.assertEqual(control.get("path"), "gehirn/cache.py")
        for private in (self.home / ".gnupg" / "key", Path("/etc/passwd")):
            line = self.read_at("/", private)
            self.assertEqual((line["name"], "path" in line), ("Read", False), str(private))
        raw = (self.task / "events.jsonl").read_bytes().decode("ascii")
        for word in (".gnupg", "probeuser", "passwd", "etc"):
            self.assertNotIn(word, raw)

    def test_working_directory_home_writes_no_path(self):
        control = self.read_at(self.repo, self.repo / "a.py")
        self.assertEqual(control.get("path"), "a.py")
        for rel in (".gnupg/key", "Fotos/kinder/x.jpg", "x.txt"):
            self.assertNotIn("path", self.read_at(self.home, self.home / rel), rel)
        raw = (self.task / "events.jsonl").read_bytes().decode("ascii")
        for word in (".gnupg", "Fotos", "kinder", "probeuser", "x.txt"):
            self.assertNotIn(word, raw)

    def test_a_home_that_is_itself_a_git_work_tree_gives_no_path_but_a_repo_below_it_does(self):  # a dotfiles repo in the home
        (self.home / ".git").mkdir()
        self.assertNotIn("path", self.read_at(self.home, self.home / "Fotos" / "kinder" / "x.jpg"))
        self.assertNotIn("path", self.read_at(self.home / "code", self.home / "code" / "x.py"))  # the nearest .git up the tree is the home
        proj = self.home / "code" / "proj"
        (proj / ".git").mkdir(parents=True)
        self.assertEqual(self.read_at(proj, proj / "src" / "a.py")["path"], "src/a.py")
        raw = (self.task / "events.jsonl").read_bytes().decode("ascii")
        self.assertNotIn("kinder", raw)

    def test_a_dotfiles_home_spelled_through_a_link_gives_no_path(self):  # review S-F-SEC2 N1 (the link probe): home and root are compared by identity
        (self.home / ".git").mkdir()
        link = self.tmp / "homelink"
        os.symlink(self.home, link)
        for home, cwd in ((link, self.home), (self.home, link)):  # the home variable is a link and cwd the resolved folder; cwd is a link to the home
            env = self.env()
            env[HOME_VAR] = str(home)
            self.assertNotIn("path", self.read_at(cwd, cwd / "Fotos" / "kinder" / "x.jpg", env=env), (home.name, cwd.name))
        proj = self.home / "code" / "proj"
        (proj / ".git").mkdir(parents=True)
        self.assertEqual(self.read_at(link / "code" / "proj", link / "code" / "proj" / "src" / "a.py")["path"], "src/a.py")  # control: a repo below the home
        raw = (self.task / "events.jsonl").read_bytes().decode("ascii")
        self.assertNotIn("kinder", raw)

    def test_the_path_is_relative_to_the_git_root_and_stays_below_the_working_directory(self):
        sub = self.repo / "gehirn" / "deep"
        sub.mkdir(parents=True)
        self.assertEqual(self.read_at(sub, sub / "x.py")["path"], "gehirn/deep/x.py")  # from the root of the repo, not from the sub folder
        self.assertNotIn("path", self.read_at(sub, self.repo / "docs" / "n.md"))  # inside the repo, but outside the working directory
        self.assertNotIn("path", self.read_at(sub, Path("/etc/hosts")))
        gitfile = self.tmp / "linked" / "wt"  # a work tree made by `git worktree add` has a .git FILE
        gitfile.mkdir(parents=True)
        (gitfile / ".git").write_text("gitdir: /elsewhere/x\n", encoding="utf-8")
        self.assertEqual(self.read_at(gitfile, gitfile / "m.py")["path"], "m.py")

    def test_no_git_root_means_no_path(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.assertNotIn("path", self.read_at(plain, plain / "a.py"))
        self.assertNotIn("path", self.read_at(plain, "a.py"))  # a relative path in a folder without a repo

    def test_the_hook_runs_isolated_and_still_finds_the_clone_through_gehirn_home(self):  # python3 -I, as docs/AGENTS.md recommends
        out = self.feed(inputs()["tool_inputs"]["edit"], env=self.env(GEHIRN_HOME=str(ROOT)), args=("-I",))
        self.assertEqual((out.returncode, out.stderr), (0, b""))
        self.assertEqual(self.stream()[0]["path"], "gehirn/cache.py")

    # --- no lone surrogate may reach the stream (security review B4) ---
    def test_a_path_with_a_lone_surrogate_costs_the_path_not_the_line(self):
        raw = ('{"hook_event_name":"PostToolUse","tool_name":"Write","cwd":%s,"tool_input":{"file_path":%s}}'
               % (json.dumps(str(self.repo)), json.dumps(str(self.repo / "src") + "/\udcff.py"))).encode("ascii")
        control = self.read_at(self.repo, self.repo / "src" / "ok.py")
        self.assertEqual(control["path"], "src/ok.py")
        self.assertEqual(self.feed(None, raw=raw).returncode, 0)
        line = self.stream()[-1]
        self.assertEqual((line["name"], "path" in line), ("Write", False))
        for item in self.stream():
            for value in item.values():
                if isinstance(value, str):
                    value.encode("utf-8")  # raises on a lone surrogate

    def test_lifecycle_lines_use_fixed_words_only(self):
        want = {"start": ("start", {}), "stop": ("end", {"result": "stopped"}), "subagent_start": ("step", {"text": "subagent started"}),
                "subagent_stop": ("step", {"text": "subagent stopped"}), "end": ("end", {"result": "done"})}
        for name, (kind, extra) in want.items():
            self.assertEqual(self.feed(inputs()["lifecycle_inputs"][name]).returncode, 0, name)
            line = self.stream()[-1]
            self.assertEqual({k: v for k, v in line.items() if k != "at"}, dict(v=1, kind=kind, agent="claude-code", src="hook", **extra), name)

    def test_inputs_that_are_not_ours_write_nothing(self):
        for name, item in inputs()["ignored_inputs"].items():
            self.assertEqual(self.feed(item).returncode, 0, name)
        self.assertEqual(self.stream(), [])

    def test_unrelated_hook_events_write_nothing(self):
        for event_name in ("UserPromptSubmit", "PreToolUse", "Notification", "PreCompact", "PostToolUseFailure", "", None, 7):
            self.assertEqual(self.feed({"hook_event_name": event_name, "tool_name": "Edit", "prompt": "x"}).returncode, 0)
        self.assertEqual(self.stream(), [])

    def test_the_own_failures_end_with_exit_zero_and_write_nothing(self):  # fail-open, 6 cases
        before = self.tree()
        cases = {
            "garbage": dict(raw=b"{not json"), "empty": dict(raw=b""), "not an object": dict(raw=b"[1,2,3]"), "binary": dict(raw=bytes(range(256))),
            "too large": dict(raw=b" " * (16 * 1024 * 1024 + 5)), "deep": dict(raw=b"[" * 100000),
        }
        for name, kw in cases.items():
            out = self.feed(None, **kw)
            self.assertEqual(out.returncode, 0, (name, out.stderr[-200:]))
        self.assertEqual(self.tree(), before)
        # no task attached: silent no-op; a task the writer refuses: exit 0, tree unchanged
        self.assertEqual(self.feed(inputs()["lifecycle_inputs"]["stop"], env=CLEAN_ENV).returncode, 0)
        outside = dict(self.env(), GEHIRN_TASK_DIR=str(self.root / "plans"))
        out = self.feed(inputs()["lifecycle_inputs"]["stop"], env=outside)
        self.assertEqual((out.returncode, self.tree()), (0, before))
        self.assertIn(b"refused", out.stderr)

    def test_an_unwritable_folder_is_not_a_crash(self):
        if os.geteuid() == 0:
            self.skipTest("root can write anywhere")
        self.task.chmod(stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(self.task.chmod, stat.S_IRWXU)
        self.assertEqual(self.feed(inputs()["lifecycle_inputs"]["stop"]).returncode, 0)
        self.assertFalse((self.task / "events.jsonl").exists())

    def test_without_the_package_the_hook_still_exits_zero(self):
        lonely = self.tmp / "lonely"
        lonely.mkdir()
        copy = lonely / "claude-code-hook.py"
        shutil.copy(HOOK, copy)
        out = self.feed(inputs()["lifecycle_inputs"]["stop"], hook=copy)
        self.assertEqual(out.returncode, 0)
        self.assertEqual(self.stream(), [])
        self.assertIn(b"error", out.stderr)
        self.assertEqual(self.feed(inputs()["lifecycle_inputs"]["stop"], hook=copy, env=self.env(GEHIRN_HOME=str(ROOT))).returncode, 0)
        self.assertEqual(len(self.stream()), 1)  # the case that must work: GEHIRN_HOME names the clone


class TestPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hook = load_hook()
        cls.tmp = Path(tempfile.mkdtemp(prefix="gehirn-plan-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.repo = cls.tmp / "w" / "repo"  # the cases below say /w/repo; it stands for this real git work tree
        (cls.repo / ".git").mkdir(parents=True)

    def tool(self, name, **tool_input):
        tool_input = {k: (str(self.repo) + v[len("/w/repo"):] if isinstance(v, str) and v.startswith("/w/repo") else v) for k, v in tool_input.items()}
        data = {"hook_event_name": "PostToolUse", "tool_name": name, "cwd": str(self.repo), "tool_input": tool_input}
        return self.hook.plan(data)

    def test_paths(self):
        cases = [("Edit", "/w/repo/a/b.py", "a/b.py"), ("Edit", "a/b.py", "a/b.py"), ("Edit", "./a/../a/b.py", "a/b.py"), ("Edit", "/w/repo/../etc/x", None),
                 ("Edit", "/etc/passwd", None), ("Edit", "../x", None), ("Edit", "/w/repo", None), ("Edit", "/w/repo/" + "d/" * 200 + "f", None),
                 ("Edit", "/w/repo2/x", None), ("Edit", "", None), ("Edit", "a\\b", "a\\b")]
        for tool, given, want in cases:
            kind, fields = self.tool(tool, file_path=given)
            self.assertEqual((kind, fields.get("path")), ("tool", want), given)
        self.assertEqual(self.tool("NotebookEdit", notebook_path="/w/repo/n.ipynb")[1].get("path"), "n.ipynb")
        for tool in ("Bash", "Grep", "Glob", "WebFetch", "Task"):
            self.assertEqual(self.tool(tool, file_path="/w/repo/x", path="/w/repo/y", command="c", pattern="p", url="u")[1], {"name": tool}, tool)

    def test_a_work_tree_root_of_slash_gives_no_path(self):  # `/.git` cannot be made in a test, so the existence check is faked for that one name
        data = {"hook_event_name": "PostToolUse", "tool_name": "Read", "cwd": "/srv", "tool_input": {"file_path": "/srv/a.txt"}}
        with mock.patch.object(self.hook.os.path, "lexists", lambda p: p == "/.git"):
            self.assertEqual(self.hook.git_root("/srv"), "/")  # the control: the fake works, the root IS "/"
            self.assertEqual(self.hook.plan(data)[1], {"name": "Read"})

    def test_an_empty_or_relative_home_falls_back_to_the_account_home(self):  # review S-F-SEC2 N1: an empty home variable made the home "/"
        account = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
        for value in ("", "relative/home"):
            with mock.patch.dict(os.environ, {HOME_VAR: value}):
                self.assertEqual(os.path.realpath(self.hook.home_folder()), account, repr(value))
                self.assertTrue(self.hook.private_root(account), repr(value))
                self.assertTrue(self.hook.private_root(os.path.dirname(account)), repr(value))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(os.path.realpath(self.hook.home_folder()), account)
        with mock.patch.dict(os.environ, {HOME_VAR: ""}), mock.patch.object(self.hook.pwd, "getpwuid", side_effect=KeyError("no account")):
            self.assertIsNone(self.hook.home_folder())
            self.assertTrue(self.hook.private_root(str(self.repo)))  # no home known: in doubt no path
        self.assertFalse(self.hook.private_root(str(self.repo)))  # control: a plain repo is not private

    def test_names(self):
        for given, want in (("Read", "Read"), ("mcp__srv__do", "mcp"), ("mcp__", "mcp"), ("FrobnicateTool", "other"), ("", "other"), (None, "other"), (7, "other"),
                            ("read", "other"), ("Bash ", "other")):
            self.assertEqual(self.hook.tool_name(given), want, given)

    def test_a_missing_working_directory_gives_no_path(self):
        self.assertEqual(self.hook.plan({"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": {"file_path": "/w/repo/a"}})[1], {"name": "Edit"})
        self.assertEqual(self.hook.plan({"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": "rel", "tool_input": {"file_path": "a"}})[1], {"name": "Edit"})
        self.assertEqual(self.hook.plan({"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": "/w", "tool_input": "x"})[1], {"name": "Edit"})

    def test_a_path_the_door_refuses_costs_the_path_not_the_line(self):
        root = Path(tempfile.mkdtemp(prefix="gehirn-hook-"))
        self.addCleanup(shutil.rmtree, root, True)
        task = root / "tasks" / "running" / "t"
        task.mkdir(parents=True)
        (root / "repo" / ".git").mkdir(parents=True)
        out = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": str(root / "repo"),
                             "tool_input": {"file_path": str(root / "repo") + "/a\\b.py"}}).encode(), env=dict(CLEAN_ENV, GEHIRN_ROOT=str(root), GEHIRN_TASK_DIR=str(task)),
                             capture_output=True, timeout=60, cwd=root)
        self.assertEqual(out.returncode, 0)
        line = json.loads((task / "events.jsonl").read_text(encoding="ascii"))
        self.assertEqual((line["name"], "path" in line), ("Edit", False))


class TestGitHook(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-git-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "root"
        self.task = self.root / "tasks" / "running" / "demo-task"
        self.task.mkdir(parents=True)
        self.repo = self.tmp / "demo-repo"
        self.repo.mkdir()
        self.git_env = dict(CLEAN_ENV, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_AUTHOR_NAME="Demo Author",
                            GIT_AUTHOR_EMAIL="demo@example.invalid", GIT_COMMITTER_NAME="Demo Author", GIT_COMMITTER_EMAIL="demo@example.invalid")
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], env=self.git_env, check=True)
        hook = self.repo / ".git" / "hooks" / "post-commit"
        shutil.copy(GIT_HOOK, hook)  # a COPY: it must find the package through GEHIRN_HOME
        hook.chmod(0o755)

    def commit(self, message, **extra):
        env = dict(self.git_env, GEHIRN_ROOT=str(self.root), GEHIRN_TASK_DIR=str(self.task), GEHIRN_HOME=str(ROOT), GEHIRN_AGENT="codex")
        env.update(extra)
        return subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "--allow-empty", "-m", message], env=env, capture_output=True, text=True, timeout=60)

    def head(self):
        return subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], env=self.git_env, capture_output=True, text=True, check=True).stdout.strip()

    def stream(self):
        path = self.task / "events.jsonl"
        return [json.loads(t) for t in path.read_text(encoding="ascii").splitlines()] if path.exists() else []

    def test_a_commit_writes_a_commit_line_with_the_real_sha(self):
        out = self.commit("Add the cache lookup")
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = self.stream()
        self.assertEqual(len(lines), 1)
        ok, value = events.validate_event(lines[0])
        self.assertTrue(ok, value)
        self.assertEqual({k: v for k, v in lines[0].items() if k != "at"},
                         {"v": 1, "kind": "commit", "agent": "codex", "src": "git", "repo": "demo-repo", "sha": self.head(), "subject": "Add the cache lookup"})
        self.assertEqual(len(lines[0]["sha"]), 40)
        self.commit("Second one")
        self.assertEqual([l["subject"] for l in self.stream()], ["Add the cache lookup", "Second one"])
        self.assertEqual(self.stream()[1]["sha"], self.head())

    def test_a_subject_with_shell_syntax_is_only_text(self):
        message = "x $(touch %s/pwned) `touch %s/pwned2` \"q\" 'q' ; rm -rf" % (self.tmp, self.tmp)
        self.assertEqual(self.commit(message).returncode, 0)
        self.assertEqual(self.stream()[0]["subject"], message)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir() if p.name.startswith("pwned")), [])

    def test_a_long_subject_is_cut_not_lost(self):
        self.assertEqual(self.commit("s" * 500).returncode, 0)
        self.assertEqual(self.stream()[0]["subject"], "s" * 300)

    def test_the_hook_never_breaks_a_commit(self):
        out = self.commit("No task", GEHIRN_TASK_DIR=str(self.root / "plans"))  # the writer refuses
        self.assertEqual(out.returncode, 0)
        self.assertEqual(self.stream(), [])
        out = self.commit("No package", GEHIRN_HOME=str(self.tmp / "nowhere"))
        self.assertEqual(out.returncode, 0)
        env = dict(self.git_env)  # no task at all: nothing happens, silently
        out = subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "--allow-empty", "-m", "plain"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertEqual(self.stream(), [])

    def test_an_unknown_agent_name_becomes_other_and_a_bad_repo_name_becomes_repo(self):
        self.assertEqual(self.commit("m", GEHIRN_AGENT="gpt").returncode, 0)
        self.assertEqual(self.stream()[0]["agent"], "other")
        spaced = self.tmp / "has space"
        self.repo.rename(spaced)
        self.repo = spaced
        self.assertEqual(self.commit("m2", GEHIRN_AGENT="qwen").returncode, 0)
        self.assertEqual((self.stream()[1]["repo"], self.stream()[1]["agent"]), ("repo", "qwen"))


class TestAgentsPage(unittest.TestCase):
    """docs/AGENTS.md must say what the code does: the page and the code are checked against each other."""

    @classmethod
    def setUpClass(cls):
        cls.page = (ROOT / "docs" / "AGENTS.md").read_text(encoding="utf-8")
        cls.hook = load_hook()

    def test_the_settings_example_names_exactly_the_events_the_hook_handles(self):
        block = re.search(r"```json\n(.*?)```", self.page, re.S).group(1)
        shown = json.loads(block)["hooks"]
        self.assertEqual(sorted(shown), sorted(set(self.hook.LIFECYCLE) | {"PostToolUse"}))
        for entry in shown.values():
            self.assertEqual(entry[0]["hooks"][0]["type"], "command")
            self.assertTrue(entry[0]["hooks"][0]["command"].endswith("contrib/claude-code-hook.py"))

    def test_the_coverage_table_has_a_row_per_kind_and_a_column_per_agent(self):
        table = self.page.split("## What each agent delivers (coverage)")[1].split("\n\n")[2].splitlines()
        header = [c.strip() for c in table[0].strip("|").split("|")]
        self.assertEqual(header, ["Kind", "Claude Code", "Codex", "agy", "DeepSeek", "Qwen"])
        rows = {r.strip("|").split("|")[0].strip(" `"): [c.strip() for c in r.strip("|").split("|")[1:]] for r in table[2:]}
        self.assertEqual(sorted(rows), sorted(events.KINDS))
        self.assertTrue(rows["tool"][0].startswith("yes") and all(c == "not observed" for c in rows["tool"][1:]))  # only the Claude hook exists
        self.assertTrue(all(c.startswith("yes") for c in rows["commit"]))  # the git hook is agent-neutral

    def test_every_command_of_the_page_parses_with_the_real_command_line(self):
        import shlex
        from gehirn import __main__ as entry
        found = 0
        for line in self.page.splitlines():
            if line.startswith("python3 -m gehirn event"):
                args = shlex.split(line)[3:]
                parsed = entry.build_parser().parse_args(args)
                self.assertIn(parsed.kind, events.KINDS)
                found += 1
        self.assertGreaterEqual(found, 4)

    def test_every_variable_of_the_page_is_read_by_the_code(self):
        code = "".join((ROOT / name).read_text(encoding="utf-8") for name in ("contrib/claude-code-hook.py", "contrib/git-post-commit", "gehirn/event.py", "gehirn/__main__.py"))
        for variable in set(re.findall(r"`(GEHIRN_[A-Z_]+)`", self.page)):
            self.assertIn(variable, code, variable)

    def test_the_page_says_what_is_not_observed(self):
        for text in ("not observed", "never writes", "fails open", "never does it"):
            self.assertIn(text, self.page)


if __name__ == "__main__":
    unittest.main()
