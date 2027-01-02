#!/usr/bin/python3
"""Packet al2b-linux-wall: the bubblewrap wall's parts that hold where no namespace can be made.

Run as `python3 tests/test_al2b_argv.py [Class]`, on any platform. BwrapArgvTest reads the argv
`wall.wrap` returns with the backend forced to "bwrap", and never runs it; TrialTest gives the
backend's trial a stand-in bwrap; WalledShTest runs walled.sh under /bin/sh with stand-in paths;
LauncherTest runs the probe's launcher with the wall forced to pass the argv through, on al2's
fake CLI against the loopback stub. The real wall's tests are tests/test_al2b_linux.py's.

No test starts tests/fake-claude, the real claude, sops or bwrap: every fake is al2's or written
here, in a temp folder. Every key is made up; the stub binds loopback.
"""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al2_wall as al2  # noqa: E402  (its fakes, its builders, its temp home)
from _timing import scaled  # noqa: E402

REPO = al2.REPO
LIB = os.path.join(REPO, "plugin", "lib")
APILANE = os.path.join(LIB, "apilane")
wall = al2.load("wall")
probe = al2.load("probe")
TOP = wall._bwrap_top   # the root's scan, before a test stands in for it

THREE = ("--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try")
ARITY = {"--die-with-parent": 0, "--new-session": 0, "--unshare-pid": 0, "--unshare-net": 0,
         "--unshare-ipc": 0, "--unshare-uts": 0, "--unshare-cgroup-try": 0,
         "--ro-bind": 2, "--bind": 2, "--tmpfs": 1, "--dev": 1, "--proc": 1}


def ops(cmd):
    """The bwrap argv as (option, args) pairs up to `--`, and the command after it."""
    out, i = [], 1
    while cmd[i] != "--":
        name = cmd[i]
        if name not in ARITY:
            raise AssertionError("an option this wall does not use: %r" % name)
        out.append((name, tuple(cmd[i + 1:i + 1 + ARITY[name]])))
        i += 1 + ARITY[name]
    return out, cmd[i + 1:]


