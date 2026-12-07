from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from lm_launcher import pi_bootstrap


class PiBootstrapTests(unittest.TestCase):
    def test_endpoint_models_rejects_invalid_response_shape(self) -> None:
        class Response(io.BytesIO):
            def __enter__(self) -> "Response":
                return self

            def __exit__(self, *args: object) -> None:
                self.close()

        def opener(*args: object, **kwargs: object) -> Response:
            del args, kwargs
            return Response(b'{"data": {"id": "demo"}}')

        with self.assertRaisesRegex(pi_bootstrap.BootstrapError, "invalid response"):
            pi_bootstrap.endpoint_model_ids("http://127.0.0.1:8001/v1", 1.0, opener=opener)

    def test_sampler_service_selects_proxy_endpoint(self) -> None:
        state = pi_bootstrap.service_state(
            "lm-based",
            frozenset({"model:demo", "sampler-proxy"}),
        )

        self.assertEqual(state.endpoint, "http://127.0.0.1:8002/v1")
        self.assertEqual(state.model_slugs, ("demo",))

    def test_swap_service_selects_policy_internal_endpoint(self) -> None:
        state = pi_bootstrap.service_state("lm-based", frozenset({"llama-swap"}))

        self.assertEqual(state.endpoint, "http://127.0.0.1:8081/v1")

    def test_running_services_requires_owned_live_shim(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            service = Path(temporary) / "model:demo"
            service.mkdir()
            (service / "session").write_text("lm-based\n")
            (service / "status").write_text("2026-07-17T00:00:00Z running\n")
            (service / "shim.pid").write_text("42\n")

            def runner(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
                command = args[0]
                del kwargs
                if command[0] == "tmux":
                    return subprocess.CompletedProcess([], 0, stdout="0|42\n", stderr="")
                return subprocess.CompletedProcess(
                    [],
                    0,
                    stdout=f"{pi_bootstrap.ROOT}/support/tmux-service-shim model:demo",
                    stderr="",
                )

            services = pi_bootstrap.running_services(
                "lm-based",
                services_dir=Path(temporary),
                runner=runner,
            )

        self.assertEqual(services, frozenset({"model:demo"}))

    def test_orphaned_shim_is_not_treated_as_running_service(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            service = Path(temporary) / "model:demo"
            service.mkdir()
            (service / "session").write_text("lm-based\n")
            (service / "status").write_text("2026-07-17T00:00:00Z running\n")
            (service / "shim.pid").write_text("42\n")

            def runner(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
                del args, kwargs
                return subprocess.CompletedProcess([], 1, stdout="", stderr="missing session")

            services = pi_bootstrap.running_services(
                "lm-based",
                services_dir=Path(temporary),
                runner=runner,
            )

        self.assertEqual(services, frozenset())

    def test_mlx_api_path_matches_sidecar(self) -> None:
        sidecar = pi_bootstrap.load_sidecars()["ternary-bonsai-27b-mlx-2bit"]
        api_id = str(pi_bootstrap.ROOT / "Ternary-Bonsai-27B-MLX-2bit")

        self.assertTrue(pi_bootstrap.api_id_matches_sidecar(api_id, sidecar))

    def test_provider_uses_pi_openai_and_thinking_compatibility(self) -> None:
        sidecar = pi_bootstrap.load_sidecars()["ternary-bonsai-27b-mlx-2bit"]
        state = pi_bootstrap.ServiceState(
            services=frozenset({"model:ternary-bonsai-27b-mlx-2bit", "sampler-proxy"}),
            model_slugs=("ternary-bonsai-27b-mlx-2bit",),
            endpoint="http://127.0.0.1:8002/v1",
        )
        plan = pi_bootstrap.build_plan("lm-based", None, state, (sidecar,))

        provider = pi_bootstrap.provider_config(plan)

        self.assertEqual(provider["api"], "openai-completions")
        self.assertEqual(provider["baseUrl"], "http://127.0.0.1:8002/v1")
        self.assertEqual(provider["models"][0]["contextWindow"], 262144)
        self.assertEqual(
            provider["models"][0]["compat"]["thinkingFormat"],
            "qwen-chat-template",
        )

    def test_qwen4_defaults_to_xhigh_and_preserves_user_override(self) -> None:
        sidecar = pi_bootstrap.load_sidecars()["qwen4-35b-a3b-ud-q6k"]
        state = pi_bootstrap.ServiceState(services=frozenset({"llama-swap"}),
                                          model_slugs=(), endpoint="http://127.0.0.1:8081/v1")
        plan = pi_bootstrap.build_plan("lm-based", None, state, (sidecar,))
        model = pi_bootstrap.provider_config(plan)["models"][0]
        self.assertTrue(model["reasoning"])
        self.assertTrue(model["compat"]["supportsReasoningEffort"])
        self.assertEqual(model["thinkingLevelMap"]["medium"], "high")
        with tempfile.TemporaryDirectory() as temporary:
            agent_dir = Path(temporary)
            pi_bootstrap.configure_pi(plan, agent_dir, set_default=True)
            path = agent_dir / "settings.json"
            settings = json.loads(path.read_text())
            key = "lm-based/qwen4-35b-a3b-ud-q6k"
            self.assertEqual(settings["modelThinkingLevels"][key], "xhigh")
            settings["modelThinkingLevels"][key] = "low"
            path.write_text(json.dumps(settings))
            pi_bootstrap.configure_pi(plan, agent_dir, set_default=True)
            self.assertEqual(json.loads(path.read_text())["modelThinkingLevels"][key], "low")

    def test_qwen36_profile_is_marked_as_reasoning(self) -> None:
        sidecar = pi_bootstrap.load_sidecars()["qwen36-27b-q6k"]

        self.assertTrue(pi_bootstrap.model_supports_reasoning(sidecar))

    def test_configuration_preserves_unrelated_pi_settings(self) -> None:
        sidecar = pi_bootstrap.load_sidecars()["ternary-bonsai-27b-mlx-2bit"]
        state = pi_bootstrap.ServiceState(
            services=frozenset({"model:ternary-bonsai-27b-mlx-2bit"}),
            model_slugs=("ternary-bonsai-27b-mlx-2bit",),
            endpoint="http://127.0.0.1:8001/v1",
        )
        plan = pi_bootstrap.build_plan("lm-based", None, state, (sidecar,))
        with tempfile.TemporaryDirectory() as temporary:
            agent_dir = Path(temporary)
            (agent_dir / "models.json").write_text(json.dumps({"providers": {"cloud": {"models": []}}}))
            (agent_dir / "settings.json").write_text(json.dumps({"theme": "dark"}))

            changed = pi_bootstrap.configure_pi(plan, agent_dir, set_default=True)
            models = json.loads((agent_dir / "models.json").read_text())
            settings = json.loads((agent_dir / "settings.json").read_text())

        self.assertEqual(changed, (True, True))
        self.assertIn("cloud", models["providers"])
        self.assertIn("lm-based", models["providers"])
        self.assertEqual(settings["theme"], "dark")
        self.assertEqual(settings["defaultProvider"], "lm-based")
        self.assertEqual(settings["defaultModel"], "ternary-bonsai-27b-mlx-2bit")
        self.assertEqual(settings["packages"], [str(path) for path in pi_bootstrap.PI_PACKAGES])
        self.assertFalse(settings["enableInstallTelemetry"])

    def test_managed_packages_merge_without_duplicates(self) -> None:
        root = Path("/repo/support/pi")
        managed = (root / "node_modules" / "pi-subagents",)
        merged = pi_bootstrap.merge_packages(["npm:other", str(managed[0])], managed, root)
        self.assertEqual(merged, ["npm:other", str(managed[0])])
        self.assertEqual(pi_bootstrap.merge_packages(None, managed, root), [str(managed[0])])

    def test_removed_repo_extensions_are_dropped_but_user_entries_kept(self) -> None:
        root = Path("/repo/support/pi")
        current = (root / "extensions" / "decide" / "index.ts",)
        existing = [str(root / "extensions" / "gone" / "index.ts"), "/home/me/my-ext.ts", str(current[0])]
        self.assertEqual(
            pi_bootstrap.merge_packages(existing, current, root),
            ["/home/me/my-ext.ts", str(current[0])],
        )

    def test_no_default_still_registers_packages(self) -> None:
        sidecar = pi_bootstrap.load_sidecars()["ternary-bonsai-27b-mlx-2bit"]
        state = pi_bootstrap.ServiceState(
            services=frozenset({"model:ternary-bonsai-27b-mlx-2bit"}),
            model_slugs=("ternary-bonsai-27b-mlx-2bit",),
            endpoint="http://127.0.0.1:8001/v1",
        )
        plan = pi_bootstrap.build_plan("lm-based", None, state, (sidecar,))
        with tempfile.TemporaryDirectory() as temporary:
            agent_dir = Path(temporary)
            pi_bootstrap.configure_pi(plan, agent_dir, set_default=False)
            settings = json.loads((agent_dir / "settings.json").read_text())
        self.assertNotIn("defaultModel", settings)
        self.assertEqual(len(settings["packages"]), len(pi_bootstrap.PI_PACKAGES))

    def test_missing_pinned_install_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "pi"
            with self.assertRaises(pi_bootstrap.PiInstallError) as raised:
                pi_bootstrap.check_pi_install(missing, ())
        self.assertIn("just pi-install", raised.exception.hint)

    def test_pi_environment_isolates_agent_dir(self) -> None:
        env = pi_bootstrap.pi_environment(Path("/tmp/agent"), {"PATH": "/bin"})
        self.assertEqual(env["PI_CODING_AGENT_DIR"], str(Path("/tmp/agent").resolve()))
        self.assertEqual(env["PI_SKIP_VERSION_CHECK"], "1")
        self.assertEqual(env["PI_TELEMETRY"], "0")
        self.assertEqual(env["PATH"], "/bin")

    def test_swap_states_join_models_with_running(self) -> None:
        payload = {"running": [{"model": "qwen3-coder-next-q6k", "state": "ready"}]}

        def opener(request, timeout):
            self.assertEqual(request.full_url, "http://127.0.0.1:8081/running")
            return io.BytesIO(json.dumps(payload).encode())

        states = pi_bootstrap.swap_model_states(
            "http://127.0.0.1:8081/v1",
            ["qwen3-coder-next-q6k", "qwen36-27b-q6k"],
            1.0,
            opener=opener,
        )
        self.assertEqual(states, {"qwen3-coder-next-q6k": "ready", "qwen36-27b-q6k": "unloaded"})

    def test_swap_states_reject_non_swap_endpoint(self) -> None:
        with self.assertRaises(pi_bootstrap.BootstrapError):
            pi_bootstrap.swap_model_states(
                "http://127.0.0.1:8001/v1", ["x"], 1.0, opener=lambda request, timeout: io.BytesIO(b"{}")
            )

    def test_swap_plan_defaults_to_loaded_model(self) -> None:
        sidecars = pi_bootstrap.load_sidecars()
        state = pi_bootstrap.ServiceState(
            services=frozenset({"llama-swap"}), model_slugs=(), endpoint="http://127.0.0.1:8081/v1"
        )
        resolved = (sidecars["qwen3-coder-next-q6k"], sidecars["qwen36-27b-q6k"])
        states = {"qwen3-coder-next-q6k": "unloaded", "qwen36-27b-q6k": "ready"}
        plan = pi_bootstrap.build_plan("lm-based", None, state, resolved, states)
        self.assertEqual(plan.selected_model, "qwen36-27b-q6k")
        cold = dict.fromkeys(states, "unloaded")
        self.assertEqual(
            pi_bootstrap.build_plan("lm-based", None, state, resolved, cold).selected_model,
            "qwen3-coder-next-q6k",
        )
        self.assertEqual(
            pi_bootstrap.build_plan("lm-based", None, state, resolved, cold, "qwen36-27b-q6k").selected_model,
            "qwen36-27b-q6k",
        )

        env = pi_bootstrap.pi_environment(Path("/tmp/agent"), {}, plan)
        self.assertEqual(env["LM_BASED_SWAP_URL"], "http://127.0.0.1:8081")
        self.assertEqual(env["LM_BASED_PROVIDER"], "lm-based")
        self.assertNotIn("LM_BASED_SWAP_URL", pi_bootstrap.pi_environment(Path("/tmp/agent"), {}))

    def test_decision_models_are_not_chat_models(self) -> None:
        sidecars = pi_bootstrap.load_sidecars()
        state = pi_bootstrap.ServiceState(
            services=frozenset({"llama-swap"}), model_slugs=(), endpoint="http://127.0.0.1:8081/v1"
        )
        api_ids = ["kev-4b-mlx-8bit", "qwen36-27b-q6k"] + (["glm-ocr-q8_0"] if "glm-ocr-q8_0" in sidecars else [])
        resolved = pi_bootstrap.resolve_sidecars(state, api_ids, sidecars)
        self.assertEqual([sidecar.slug for sidecar in resolved], ["qwen36-27b-q6k"])

    def test_no_arguments_prefers_llama_swap_then_falls_back_to_tmux(self) -> None:
        args = pi_bootstrap.build_parser().parse_args([])
        swap_state = pi_bootstrap.ServiceState(
            services=frozenset({"llama-swap"}), model_slugs=(), endpoint="http://127.0.0.1:8081/v1"
        )
        direct_state = pi_bootstrap.ServiceState(
            services=frozenset({"model:qwen36-27b-q6k"}),
            model_slugs=("qwen36-27b-q6k",),
            endpoint="http://127.0.0.1:8001/v1",
        )
        original = (pi_bootstrap.swap_service, pi_bootstrap.service_state, pi_bootstrap.running_services,
                    pi_bootstrap.endpoint_model_ids)

        def swap_down(timeout):
            raise pi_bootstrap.BootstrapError("down")

        try:
            pi_bootstrap.running_services = lambda session: frozenset()
            pi_bootstrap.service_state = lambda session, services: direct_state
            pi_bootstrap.endpoint_model_ids = lambda endpoint, timeout: ["qwen36-27b-q6k"]
            pi_bootstrap.swap_service = lambda timeout: (swap_state, ["qwen36-27b-q6k"], {"qwen36-27b-q6k": "ready"})
            self.assertEqual(pi_bootstrap.derive_plan(args).endpoint, swap_state.endpoint)

            pi_bootstrap.swap_service = swap_down
            plan = pi_bootstrap.derive_plan(args)
            self.assertEqual(plan.endpoint, direct_state.endpoint)
            self.assertIsNone(plan.swap_states)

            with self.assertRaises(pi_bootstrap.BootstrapError):
                pi_bootstrap.derive_plan(pi_bootstrap.build_parser().parse_args(["--swap"]))
        finally:
            (pi_bootstrap.swap_service, pi_bootstrap.service_state, pi_bootstrap.running_services,
             pi_bootstrap.endpoint_model_ids) = original

    def test_decision_models_become_classifiers_via_swap_upstream(self) -> None:
        sidecars = pi_bootstrap.load_sidecars()
        state = pi_bootstrap.ServiceState(
            services=frozenset({"llama-swap"}), model_slugs=(), endpoint="http://127.0.0.1:8081/v1"
        )
        api_ids = ["kev-4b-mlx-8bit", "qwen36-27b-q6k"]
        classifiers = pi_bootstrap.resolve_classifiers(api_ids, sidecars)
        plan = pi_bootstrap.build_plan(
            "lm-based",
            None,
            state,
            pi_bootstrap.resolve_sidecars(state, api_ids, sidecars),
            {"kev-4b-mlx-8bit": "ready", "qwen36-27b-q6k": "ready"},
            classifiers=classifiers,
        )
        (kev,) = plan.classifiers
        self.assertEqual(kev["type"], "classifier")
        self.assertEqual(kev["api"], "typesafe-system-one")
        self.assertEqual(kev["baseUrl"], "http://127.0.0.1:8081/upstream/kev-4b-mlx-8bit/v1")
        # models.json cannot carry classifiers: they go to the decide extension via the environment.
        self.assertNotIn("kev-4b-mlx-8bit", [m["id"] for m in pi_bootstrap.provider_config(plan)["models"]])
        env = pi_bootstrap.pi_environment(Path("/tmp/agent"), {}, plan)
        self.assertEqual(json.loads(env["LM_BASED_CLASSIFIERS"])[0]["id"], "kev-4b-mlx-8bit")

    def test_model_kind_comes_from_the_sidecar(self) -> None:
        sidecars = pi_bootstrap.load_sidecars()
        self.assertEqual(sidecars["kev-4b-mlx-8bit"].kind, "decision")
        self.assertEqual(sidecars["glm-ocr-q8_0"].kind, "ocr")
        self.assertEqual(sidecars["qwen3-coder-next-q6k"].kind, "chat")
        # Context offered to Pi never exceeds the model's native window.
        self.assertEqual(sidecars["mistral-7b-instruct-v03-q4km"].context_window, 32768)

    def test_ocr_model_is_handed_to_pdf_extract(self) -> None:
        sidecars = pi_bootstrap.load_sidecars()
        (ocr,) = pi_bootstrap.resolve_kind(["glm-ocr-q8_0", "qwen36-27b-q6k"], sidecars, "ocr")
        state = pi_bootstrap.ServiceState(
            services=frozenset({"llama-swap"}), model_slugs=(), endpoint="http://127.0.0.1:8081/v1"
        )
        plan = pi_bootstrap.build_plan(
            "lm-based", None, state, (sidecars["qwen36-27b-q6k"],), {"qwen36-27b-q6k": "ready"}
        )
        plan = pi_bootstrap.replace(plan, ocr_model=ocr.slug)
        env = pi_bootstrap.pi_environment(Path("/tmp/agent"), {}, plan)
        self.assertEqual(env["LM_BASED_OCR_MODEL"], "glm-ocr-q8_0")
        # An explicit override in the caller's environment wins.
        env = pi_bootstrap.pi_environment(Path("/tmp/agent"), {"LM_BASED_OCR_MODEL": "other"}, plan)
        self.assertEqual(env["LM_BASED_OCR_MODEL"], "other")

    def test_pi_flags_are_not_abbreviated_into_bootstrap_options(self) -> None:
        args, rest = pi_bootstrap.build_parser().parse_known_args(["--mode", "json", "-p", "hi"])
        self.assertIsNone(args.model)
        self.assertEqual(rest, ["--mode", "json", "-p", "hi"])

    def test_live_context_lowers_overstated_profile_for_loaded_models_only(self) -> None:
        sidecars = pi_bootstrap.load_sidecars()
        state = pi_bootstrap.ServiceState(
            services=frozenset({"llama-swap"}), model_slugs=(), endpoint="http://127.0.0.1:8081/v1"
        )
        coder, qwen36 = sidecars["qwen3-coder-next-q6k"], sidecars["qwen36-27b-q6k"]
        probed: list[str] = []

        def probe(url, timeout):
            probed.append(url)
            return 262144

        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO):
            adjusted = pi_bootstrap.apply_live_context(
                state,
                (coder, qwen36),
                {"qwen3-coder-next-q6k": "ready", "qwen36-27b-q6k": "unloaded"},
                1.0,
                probe=probe,
            )
        self.assertEqual(probed, ["http://127.0.0.1:8081/upstream/qwen3-coder-next-q6k/props"])
        self.assertEqual(
            adjusted[0].context_window,
            min(262144 - pi_bootstrap.CONTEXT_HEADROOM_TOKENS, coder.context_window),
        )
        self.assertEqual(adjusted[1].context_window, qwen36.context_window)

    def test_live_context_reserves_headroom_even_when_live_matches_profile(self) -> None:
        sidecar = pi_bootstrap.load_sidecars()["qwen3-coder-next-q6k"]
        state = pi_bootstrap.ServiceState(
            services=frozenset({"llama-swap"}), model_slugs=(), endpoint="http://127.0.0.1:8081/v1"
        )
        with unittest.mock.patch("sys.stderr", new_callable=io.StringIO):
            (adjusted,) = pi_bootstrap.apply_live_context(
                state,
                (sidecar,),
                {sidecar.slug: "ready"},
                1.0,
                probe=lambda url, timeout: sidecar.context_window,
            )
        self.assertEqual(adjusted.context_window, sidecar.context_window - pi_bootstrap.CONTEXT_HEADROOM_TOKENS)

    def test_live_context_reads_llama_server_props(self) -> None:
        body = json.dumps({"default_generation_settings": {"n_ctx": 262144}}).encode()
        self.assertEqual(
            pi_bootstrap.live_context_window("http://x/props", 1.0, opener=lambda r, timeout: io.BytesIO(body)),
            262144,
        )

        def refuse(request, timeout):
            raise OSError("refused")

        self.assertIsNone(pi_bootstrap.live_context_window("http://x/props", 1.0, opener=refuse))


class SandboxLaunchTests(unittest.TestCase):
    def _plan(self, endpoint: str = "http://127.0.0.1:8081/v1") -> pi_bootstrap.BootstrapPlan:
        return pi_bootstrap.BootstrapPlan(
            provider="lm-based", endpoint=endpoint, models=(), selected_model="qwen36-27b-q6k",
        )

    def setUp(self) -> None:
        self._gateway = pi_bootstrap.os.environ.pop("LM_BASED_SANDBOX_GATEWAY", None)

    def tearDown(self) -> None:
        if self._gateway is not None:
            pi_bootstrap.os.environ["LM_BASED_SANDBOX_GATEWAY"] = self._gateway

    def test_render_sandbox_policy_targets_gateway_for_node_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "openshell-policy.yaml"
            rendered = pi_bootstrap.render_sandbox_policy(self._plan(), dest)
            text = rendered.read_text()
            self.assertIn("version: 1", text)
            self.assertIn(pi_bootstrap.DEFAULT_SANDBOX_GATEWAY, text)
            self.assertIn("port: 8081", text)
            self.assertIn(pi_bootstrap.SANDBOX_NODE_BIN, text)
            self.assertNotIn("host.openshell.internal", text)

    def test_sandbox_agent_dir_rewrites_loopback_and_repo_paths_for_the_vm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "agent"
            source.mkdir()
            (source / "models.json").write_text(json.dumps({
                "providers": {"lm-based": {"baseUrl": "http://127.0.0.1:8081/v1"}}
            }))
            (source / "settings.json").write_text(json.dumps({
                "packages": [str(pi_bootstrap.PI_PACKAGES[0])],
                "extensions": [str(pi_bootstrap.PI_EXTENSIONS[2])],
            }))
            args = unittest.mock.Mock(agent_dir=source)
            dest = pi_bootstrap.sandbox_agent_dir(args, self._plan())
            models = json.loads((dest / "models.json").read_text())
            self.assertEqual(
                models["providers"]["lm-based"]["baseUrl"],
                f"http://{pi_bootstrap.DEFAULT_SANDBOX_GATEWAY}:8081/v1",
            )
            settings = json.loads((dest / "settings.json").read_text())
            self.assertEqual(settings["extensions"], ["/sandbox/support/pi/extensions/decide/index.ts"])
            self.assertEqual(
                settings["packages"], ["/sandbox/support/pi/node_modules/@narumitw/pi-goal"]
            )
            self.assertNotIn(str(pi_bootstrap.ROOT), (dest / "settings.json").read_text())


class SandboxTaxdeskTests(unittest.TestCase):
    def _plan(self) -> pi_bootstrap.BootstrapPlan:
        return pi_bootstrap.BootstrapPlan(
            provider="lm-based",
            endpoint="http://127.0.0.1:8081/v1",
            models=(),
            selected_model="qwen36-27b-q6k",
            classifiers=({"id": "kev", "baseUrl": "http://127.0.0.1:8081/upstream/kev/v1"},),
        )

    def setUp(self) -> None:
        self._gateway = pi_bootstrap.os.environ.pop("LM_BASED_SANDBOX_GATEWAY", None)

    def tearDown(self) -> None:
        if self._gateway is not None:
            pi_bootstrap.os.environ["LM_BASED_SANDBOX_GATEWAY"] = self._gateway

    def test_policy_opens_only_the_broker_port_on_the_gateway(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            without = pi_bootstrap.render_sandbox_policy(self._plan(), Path(tmp) / "a.yaml").read_text()
            text = pi_bootstrap.render_sandbox_policy(self._plan(), Path(tmp) / "b.yaml", broker_port=40123).read_text()
        self.assertNotIn("taxdesk-broker", without)
        added = text[len(without):]
        self.assertIn("taxdesk-broker:", added)
        self.assertIn(f"{{host: {pi_bootstrap.DEFAULT_SANDBOX_GATEWAY}, port: 40123", added)
        self.assertIn(pi_bootstrap.SANDBOX_NODE_BIN, added)
        self.assertNotIn("taxdesk.home", text)
        self.assertNotIn("443", added)

    def test_agent_dir_carries_shim_config_only_with_a_broker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "agent"
            source.mkdir()
            args = unittest.mock.Mock(agent_dir=source)
            broker = unittest.mock.Mock(port=40123)
            broker.broker.token = "t" * 64
            dest = pi_bootstrap.sandbox_agent_dir(args, self._plan(), broker)
            config = json.loads((dest / pi_bootstrap.TAXDESK_SHIM_CONFIG).read_text())
            self.assertEqual(config["url"], f"http://{pi_bootstrap.DEFAULT_SANDBOX_GATEWAY}:40123")
            self.assertEqual(config["token"], "t" * 64)
            dest = pi_bootstrap.sandbox_agent_dir(args, self._plan())
            self.assertFalse((dest / pi_bootstrap.TAXDESK_SHIM_CONFIG).exists())

    def test_sandbox_command_wires_classifiers_shim_and_run_hygiene(self) -> None:
        run = pi_bootstrap.RunContext(run_id="20261014T000000Z-abc123", workspace=Path("/x/taxes"))
        script = pi_bootstrap.sandbox_command(self._plan(), ["-p", "hi"], run, taxdesk=True)[-1]
        self.assertIn(f"/upstream/kev/v1", script)
        self.assertIn(f"http://{pi_bootstrap.DEFAULT_SANDBOX_GATEWAY}:8081/upstream/kev/v1", script)
        self.assertNotIn("127.0.0.1", script)
        self.assertIn(f"export PATH={pi_bootstrap.SANDBOX_SHIM_BIN}:", script)
        self.assertIn("TAXDESK_BROKER_CONFIG=/sandbox/agent-sandbox/taxdesk-broker.json", script)
        self.assertIn('export TMPDIR="$run/tmp"', script)
        self.assertIn("LM_BASED_TRAJECTORY=/sandbox/.pi-records/20261014T000000Z-abc123/trajectory.jsonl", script)
        self.assertIn('rm -rf "$run"', script)
        self.assertTrue(script.rstrip().endswith("exit $status"))
        subprocess.run(["bash", "-n", "-c", script], check=True)

        kept = pi_bootstrap.sandbox_command(
            self._plan(), [], pi_bootstrap.RunContext(run_id="r", workspace=Path("/x/t"), keep=True, trajectory=False)
        )[-1]
        self.assertNotIn('rm -rf "$run"', kept)
        self.assertNotIn("LM_BASED_TRAJECTORY", kept)
        self.assertNotIn("TAXDESK_BROKER_CONFIG", kept)
        self.assertNotIn(pi_bootstrap.SANDBOX_SHIM_BIN, kept)

    def test_sandbox_flags_parse(self) -> None:
        args, rest = pi_bootstrap.build_parser().parse_known_args(
            ["--sandbox", "--no-taxdesk", "--keep-run-files", "--no-trajectory", "-p", "x"]
        )
        self.assertTrue(args.sandbox and args.no_taxdesk and args.keep_run_files and args.no_trajectory)
        self.assertEqual(rest, ["-p", "x"])

    def test_no_taxdesk_or_missing_binary_starts_no_broker(self) -> None:
        run = pi_bootstrap.RunContext(run_id="r", workspace=Path("/nonexistent"))
        self.assertIsNone(pi_bootstrap.start_taxdesk_broker(unittest.mock.Mock(no_taxdesk=True), run))
        with unittest.mock.patch.object(pi_bootstrap.taxdesk_broker, "find_binary", return_value=None):
            self.assertIsNone(pi_bootstrap.start_taxdesk_broker(unittest.mock.Mock(no_taxdesk=False), run))


if __name__ == "__main__":
    unittest.main()
