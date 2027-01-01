#!/usr/bin/env python3
"""Testes host-only do gate de dispositivo Android real (AUTO-18)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_device_gate as gate  # noqa: E402


PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png"


def completed(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout,
                           stderr=stderr)


class DeviceCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wt = Path(self.tmp.name) / "wt"
        root = self.wt / gate.ANDROID_TEST_ROOT_REL / "com" / "example"
        root.mkdir(parents=True)
        (root / "FooTest.kt").write_text("class FooTest\n", encoding="utf-8")
        (self.wt / "android").mkdir(parents=True, exist_ok=True)
        self.class_name = "com.example.FooTest"

    def test_device_commands_are_exact_no_wildcard(self):
        cmds = gate.device_commands(self.wt)
        self.assertIn("install", cmds)
        self.assertIn("observe", cmds)
        self.assertIn(f"instrumented:{self.class_name}", cmds)
        for name, cmd in cmds.items():
            self.assertNotIn("*", cmd)
            self.assertIn(str(Path(gate.__file__).resolve()), cmd)
            self.assertIn(str(self.wt.resolve()), cmd)
            if name == "install":
                self.assertIn("--profile device-install", cmd)
            elif name == "observe":
                self.assertIn("--profile device-observe", cmd)
            else:
                self.assertIn("--profile device-instrumented", cmd)
                self.assertIn(f"--class {self.class_name}", cmd)

    def test_invalid_profile_and_class_rejected(self):
        with self.assertRaises(ValueError):
            gate.device_command(self.wt, "device-release")
        with self.assertRaises(ValueError):
            gate.device_command(self.wt, "device-instrumented",
                                "com.example.Bad;rm")
        with self.assertRaises(ValueError):
            gate.device_command(self.wt, "device-observe",
                                self.class_name)

    def test_android_test_classes_lists_kotlin_and_java(self):
        (self.wt / gate.ANDROID_TEST_ROOT_REL / "com" / "example"
         / "BarTest.java").write_text("class BarTest {}\n", encoding="utf-8")
        classes = gate.android_test_classes(self.wt)
        self.assertEqual(classes, ["com.example.BarTest",
                                   "com.example.FooTest"])


class DeviceSelectionTest(unittest.TestCase):
    def test_select_serial_requires_single_authorized_device(self):
        self.assertEqual(gate.select_serial([("R58M123", "device")]),
                         "R58M123")
        with self.assertRaises(gate.DeviceGateError):
            gate.select_serial([])
        with self.assertRaises(gate.DeviceGateError):
            gate.select_serial([("a", "device"), ("b", "device")])
        with self.assertRaises(gate.DeviceGateError):
            gate.select_serial([("a", "unauthorized")])
        with self.assertRaises(gate.DeviceGateError):
            gate.select_serial([("a", "device")], requested="b")

    def test_adb_devices_parses_output(self):
        def runner(argv, **kwargs):
            return completed(stdout=("List of devices attached\n"
                                     "R58M123\tdevice\n"))
        entries = gate.adb_devices(runner=runner)
        self.assertEqual(entries, [("R58M123", "device")])

    def test_adb_devices_failure_raises(self):
        def runner(argv, **kwargs):
            return completed(returncode=1, stderr="adb exploded")
        with self.assertRaises(gate.DeviceGateError):
            gate.adb_devices(runner=runner)


class DeviceLockTest(unittest.TestCase):
    def test_lock_is_exclusive_and_released(self):
        with tempfile.TemporaryDirectory() as tmp:
            fd = gate.acquire_device_lock(tmp, timeout=0.1,
                                          poll_seconds=0.01)
            with self.assertRaises(TimeoutError):
                gate.acquire_device_lock(tmp, timeout=0.05,
                                         poll_seconds=0.01)
            gate.release_device_lock(fd)
            fd2 = gate.acquire_device_lock(tmp, timeout=0.1,
                                           poll_seconds=0.01)
            gate.release_device_lock(fd2)


class DeviceProfilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.wt = self.root / "wt"
        (self.wt / "scripts").mkdir(parents=True)
        (self.wt / "scripts" / "preflight-install.sh").write_text(
            "#!/bin/bash\nexit 0\n", encoding="utf-8")
        (self.wt / "scripts" / "safe-instrument.sh").write_text(
            "#!/bin/bash\nexit 0\n", encoding="utf-8")
        for rel in (gate.APK_REL, gate.TEST_APK_REL):
            path = self.wt / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"apk")
        root = self.wt / gate.ANDROID_TEST_ROOT_REL / "com" / "example"
        root.mkdir(parents=True)
        (root / "FooTest.kt").write_text("class FooTest\n", encoding="utf-8")
        self.results = self.root / "results"
        self.results.mkdir()

    def test_run_install_uses_preflight_and_adb_install_r_only(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append((argv, kwargs))
            if argv and argv[0] == "bash":
                return completed(stdout="preflight ok\n")
            return completed(stdout="Success\n")

        rc = gate.run_install(self.wt, "SERIAL1", self.results,
                              runner=runner)
        self.assertEqual(rc, 0)
        self.assertEqual(calls[0][0][0], "bash")
        self.assertIn("preflight-install.sh", calls[0][0][1])
        self.assertIn("--allow-debug-on-a34", calls[0][0])
        self.assertEqual(calls[0][1]["env"]["ADB_SERIAL"], "SERIAL1")
        self.assertEqual(
            calls[1][0][:6],
            ["adb", "-s", "SERIAL1", "install", "-r", "--no-streaming"])
        for argv, _ in calls:
            joined = " ".join(argv)
            self.assertNotIn("uninstall", joined)
            self.assertNotIn("pm clear", joined)
        self.assertIn("Success", (self.results / "install.txt").read_text())

    def test_run_install_refuses_on_preflight_failure(self):
        def runner(argv, **kwargs):
            return completed(returncode=65, stderr="A34 debug bloqueado")

        with self.assertRaises(gate.DeviceGateError):
            gate.run_install(self.wt, "SERIAL1", self.results,
                             runner=runner)

    def test_run_install_missing_apk_raises(self):
        (self.wt / gate.APK_REL).unlink()
        with self.assertRaises(gate.DeviceGateError):
            gate.run_install(self.wt, "SERIAL1", self.results,
                             runner=lambda *a, **k: completed())

    def test_run_observe_collects_evidence_without_mutating_app(self):
        seen = []

        def runner(argv, **kwargs):
            seen.append(argv)
            if "getprop" in argv:
                prop = argv[-1]
                return completed(stdout={
                    "ro.product.model": "SM-A346M\n",
                    "ro.build.version.sdk": "35\n",
                    "ro.build.version.release": "15\n",
                }.get(prop, "\n"))
            if argv[-3:] == ["pm", "path", gate.PKG_DEBUG]:
                return completed(stdout="package:/data/app/base.apk\n")
            if "dumpsys" in argv and "window" in argv:
                return completed(stdout="")
            if "dumpsys" in argv and "activity" in argv:
                return completed(stdout=(
                    "  topResumedActivity=ActivityRecord{1 Main}\n"))
            if "screencap" in argv:
                return completed(stdout=PNG)
            if "uiautomator" in argv:
                return completed(stdout="<hierarchy></hierarchy>\n")
            if "logcat" in argv:
                return completed(stdout="01-01 log line\n")
            return completed(stdout="")

        rc = gate.run_observe(self.wt, "SERIAL1", self.results,
                              runner=runner)
        self.assertEqual(rc, 0)
        report = (self.results / "observe.txt").read_text()
        self.assertIn("serial=SERIAL1", report)
        self.assertIn("model=SM-A346M", report)
        self.assertIn("installed_debug=package:/data/app/base.apk", report)
        self.assertIn("topResumedActivity=ActivityRecord{1 Main}", report)
        self.assertEqual((self.results / "screenshot.png").read_bytes(), PNG)
        self.assertIn("<hierarchy", (self.results / "ui.xml").read_text())
        self.assertIn("01-01 log line",
                      (self.results / "logcat.txt").read_text())
        for argv in seen:
            self.assertEqual(argv[:3], ["adb", "-s", "SERIAL1"])
            joined = " ".join(argv)
            for forbidden in ("install", "uninstall", "pm clear",
                              "force-stop", "shell input"):
                self.assertNotIn(forbidden, joined)

    def test_run_instrumented_delegates_to_safe_instrument(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append((argv, kwargs))
            return completed(stdout="== PASS: FooTest\n")

        rc = gate.run_instrumented(self.wt, "SERIAL1",
                                   "com.example.FooTest", self.results,
                                   runner=runner)
        self.assertEqual(rc, 0)
        argv = calls[0][0]
        self.assertEqual(argv[:3],
                         ["bash", str(self.wt / "scripts"
                                      / "safe-instrument.sh"), "--serial"])
        joined = " ".join(argv)
        self.assertIn("--class com.example.FooTest", joined)
        self.assertIn("--execute", argv)
        self.assertIn("--allow-debug-on-a34", argv)
        self.assertIn(f"--results {self.results}", joined)
        self.assertEqual(calls[0][1]["cwd"], str(self.wt))

    def test_run_instrumented_rejects_unknown_class_and_missing_apk(self):
        with self.assertRaises(gate.DeviceGateError):
            gate.run_instrumented(self.wt, "SERIAL1",
                                  "com.example.NaoExiste", self.results,
                                  runner=lambda *a, **k: completed())
        (self.wt / gate.TEST_APK_REL).unlink()
        with self.assertRaises(gate.DeviceGateError):
            gate.run_instrumented(self.wt, "SERIAL1",
                                  "com.example.FooTest", self.results,
                                  runner=lambda *a, **k: completed())

    def test_cli_rejects_missing_or_extra_class_before_adb(self):
        code = gate.main(["--profile", "device-instrumented",
                          "--worktree", str(self.wt)])
        self.assertEqual(code, 2)
        code = gate.main(["--profile", "device-observe",
                          "--worktree", str(self.wt),
                          "--class", "com.example.FooTest"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
