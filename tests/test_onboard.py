from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lm_launcher import onboard
from lm_launcher.env_file import read_dotenv
from lm_launcher.policy import load_policy

GiB = 1024**3
ROOT = Path(__file__).resolve().parents[1]


class PresetTests(unittest.TestCase):
    def test_preset_tracks_memory(self) -> None:
        self.assertEqual(onboard.choose_preset(16).name, "compact")
        self.assertEqual(onboard.choose_preset(64).name, "standard")
        self.assertEqual(onboard.choose_preset(128).name, "workstation")

    def test_preset_models_have_sidecars(self) -> None:
        records = onboard.load_records()
        for preset in onboard.PRESETS:
            for slug in (*preset.chat, *preset.resident):
                with self.subTest(preset=preset.name, slug=slug):
                    self.assertIn(slug, records)

    def test_tracked_default_matches_compact_preset(self) -> None:
        policy = load_policy(ROOT / "serve-policy.yaml", local_path=ROOT / "absent.local.yaml")
        overlay = onboard.preset_overlay(onboard.preset_by_name("compact"))
        self.assertEqual(policy["models"]["enabled"], overlay["models"]["enabled"])

    def test_overlay_groups_chat_and_resident_models(self) -> None:
        overlay = onboard.preset_overlay(onboard.preset_by_name("standard"))
        groups = overlay["swap"]["routing"]["router"]["settings"]["groups"]
        self.assertTrue(groups["main"]["swap"])
        self.assertFalse(groups["small"]["swap"])
        self.assertEqual(groups["small"]["members"], ["glm-ocr-q8_0"])


class InitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / ".env.example").write_text("MODEL_SLUG=x\n")
        self.local = self.root / "serve-policy.local.yaml"
        self.patches = [
            mock.patch.object(onboard, "ROOT", self.root),
            mock.patch.object(onboard, "LOCAL_POLICY_PATH", self.local),
            mock.patch.object(onboard, "host_memory_bytes", return_value=64 * GiB),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in self.patches:
            patch.stop()
        self._tmp.cleanup()

    def test_writes_sized_overlay_and_env(self) -> None:
        self.assertEqual(onboard.init(out=io.StringIO()), 0)
        written = json.loads(self.local.read_text())
        self.assertIn("qwen35-35b-a3b-q4km", written["models"]["enabled"])
        self.assertEqual((self.root / ".env").read_text(), "MODEL_SLUG=x\n")

    def test_keeps_existing_overlay_unless_forced(self) -> None:
        self.local.write_text("{}")
        onboard.init(out=io.StringIO())
        self.assertEqual(self.local.read_text(), "{}")
        onboard.init("compact", force=True, out=io.StringIO())
        self.assertEqual(json.loads(self.local.read_text())["models"]["enabled"], ["mistral-7b-instruct-v03-q4km", "glm-ocr-q8_0"])

    def test_unknown_preset_fails(self) -> None:
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(onboard.init("huge", out=io.StringIO()), 2)


class DoctorTests(unittest.TestCase):
    def _checks(self, policy, records, memory=64 * GiB, present=False, size=0):
        with (
            mock.patch.object(onboard, "artifact_present", return_value=present),
            mock.patch.object(onboard, "record_artifact_path", return_value=Path("/x.gguf")),
            mock.patch.object(onboard, "artifact_bytes", return_value=size),
            mock.patch.object(onboard, "legacy_root_artifacts", return_value=[]),
        ):
            return {c.name: c for c in onboard.doctor_checks(policy, records, memory)}

    def test_missing_model_is_a_warning_and_unknown_slug_fails(self) -> None:
        records = {"a": {"artifact": {"format": "gguf"}}}
        checks = self._checks({"models": {"enabled": ["a", "ghost"]}}, records)
        self.assertEqual(checks["a"].status, "warn")
        self.assertEqual(checks["ghost"].status, "fail")

    def test_memory_budget_counts_resident_group_plus_largest_swapped(self) -> None:
        records = {s: {"artifact": {"format": "gguf"}} for s in ("big", "small", "ocr")}
        groups = {
            "main": {"swap": True, "members": ["big", "small"]},
            "res": {"swap": False, "members": ["ocr"]},
        }
        policy = {"models": {"enabled": ["big", "small", "ocr"]}, "swap": {"routing": {"router": {"settings": {"groups": groups}}}}}
        ok = self._checks(policy, records, memory=64 * GiB, present=True, size=10 * GiB)
        self.assertEqual(ok["memory"].status, "ok")  # 20 GB of 48
        tight = self._checks(policy, records, memory=16 * GiB, present=True, size=10 * GiB)
        self.assertEqual(tight["memory"].status, "fail")  # 20 GB of 12

    def test_duplicate_routing_member_warns_but_healthy_routing_stays_quiet(self) -> None:
        records = {s: {"artifact": {"format": "gguf"}} for s in ("big", "kev")}
        groups = {
            "main": {"swap": True, "members": ["big"]},
            "dec": {"swap": False, "members": ["kev"]},
        }
        policy = {"models": {"enabled": ["big", "kev"]}, "swap": {"routing": {"router": {"settings": {"groups": groups}}}}}
        clean = self._checks(policy, records)
        self.assertNotIn("routing", clean)
        groups["small"] = {"swap": False, "members": ["kev"]}
        dup = self._checks(policy, records)
        self.assertEqual(dup["routing"].status, "warn")
        self.assertIn("kev", dup["routing"].detail)
        self.assertIn("dec", dup["routing"].detail)

    def test_artifact_bytes_sums_gguf_shards(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            d = Path(temporary)
            for i in (1, 2, 3):
                (d / f"M-0000{i}-of-00003.gguf").write_bytes(b"x" * i)
            (d / "other.gguf").write_bytes(b"y" * 100)
            self.assertEqual(onboard.artifact_bytes(d / "M-00001-of-00003.gguf"), 6)
            self.assertEqual(onboard.artifact_bytes(d / "other.gguf"), 100)
            self.assertEqual(onboard.artifact_bytes(d / "absent.gguf"), 0)

    def test_dotenv_parser(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            env = Path(temporary) / ".env"
            env.write_text("# comment\nLLAMA_SERVER_BIN='/opt/llama-server'\nEMPTY=\n")
            self.assertEqual(read_dotenv(env), {"LLAMA_SERVER_BIN": "/opt/llama-server", "EMPTY": ""})


class _Result:
    def __init__(self, stdout: str) -> None:
        self.stdout = stdout


class StaleGenerationTests(unittest.TestCase):
    def test_source_newer_than_generated_drifts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "models").mkdir()
            sidecar = root / "models" / "m.json"
            sidecar.write_text("{}")
            (root / "serve-policy.yaml").write_text("{}")
            generated = root / "clawrouter.json"
            generated.write_text("{}")
            os.utime(generated, (2000, 2000))
            os.utime(root / "serve-policy.yaml", (1000, 1000))
            os.utime(sidecar, (3000, 3000))
            drifted = onboard.stale_generations(root)
            self.assertEqual([path for path, _ in drifted], [generated])
            self.assertEqual(drifted[0][1], [sidecar])

    def test_fresh_and_missing_generated_files_do_not_drift(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "models").mkdir()
            sidecar = root / "models" / "m.json"
            sidecar.write_text("{}")
            os.utime(sidecar, (1000, 1000))
            generated = root / "llama-swap.yaml"
            generated.write_text("{}")
            os.utime(generated, (2000, 2000))
            self.assertEqual(onboard.stale_generations(root), [])


class ForeignCheckoutTests(unittest.TestCase):
    def test_names_another_checkout_and_skips_this_one(self) -> None:
        command = "sh -c 'MODEL_SLUG=x /Users/me/d/lm-based-current/.venv/bin/python ./run-server.py'"
        self.assertEqual(onboard.foreign_checkouts(command, Path("/Users/me/d/lm-based")), ["/Users/me/d/lm-based-current"])
        self.assertEqual(onboard.foreign_checkouts("/Users/me/d/lm-based/run-server.py", Path("/Users/me/d/lm-based")), [])


class DecisionWiringTests(unittest.TestCase):
    def test_decision_slugs_come_from_sidecar_kind(self) -> None:
        records = {
            "kev-x": {"model": {"kind": "decision"}},
            "glm": {"model": {"kind": "ocr"}},
            "broken": {},
        }
        self.assertEqual(onboard.decision_slugs(records), {"kev-x"})

    def test_served_ids_parse_and_degrade(self) -> None:
        payload = io.BytesIO(json.dumps({"data": [{"id": "kev-x"}, {"id": "glm"}]}).encode())
        self.assertEqual(onboard.served_model_ids("http://x/v1/models", lambda url, timeout: payload), ["kev-x", "glm"])

        def boom(url, timeout):
            raise OSError("connection refused")

        self.assertIsNone(onboard.served_model_ids("http://x/v1/models", boom))


class RuntimeCheckTests(unittest.TestCase):
    PS = "100 50 /opt/homebrew/bin/llama-swap --config gen.yaml\n50 1 uv run /Users/me/d/lm-based-current/llama-swap-runner.py start\n"
    LSOFF = (
        "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
        "llama-swap 100 me 10u IPv4 0x1 0t0 TCP localhost:8081 (LISTEN)\n"
    )

    def _runner(self, cmd, **kwargs):
        return _Result(self.PS if cmd[0] == "ps" else self.LSOFF)

    def test_stale_listener_from_another_checkout_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "models").mkdir()
            checks = onboard.runtime_checks(root=root, runner=self._runner, urlopen=lambda url, timeout: (_ for _ in ()).throw(OSError()))
        stale = [c for c in checks if c.status == "fail" and c.name == "stale service :8081"]
        self.assertEqual(len(stale), 1)
        self.assertIn("lm-based-current", stale[0].detail)

    def test_decision_model_wiring_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            models = root / "models"
            models.mkdir()
            (models / "kev-x.json").write_text(json.dumps({"model": {"slug": "kev-x", "kind": "decision"}}))
            runner = lambda cmd, **kwargs: _Result("")

            served = io.BytesIO(json.dumps({"data": [{"id": "glm"}, {"id": "kev-x"}]}).encode())
            checks = onboard.runtime_checks(root=root, runner=runner, urlopen=lambda url, timeout: served)
            decision = [c for c in checks if c.name == "decision model"]
            self.assertEqual(decision[0].status, "ok")
            self.assertIn("kev-x", decision[0].detail)

            missing = io.BytesIO(json.dumps({"data": [{"id": "glm"}]}).encode())
            checks = onboard.runtime_checks(root=root, runner=runner, urlopen=lambda url, timeout: missing)
            decision = [c for c in checks if c.name == "decision model"]
            self.assertEqual(decision[0].status, "warn")


class SetupTests(unittest.TestCase):
    def _run(self, local_exists: bool, doctor_rc: int = 0):
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary) / "serve-policy.local.yaml"
            if local_exists:
                local.write_text("{}")
            out = io.StringIO()
            with mock.patch.object(onboard, "LOCAL_POLICY_PATH", local), \
                 mock.patch.object(onboard, "init", return_value=0) as init, \
                 mock.patch.object(onboard, "doctor", return_value=doctor_rc) as doctor, \
                 mock.patch.object(onboard, "pull", return_value=0) as pull:
                rc = onboard.setup(out=out)
            return rc, init, doctor, pull, out.getvalue()

    def test_setup_initializes_checks_and_pulls(self) -> None:
        rc, init, doctor, pull, out = self._run(local_exists=False)
        self.assertEqual(rc, 0)
        init.assert_called_once()
        self.assertFalse(init.call_args.kwargs["show_next"])
        doctor.assert_called_once()
        pull.assert_called_once()

    def test_setup_keeps_an_existing_policy(self) -> None:
        rc, init, _doctor, _pull, _out = self._run(local_exists=True)
        self.assertEqual(rc, 0)
        init.assert_not_called()

    def test_setup_stops_when_doctor_fails(self) -> None:
        rc, _init, _doctor, pull, out = self._run(local_exists=False, doctor_rc=1)
        self.assertEqual(rc, 1)
        pull.assert_not_called()
        self.assertIn("./up setup again", out)


if __name__ == "__main__":
    unittest.main()