def within(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def mounts(pairs):
    """Each mount op's destination, in order: (kind, dest)."""
    kinds = {"--ro-bind": "ro", "--bind": "rw", "--tmpfs": "empty", "--dev": "dev", "--proc": "proc"}
    return [(kinds[n], a[-1]) for n, a in pairs if n in kinds]


class ArgvCase(unittest.TestCase):
    """The argv `wall.wrap` returns with the backend forced to "bwrap", over a temp home."""

    def setUp(self):
        self.home = al2.Home(self)
        self.fake = self.home.write("tools/fake", "#!/bin/sh\nexec \"$@\"\n", 0o755)
        patches = [mock.patch.object(wall, "backend", lambda: "bwrap"),
                   mock.patch.object(wall, "_BWRAP_EMPTY_IF", ()),
                   # the root's own folders and the resolver are the machine's: none here but
                   # where a test names them
                   mock.patch.object(wall, "_bwrap_top", lambda: []),
                   mock.patch.object(wall, "_RESOLV", self.home.path("no-resolv.conf")),
                   # the trust files and `/nix` are the machine's too: none here but where a test
                   # names them (`create`, so the round-one wall reads red on the asserts alone)
                   mock.patch.object(wall, "_BWRAP_TLS", (), create=True),
                   mock.patch.object(wall, "_BWRAP_NIX", self.home.path("no-nix"), create=True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def scratch(self, prefix):
        """A made-up folder outside the home, by its real path, removed at the test's end."""
        d = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def wrap(self, argv=("/bin/cat", "x"), read=(), write=(), net="all"):
        return wall.wrap([self.fake] + list(argv), read=list(read), write=list(write), net=net,
                         home=self.home.root)


class BwrapArgvTest(ArgvCase):

    def test_the_wrapper_its_flags_and_the_command(self):
        cmd = self.wrap(["/bin/echo", "a b", "it's"])
        self.assertEqual(cmd[0], "/usr/bin/bwrap")
        pairs, rest = ops(cmd)
        self.assertEqual(rest, [self.fake, "/bin/echo", "a b", "it's"])
        names = [n for n, _ in pairs]
        for flag in ("--die-with-parent", "--new-session", "--unshare-pid") + THREE:
            self.assertEqual(names.count(flag), 1, flag)
        self.assertNotIn("--unshare-net", names)
        self.assertEqual(pairs[names.index("--ro-bind")], ("--ro-bind", ("/", "/")))
        m = mounts(pairs)
        self.assertEqual(m[:3], [("ro", "/"), ("dev", "/dev"), ("proc", "/proc")])

    def test_loopback_alone_unshares_the_network(self):
        pairs, _ = ops(self.wrap(net="loopback"))
        self.assertEqual([n for n, _ in pairs].count("--unshare-net"), 1)
        pairs, _ = ops(self.wrap(net="none"))     # al21 R1: none is the loopback namespace
        self.assertEqual([n for n, _ in pairs].count("--unshare-net"), 1)
        with self.assertRaises(ValueError):
            self.wrap(net="other")

    def test_the_home_and_temp_folders_are_emptied_before_any_bind_inside(self):
        job = self.home.mkdir("work", "job")
        run = os.path.realpath(tempfile.mkdtemp(prefix="al2b-run-"))
        self.addCleanup(shutil.rmtree, run, True)
        m = mounts(ops(self.wrap(read=[job], write=[run]))[0])
        empty = [d for k, d in m if k == "empty"]
        for folder in (self.home.root, os.path.realpath("/tmp"), os.path.realpath("/var"),
                       os.path.realpath("/var/tmp")):
            self.assertIn(folder, empty)
            at = m.index(("empty", folder))
            later = [d for k, d in m[:at] if k in ("ro", "rw") and d != "/" and within(d, folder)]
            self.assertEqual(later, [], "bound inside %s before it was emptied" % folder)

    def test_read_write_and_the_cli_folder_are_bound_as_asked(self):
        job = self.home.mkdir("work", "job with 'quote")
        out = self.home.mkdir("out")
        link = self.home.path("job-link")
        os.symlink(job, link)
        pairs, _ = ops(self.wrap(read=[link], write=[out]))
        self.assertIn(("--ro-bind", (job, job)), pairs)
        self.assertIn(("--bind", (out, out)), pairs)
        tools = os.path.dirname(self.fake)
        self.assertIn(("--ro-bind", (tools, tools)), pairs)
        self.assertNotIn(("--bind", (job, job)), pairs)
        with self.assertRaises(ValueError):
            wall.wrap([link], read=[], write=[], net="all", home=self.home.root)

    def test_the_deeper_mount_comes_later(self):
        outer = self.home.mkdir("work")
        inner = self.home.mkdir("work", "out")
        hidden = self.home.mkdir("work", "cache")
        with mock.patch.object(wall, "_BWRAP_EMPTY_IF", (hidden, self.home.path("absent"))):
            m = mounts(ops(self.wrap(read=[outer], write=[inner]))[0])
        self.assertLess(m.index(("ro", outer)), m.index(("rw", inner)))
        self.assertLess(m.index(("ro", outer)), m.index(("empty", hidden)))
        self.assertNotIn(("empty", self.home.path("absent")), m)

    def test_the_secret_roots_are_covered_last(self):
        self.home.write(".config/sops/age/keys.txt", "made-up\n", 0o600)
        self.home.write(".config/gh", "made-up\n")
        self.home.mkdir(".ssh")
        self.home.mkdir(".local", "share", "keyrings")
        outside = os.path.realpath(tempfile.mkdtemp(prefix="al2b-out-"))
        self.addCleanup(shutil.rmtree, outside, True)
        real = os.path.join(outside, "real-secrets")
        os.makedirs(real)
        link = self.home.path(".config", "agentik", "agents", "secrets")
        os.makedirs(os.path.dirname(link))
        os.symlink(real, link)
        config, share = self.home.path(".config"), self.home.path(".local", "share")
        pairs, _ = ops(self.wrap(read=[config, share, outside]))
        binds = [i for i, (n, a) in enumerate(pairs)
                 if n in ("--ro-bind", "--bind") and a[0] == a[1] and a[1] != "/"]
        covers = pairs[max(binds) + 1:]
        sops = self.home.path(".config", "sops")
        ring = self.home.path(".local", "share", "keyrings")
        gh = self.home.path(".config", "gh")
        for cover in (("--tmpfs", (sops,)), ("--tmpfs", (ring,)), ("--tmpfs", (real,)),
                      ("--ro-bind", ("/dev/null", gh))):
            self.assertIn(cover, covers)
        for n, a in covers:
            self.assertTrue(n == "--tmpfs" or a[0] == "/dev/null", (n, a))
        dests = [d for _, d in mounts(pairs)]
        self.assertNotIn(self.home.path(".ssh"), dests)   # hidden by the empty home already
        self.assertNotIn(link, dests)                      # covered by its real path

    def test_the_three_namespaces_under_both_nets(self):
        for net in ("all", "loopback"):
            names = [n for n, _ in ops(self.wrap(net=net))[0]]
            for flag in THREE:
                self.assertEqual(names.count(flag), 1, (net, flag))

    def test_run_is_emptied_whole_before_any_bind_inside(self):
        m = mounts(ops(self.wrap(net="loopback"))[0])
        self.assertIn(("empty", "/run"), m)
        self.assertGreater(m.index(("empty", "/run")), m.index(("ro", "/")))
        self.assertEqual([d for k, d in m if d != "/run" and within(d, "/run")], [], m)

    def test_the_resolver_is_bound_back_under_all_alone(self):
        run = os.path.realpath(tempfile.mkdtemp(prefix="al2b-run-"))
        self.addCleanup(shutil.rmtree, run, True)
        res = os.path.join(run, "systemd", "resolve")
        os.makedirs(res)
        with open(os.path.join(res, "stub-resolv.conf"), "w") as fh:
            fh.write("nameserver 127.0.0.53\n")
        link = self.home.path("resolv.conf")
        os.symlink(os.path.join(res, "stub-resolv.conf"), link)
        with mock.patch.object(wall, "_BWRAP_RUN", run), mock.patch.object(wall, "_RESOLV", link):
            m_all = mounts(ops(self.wrap(net="all"))[0])
            m_lo = mounts(ops(self.wrap(net="loopback"))[0])
        self.assertLess(m_all.index(("empty", run)), m_all.index(("ro", res)))
        self.assertIn(("empty", run), m_lo)
        self.assertNotIn(("ro", res), m_lo)
        self.assertEqual([d for k, d in m_lo if d != run and within(d, run)], [])
        # a resolv.conf that is a file of its own, or points outside the runtime folder: no bind
        plain = self.home.write("plain-resolv.conf", "nameserver 192.0.2.1\n")
        other = self.home.mkdir("elsewhere")
        out = self.home.path("out-resolv.conf")
        os.symlink(self.home.write("elsewhere/r.conf", "x\n"), out)
        var = self.scratch("al2b-var-")   # this Mac's temp home lies under its real /var
        for conf in (plain, out):
            with mock.patch.object(wall, "_BWRAP_RUN", run), mock.patch.object(wall, "_RESOLV", conf), \
                    mock.patch.object(wall, "_BWRAP_VAR", var, create=True):
                m = mounts(ops(self.wrap(net="all"))[0])
            self.assertNotIn(("ro", res), m, conf)
            self.assertNotIn(("ro", other), m, conf)

    def test_the_resolver_in_a_folder_emptied_whole_is_the_file_alone(self):
        # review 1's F2: a resolv.conf directly in `/run` (or `/var`) brought the whole folder
        # back; there the bind is that one file, and a deeper folder is bound as before
        run, var = self.scratch("al2b-run-"), self.scratch("al2b-var-")
        os.makedirs(os.path.join(run, "NetworkManager"))
        cases = {"run-top": (os.path.join(run, "resolv.conf"), "file"),
                 "var-top": (os.path.join(var, "resolv.conf"), "file"),
                 "run-deeper": (os.path.join(run, "NetworkManager", "resolv.conf"), "folder")}
        for name, (target, kind) in sorted(cases.items()):
            with self.subTest(case=name):
                with open(target, "w") as fh:
                    fh.write("nameserver 192.0.2.53\n")
                link = self.home.path("resolv-%s.conf" % name)
                os.symlink(target, link)
                with mock.patch.object(wall, "_BWRAP_RUN", run), \
                        mock.patch.object(wall, "_RESOLV", link), \
                        mock.patch.object(wall, "_BWRAP_VAR", var, create=True):
                    cmd = self.wrap(net="all")
                    lo = mounts(ops(self.wrap(net="loopback"))[0])
                pairs, _ = ops(cmd)
                m = mounts(pairs)
                for whole in (run, var):
                    self.assertNotIn(("--ro-bind", (whole, whole)), pairs)
                    self.assertIn(("empty", whole), m)
                back = target if kind == "file" else os.path.dirname(target)
                self.assertIn(("ro", back), m)
                self.assertLess(m.index(("empty", os.path.dirname(back))), m.index(("ro", back)))
                inside = [(k, d) for k, d in m if k in ("ro", "rw")
                          and (within(d, run) or within(d, var))]
                self.assertEqual(inside, [("ro", back)], m)
                self.assertNotIn(("ro", back), lo)

    def test_var_is_emptied_whole_and_nothing_bound_inside_where_none_is_shown(self):
        # review 1's F1: a socket file under `/var` (lxd's, sssd's, a real `/var/run`) was
        # reachable under loopback, since a read-only bind does not stop a connect
        self.assertNotIn("var", wall._BWRAP_KEEP)
        m = mounts(ops(self.wrap(net="loopback"))[0])
        real = os.path.realpath("/var")
        self.assertIn(("empty", real), m)
        self.assertGreater(m.index(("empty", real)), m.index(("ro", "/")))
        var = self.scratch("al2b-var-")
        for d in ("lib/lxd", "snap/lxd/common/lxd", "crash", "tmp"):
            os.makedirs(os.path.join(var, d))
        with mock.patch.object(wall, "_BWRAP_VAR", var, create=True):
            m = mounts(ops(self.wrap(net="loopback"))[0])
        self.assertIn(("empty", var), m)
        inside = [(k, d) for k, d in m if d != var and within(d, var)]
        self.assertEqual(inside, [("empty", os.path.join(var, "tmp"))], m)

    def test_a_trust_file_linked_from_etc_ssl_into_var_comes_back_alone(self):
        var, etc = self.scratch("al2b-var-"), self.scratch("al2b-etc-")
        pem = os.path.join(var, "lib", "ca-certificates", "pem")
        os.makedirs(pem)
        os.makedirs(os.path.join(var, "lib", "lxd"))
        usr = self.home.write("usr-share/ca.crt", "made-up\n")
        certs, bundle, plain, other = (os.path.join(etc, n) for n in
                                       ("certs", "ca-bundle.pem", "cert.pem", "out.crt"))
        os.symlink(pem, certs)                                   # a folder linked into /var
        with open(os.path.join(var, "lib", "ca-certificates", "ca-bundle.pem"), "w") as fh:
            fh.write("made-up\n")
        os.symlink(os.path.join(var, "lib", "ca-certificates", "ca-bundle.pem"), bundle)
        with open(plain, "w") as fh:                              # a file of its own
            fh.write("made-up\n")
        os.symlink(usr, other)                                   # a link out of /var
        tls = (certs, bundle, plain, other, os.path.join(etc, "absent.pem"))
        with mock.patch.object(wall, "_BWRAP_VAR", var, create=True), \
                mock.patch.object(wall, "_BWRAP_TLS", tls, create=True):
            m = mounts(ops(self.wrap(net="loopback"))[0])
        inside = sorted(d for k, d in m if k == "ro" and within(d, var))
        self.assertEqual(inside, sorted([pem, os.path.join(var, "lib", "ca-certificates",
                                                           "ca-bundle.pem")]), m)
        for d in inside:
            self.assertLess(m.index(("empty", var)), m.index(("ro", d)))
        self.assertNotIn(("ro", plain), m)
        self.assertNotIn(("ro", usr), m)

    def test_nix_is_emptied_but_its_store_and_snap_stays(self):
        self.assertNotIn("nix", wall._BWRAP_KEEP)
        self.assertIn("snap", wall._BWRAP_KEEP)
        nix = self.scratch("al2b-nix-")
        store = os.path.join(nix, "store")
        os.makedirs(store)
        os.makedirs(os.path.join(nix, "var", "nix", "daemon-socket"))
        with mock.patch.object(wall, "_BWRAP_NIX", nix, create=True):
            m = mounts(ops(self.wrap(net="loopback"))[0])
        self.assertIn(("empty", nix), m)
        self.assertIn(("ro", store), m)
        self.assertLess(m.index(("empty", nix)), m.index(("ro", store)))
        self.assertEqual([(k, d) for k, d in m if d != nix and within(d, nix)], [("ro", store)])
        # no `/nix` on the machine: nothing mounted at it
        absent = os.path.join(nix, "absent")
        with mock.patch.object(wall, "_BWRAP_NIX", absent, create=True):
            m = mounts(ops(self.wrap(net="loopback"))[0])
        self.assertEqual([d for _, d in m if within(d, absent)], [])

    def test_the_roots_own_folders_are_emptied(self):
        top = TOP
        self.assertEqual(top(["made-up-data", "usr", "etc", "opt", "snap", "nix", "var", "sys",
                              "dev", "proc", "bin", "lib", "lib64", "srv", "boot", "root",
                              "home", "tmp", "run", "mnt"]),
                         ["/boot", "/home", "/made-up-data", "/mnt", "/nix", "/root", "/run",
                          "/srv", "/tmp", "/var"])
        for path in top():   # this machine's own listing: real folders, never a link, off the list
            self.assertTrue(os.path.isdir(path) and not os.path.islink(path), path)
            self.assertNotIn(os.path.basename(path), wall._BWRAP_KEEP)
        with mock.patch.object(wall, "_bwrap_top", lambda: top(["made-up-data", "usr"])):
            m = mounts(ops(self.wrap())[0])
        self.assertIn(("empty", "/made-up-data"), m)
        self.assertNotIn(("empty", "/usr"), m)
        # what is bound inside an emptied folder of the root comes back after it
        outer = os.path.realpath(tempfile.mkdtemp(prefix="al2b-top-"))
        self.addCleanup(shutil.rmtree, outer, True)
        job = os.path.join(outer, "job")
        os.makedirs(job)
        with mock.patch.object(wall, "_bwrap_top", lambda: [outer]):
            m = mounts(ops(self.wrap(read=[job]))[0])
        self.assertLess(m.index(("empty", outer)), m.index(("ro", job)))

    def test_no_backend_still_raises(self):
        with mock.patch.object(wall, "backend", lambda: None):
            with self.assertRaises(wall.WallError) as cm:
                self.wrap()
        self.assertEqual(str(cm.exception), "wall.platform")


STAND_IN = "#!/bin/sh\nprintf '%%s\\n' \"$@\" >> '%(log)s'\n%(body)s\n"


class HoldTest(ArgvCase):
    """Row s2-sandbox-parent-rename, slice (a): each folder above a worktree that lies inside a
    `write` folder is a mount of its own, since Linux refuses the move of a mount point alone; and
    no such bind opens a folder that was covered, emptied or read-only without it."""

    def setUp(self):
        super().setUp()
        self.w = self.home.mkdir("wt")
        self.tree = self.home.mkdir("wt", "a", "b", "tree")
        self.home.write("wt/a/b/tree/.git", "gitdir: /made/up\n")
        self.a, self.b = self.home.path("wt", "a"), self.home.path("wt", "a", "b")
        self.git = os.path.join(self.tree, ".git")

    def both(self, **kw):
        """The mounts with the held folders, and the mounts where there are none to hold."""
        with mock.patch.object(wall, "_held_folders", lambda writes: []):
            bare = mounts(ops(self.wrap(**kw))[0])
        return mounts(ops(self.wrap(**kw))[0]), bare

    def kind(self, got, path):
        """What `path` lies on once every mount is made: the last one over it."""
        return [k for k, d in got if within(path, d)][-1]

    def assertNoneOpened(self, got, bare):
        """Each folder and file of the home is on the same kind of mount with the holds."""
        seen = 0
        for top, folders, files in os.walk(self.home.root):
            for p in [os.path.join(top, n) for n in folders + files]:
                self.assertEqual(self.kind(got, p), self.kind(bare, p), p)
                seen += 1
        self.assertGreater(seen, 5)

    # item 1: the binds
    def test_each_folder_between_is_bound_on_itself_the_shallower_first(self):
        for write in ([self.tree, self.w], [self.w, self.tree]):
            got, bare = self.both(write=write)
            at = got.index(("rw", self.w))
            self.assertEqual(got[at:at + 5], [("rw", self.w), ("rw", self.a), ("rw", self.b),
                                              ("rw", self.tree), ("ro", self.git)])
            self.assertEqual([m for m in got if m not in (("rw", self.a), ("rw", self.b))], bare)
            self.assertNoneOpened(got, bare)

    def test_both_systems_hold_the_same_folders(self):
        write = [self.w, self.tree, self.home.mkdir("run")]
        got, _ = self.both(write=write)
        held = wall._held_folders(write)
        self.assertEqual(sorted(held), [self.w, self.a, self.b, self.tree])
        for folder in held:
            self.assertEqual(got.count(("rw", folder)), 1, folder)

    def test_a_folder_that_is_a_mount_already_gets_no_second_one(self):
        got, bare = self.both(write=[self.w, self.a, self.tree])
        self.assertEqual([d for _, d in got].count(self.a), 1)
        self.assertEqual([m for m in got if m != ("rw", self.b)], bare)

    def test_the_lanes_own_lists_get_no_new_bind(self):
        run, check = self.home.mkdir("run"), self.home.mkdir("run", "check")
        stub = self.home.mkdir("stub")
        for write in ([run], [run, self.tree], [self.tree, check], [run, self.tree, stub]):
            got, bare = self.both(read=[self.home.path("wt")], write=write)
            self.assertEqual(got, bare)

    # item 2: no folder becomes writable by it
    def test_a_folder_between_inside_a_read_folder_stays_read_only(self):
        for read in (self.a, self.b):       # above a folder between, and at one
            got, bare = self.both(read=[read], write=[self.w, self.tree])
            self.assertEqual(self.kind(got, self.b), "ro")
            self.assertNotIn(("rw", self.b), got)
            self.assertNoneOpened(got, bare)

    def test_a_folder_between_inside_an_emptied_folder_stays_empty(self):
        self.home.write("wt/a/b/hidden.txt", "made-up\n")
        for emptied in (self.a, self.b):
            with mock.patch.object(wall, "_BWRAP_EMPTY_IF", (emptied,)):
                got, bare = self.both(write=[self.w, self.tree])
            self.assertEqual(self.kind(got, os.path.join(self.b, "hidden.txt")), "empty")
            self.assertNotIn(("rw", self.b), got)
            self.assertNoneOpened(got, bare)

    def test_a_folder_between_inside_a_git_folder_stays_read_only(self):
        top = self.home.mkdir("repo")
        self.home.mkdir("repo", ".git", "x", "tree", ".git")
        got, bare = self.both(write=[top, os.path.join(top, ".git", "x", "tree")])
        self.assertEqual(self.kind(got, os.path.join(top, ".git", "x")), "ro")
        self.assertEqual(got, bare)

    def test_a_secret_root_beside_the_worktree_stays_covered(self):
        self.home.mkdir(".config", "sops")
        self.home.write(".config/x/tree/.git", "gitdir: /made/up\n")
        config, x = self.home.path(".config"), self.home.path(".config", "x")
        got, bare = self.both(write=[config, os.path.join(x, "tree")])
        self.assertIn(("rw", x), got)
        self.assertEqual(self.kind(got, self.home.path(".config", "sops")), "empty")
        self.assertNoneOpened(got, bare)

    # item 3: the state folders, covered and then opened again
    def state(self, *names):
        folder = self.home.mkdir(".local", "state", "agentik-agents", *names)
        self.home.write(".local/state/agentik-agents/other/file.txt", "made-up\n")
        return folder

    def test_a_folder_between_inside_a_state_folder_is_held_after_the_cover(self):
        tree = self.state("runs", "a", "tree")
        self.home.write(".local/state/agentik-agents/runs/a/tree/.git", "gitdir: /made/up\n")
        between = os.path.dirname(tree)
        runs = os.path.dirname(between)
        cover = os.path.dirname(runs)
        got, bare = self.both(read=[self.home.root], write=[tree, runs])
        at = len(got) - got[::-1].index(("empty", cover))
        self.assertEqual(got[at:at + 4], [("rw", runs), ("rw", between), ("rw", tree),
                                          ("ro", os.path.join(tree, ".git"))])
        self.assertNoneOpened(got, bare)

    def test_a_folder_the_cover_hides_is_not_opened_by_a_hold(self):
        # the `write` folder is above the state folder: between the cover and the worktree
        # nothing was handed, so what lies there stays covered
        tree = self.state("a", "tree")
        self.home.write(".local/state/agentik-agents/a/tree/.git", "gitdir: /made/up\n")
        self.home.write(".local/state/agentik-agents/a/hidden.txt", "made-up\n")
        between = os.path.dirname(tree)
        got, bare = self.both(write=[self.home.path(".local"), tree])
        self.assertEqual(self.kind(got, os.path.join(between, "hidden.txt")), "empty")
        self.assertEqual(self.kind(got, tree), "rw")
        self.assertNoneOpened(got, bare)

    # a `write` folder's `.git` that is a link: bwrap lands the read-only bind at the link's end
    # (review 6, F1), so each mount is read here where it lands
    def landed(self, **kw):
        """`both`, each destination taken where the mount lands: a link on a folder that is no
        longer empty when the mount is made is followed to its end."""
        out = []
        for got in self.both(**kw):
            seen = []
            for kind, dest in got:
                if os.path.islink(dest) and seen and self.kind(seen, os.path.dirname(dest)) != "empty":
                    dest = os.path.realpath(dest)
                seen.append((kind, dest))
            out.append(seen)
        return out

    def test_a_git_link_into_a_folder_between_stays_read_only(self):
        gitdir = self.home.mkdir("wt", "a", "b", "gitdir")
        self.home.write("wt/a/b/gitdir/config", "made-up\n")
        for target in ("a/b/gitdir", gitdir):           # relative, and absolute
            with self.subTest(target=target):
                os.symlink(target, os.path.join(self.w, ".git"))
                got, bare = self.landed(write=[self.w, self.tree])
                os.unlink(os.path.join(self.w, ".git"))
                self.assertEqual(self.kind(got, os.path.join(gitdir, "config")), "ro")
                self.assertEqual(self.kind(got, self.b), "rw")
                self.assertIn(("rw", self.b), got)
                self.assertNoneOpened(got, bare)

    def test_a_git_link_to_a_folder_above_a_folder_between_keeps_it_read_only(self):
        os.symlink("a", os.path.join(self.w, ".git"))
        got, bare = self.landed(write=[self.w, self.tree])
        self.assertEqual(self.kind(got, self.a), "ro")
        self.assertEqual(self.kind(got, self.b), "ro")
        self.assertEqual(self.kind(got, self.tree), "rw")
        self.assertNoneOpened(got, bare)

    def test_a_git_link_whose_end_lies_outside_every_write_folder(self):
        self.home.write("repo/gitdir/config", "made-up\n")
        os.symlink("../repo/gitdir", os.path.join(self.w, ".git"))
        for read in ([], [self.home.path("repo")]):
            got, bare = self.landed(read=read, write=[self.w, self.tree])
            self.assertEqual(self.kind(got, self.home.path("repo", "gitdir", "config")), "ro")
            self.assertIn(("rw", self.b), got)
            self.assertNoneOpened(got, bare)

    def test_a_git_link_whose_end_is_shallower_than_its_folder(self):
        # the end lies in another `write` folder, above the one the link is in
        self.home.write("x/g/config", "made-up\n")
        deep = self.home.mkdir("y", "z", "w")
        os.symlink("../../../x/g", os.path.join(deep, ".git"))
        got, bare = self.landed(write=[self.home.path("x"), deep])
        self.assertEqual(self.kind(got, self.home.path("x", "g", "config")), "ro")
        self.assertEqual(got, bare)


class TrialTest(unittest.TestCase):

    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp(prefix="al2b-trial-"))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.log = os.path.join(self.t, "log")
        patches = [mock.patch.object(wall, "_TRIED", {}),
                   mock.patch.object(wall, "_TRIAL_TIMEOUT", 2)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def stand_in(self, body, mode=0o755):
        path = os.path.join(self.t, "bwrap-%d" % len(os.listdir(self.t)))
        with open(path, "w") as handle:
            handle.write(STAND_IN % {"log": self.log, "body": body})
        os.chmod(path, mode)
        return path

    def ready(self, path):
        with mock.patch.object(wall, "_BWRAP", path):
            return wall._bwrap_ready()

    def test_absent_not_executable_failing_hanging(self):
        self.assertFalse(self.ready(os.path.join(self.t, "nowhere")))
        self.assertFalse(self.ready(self.stand_in("exit 0", 0o644)))
        self.assertFalse(self.ready(self.t))
        self.assertFalse(self.ready(self.stand_in("exit 1")))
        self.assertFalse(self.ready(self.stand_in("exec sleep 30")))

    def test_passing_and_what_it_was_asked(self):
        path = self.stand_in("exit 0")
        self.assertTrue(self.ready(path))
        with open(self.log) as handle:
            asked = handle.read().splitlines()
        for flag in ("--unshare-net", "--unshare-pid", "--die-with-parent", "--new-session") + THREE:
            self.assertIn(flag, asked)
        at = asked.index("--ro-bind")
        self.assertEqual(asked[at:at + 3], ["--ro-bind", "/", "/"])
        self.assertEqual(asked[-2:], ["--", "/bin/true"])

    def test_the_trial_runs_once_and_backend_names_it_on_linux_alone(self):
        path = self.stand_in("exit 0")
        with mock.patch.object(wall, "_BWRAP", path):
            with mock.patch.object(wall.sys, "platform", "linux"):
                self.assertEqual(wall.backend(), "bwrap")
                self.assertEqual(wall.backend(), "bwrap")
                cmd = wall.wrap([os.path.realpath("/bin/sh")], read=[], write=[], net="all",
                                home=self.t)
            with mock.patch.object(wall.sys, "platform", "freebsd"):
                self.assertIsNone(wall.backend())
        self.assertEqual(cmd[0], path)
        with open(self.log) as handle:
            self.assertEqual(handle.read().splitlines().count("/bin/true"), 1)
        failing = self.stand_in("exit 1")
        with mock.patch.object(wall, "_BWRAP", failing), \
                mock.patch.object(wall.sys, "platform", "linux"):
            self.assertIsNone(wall.backend())


class WalledShTest(unittest.TestCase):

    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp(prefix="al2b-sh-"))
        self.addCleanup(shutil.rmtree, self.t, True)

    def sh(self, script, *args, env=None):
        return subprocess.run(["/bin/sh", "-c", script, "sh", APILANE] + list(args),
                              env=env or {"PATH": "/usr/bin:/bin"}, capture_output=True,
                              text=True, stdin=subprocess.DEVNULL, timeout=scaled(10))

    def walled(self, sandbox_exec, bwrap):
        run = self.sh('. "$1/walled.sh"; apilane_sandbox_exec=$2; apilane_bwrap=$3; '
                      'apilane_walled', sandbox_exec, bwrap)
        return run.returncode == 0

    def file(self, name, mode):
        path = os.path.join(self.t, name)
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\n")
        os.chmod(path, mode)
        return path

    def test_either_file_executable_is_true(self):
        none = os.path.join(self.t, "nowhere")
        exe, plain = self.file("exe", 0o755), self.file("plain", 0o644)
        self.assertFalse(self.walled(none, none))
        self.assertTrue(self.walled(none, exe))
        self.assertTrue(self.walled(exe, none))
        self.assertFalse(self.walled(none, plain))
        self.assertFalse(self.walled(plain, self.t))

    def test_the_fixed_paths_win_over_the_environment(self):
        run = self.sh('. "$1/walled.sh"; printf "%s\\n" "$apilane_sandbox_exec" "$apilane_bwrap"',
                      env={"PATH": "/usr/bin:/bin", "apilane_bwrap": self.t,
                           "apilane_sandbox_exec": self.t})
        self.assertEqual(run.stdout.splitlines(), ["/usr/bin/sandbox-exec", "/usr/bin/bwrap"])

    def test_prefilter_sources_it(self):
        exe = self.file("exe", 0o755)
        none = os.path.join(self.t, "nowhere")
        base = 'apilane_dir=$1; . "$1/prefilter.sh"; apilane_sandbox_exec=$2; apilane_bwrap=$3; '
        self.assertEqual(self.sh(base + "apilane_walled", none, exe).returncode, 0)
        self.assertEqual(self.sh(base + "apilane_walled", none, none).returncode, 1)
        self.assertEqual(self.sh("sh -n \"$1/walled.sh\"").returncode, 0)

    def test_it_agrees_with_the_backend_here(self):
        run = self.sh('apilane_dir=$1; . "$1/prefilter.sh"; apilane_walled')
        self.assertEqual(run.returncode == 0, wall.backend() is not None)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


STDIN_CLI = r'''#!%(py)s
import json, os, sys
with open(%(record)r, "w") as handle:
    json.dump({"argv": sys.argv, "env": dict(os.environ), "stdin": sys.stdin.read()}, handle)
sys.exit(7)
'''


class LauncherTest(unittest.TestCase):

    def setUp(self):
        self.home = al2.Home(self)
        self.roots = self.home.roots()

    def cli(self, mode="good", record=None):
        return self.home.write("tools/claude-" + mode, al2.FAKE_CLI % {
            "py": al2.FAKE_PY, "mode": mode, "record": record, "version": al2.VERSION}, 0o755)

    def launch(self, cli_argv, reads, out, env, stdin=""):
        cmd = [al2.load("fs").launch_python(), "-I", "-c", probe._LAUNCH, LIB, out, ",".join(env)] \
            + reads + ["--"] + cli_argv
        return subprocess.run(cmd, env=env, input=stdin, capture_output=True, text=True,
                              timeout=scaled(60), cwd=self.home.root)

    def test_the_stub_first_the_cli_unchanged_and_its_exit(self):
        record = self.home.path("stdin.json")
        cli = self.home.write("tools/stdin-cli", STDIN_CLI % {"py": al2.FAKE_PY,
                                                              "record": record}, 0o755)
        out = self.home.path("requests.json")
        # LANG set, so the fake's own interpreter coerces no locale into its environment
        env = {"PATH": "/usr/bin:/bin", "HOME": self.home.root, "LANG": "en_US.UTF-8",
               "ANTHROPIC_API_KEY": "made-up-1",
               "ANTHROPIC_BASE_URL": "http://127.0.0.1:%d" % free_port()}
        run = self.launch([cli, "-p", "a b"], ["/x/one"], out, env, stdin="the prompt")
        self.assertEqual(run.returncode, 7, run.stderr)
        with open(record) as handle:
            seen = json.load(handle)
        self.assertEqual(seen["argv"], [cli, "-p", "a b"])
        self.assertEqual({k: v for k, v in seen["env"].items() if k not in al2.MACOS_ADDS}, env)
        self.assertEqual(seen["stdin"], "the prompt")
        with open(out) as handle:
            self.assertEqual(json.load(handle), [])

        good = self.cli("good")
        job = self.home.mkdir("job")
        notes = self.home.write("job/notes.txt", "launch-notes-text\n")
        run = self.launch([good, "--add-dir", job], [notes], out, env)
        self.assertEqual(run.returncode, 0, run.stderr)
        with open(out) as handle:
            reqs = json.load(handle)
        self.assertEqual([r["turn"] for r in reqs], [0, 1])
        self.assertIn("launch-notes-text", reqs[1]["body"])
        self.assertEqual(reqs[0]["credentials"]["x-api-key"], "made-up-1")

    def test_a_cli_that_cannot_start_is_127(self):
        out = self.home.path("requests.json")
        env = {"PATH": "/usr/bin:/bin", "ANTHROPIC_BASE_URL": "http://127.0.0.1:%d" % free_port()}
        run = self.launch([self.home.path("nowhere")], [], out, env)
        self.assertEqual(run.returncode, 127, run.stderr)
        with open(out) as handle:
            self.assertEqual(json.load(handle), [])

    def test_the_probe_wraps_the_launcher_and_runs_the_builders_unchanged(self):
        rec_dir = self.home.mkdir("rec")
        claude = self.cli("good", record=rec_dir)
        calls = []

        def b_argv(shard, **kw):
            out = al2.build_argv(shard, **kw)
            calls.append(("argv", kw, out))
            return out

        def b_env(**kw):
            out = al2.build_env(**kw)
            calls.append(("env", kw, out))
            return out

        def passing(argv, **kw):
            calls.append(("wrap", kw, list(argv)))
            return list(argv)

        rec = probe.run(claude=claude, roots=self.roots, build_argv=b_argv, build_env=b_env,
                        wrap=passing, inside=True)
        self.assertEqual({c["name"]: c["ok"] for c in rec["checks"]},
                         dict.fromkeys(al2.CHECKS, True), rec)
        (seen,) = [json.loads(Path(rec_dir, n).read_bytes()) for n in os.listdir(rec_dir)]
        got = {kind: (kw, out) for kind, kw, out in calls}
        argv_kw, argv_out = got["argv"]
        env_kw, env_out = got["env"]
        wrap_kw, wrapped = got["wrap"]
        self.assertEqual(seen["argv"], argv_out)
        self.assertEqual({k: v for k, v in seen["env"].items() if k not in al2.MACOS_ADDS}, env_out)
        job, run_dir = argv_kw["dirs"][0], argv_kw["run_dir"]
        self.assertEqual(wrap_kw["net"], "loopback")
        self.assertEqual(wrap_kw["home"], self.roots.home)
        self.assertEqual(wrap_kw["read"][:3], [job, os.path.realpath(LIB),
                                               os.path.dirname(os.path.realpath(claude))])
        self.assertEqual(wrap_kw["write"][0], run_dir)
        self.assertEqual(len(wrap_kw["write"]), 2)
        stub_dir = wrap_kw["write"][1]
        at = wrapped.index("--")
        self.assertEqual(wrapped[:5], [al2.load("fs").launch_python(), "-I", "-c", probe._LAUNCH,
                                       os.path.realpath(LIB)])
        self.assertTrue(within(wrapped[5], stub_dir), wrapped[5])
        self.assertEqual(wrapped[6], ",".join(sorted(env_out)))
        self.assertEqual(len(wrapped[7:at]), 3)
        self.assertEqual(wrapped[at + 1:], argv_out)
        self.assertTrue(env_kw["base_url"].startswith("http://127.0.0.1:"))
        self.assertFalse(env_kw["key"].startswith("sk-"))
        self.assertEqual(os.listdir(self.roots.state), ["probe.json"])

    def test_the_stub_goes_inside_only_for_the_real_bwrap_wall(self):
        def stand_in(argv, **kw):
            return list(argv)
        with mock.patch.object(wall, "backend", lambda: "bwrap"):
            self.assertTrue(probe._stub_inside(wall.wrap))
            self.assertFalse(probe._stub_inside(stand_in))
        with mock.patch.object(wall, "backend", lambda: "sandbox-exec"):
            self.assertFalse(probe._stub_inside(wall.wrap))
        with mock.patch.object(wall, "backend", lambda: None):
            self.assertFalse(probe._stub_inside(wall.wrap))


if __name__ == "__main__":
    unittest.main(verbosity=2)
