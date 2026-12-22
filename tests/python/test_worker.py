import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from uuid import uuid4
from unittest.mock import patch

from PIL import Image

from parallellife.bridge import (Cancelled, GenerationError, ProcessFailure, Result, _native_protocol, copy_artifact,
                                 generate, prepare, read_result, run_process, thread_id)
from parallellife.runtime import Runtime
from parallellife.state import fingerprint
from parallellife.worker import atomic_json, history_at, run, worker_lock, wallpaper_file_id, wallpaper_filename, save_feedback


class WorkerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.refs = self.root / "references"
        self.refs.mkdir()
        self.reference = self.refs / "sample.png"
        Image.new("RGB", (80, 60), "red").save(self.reference)
        self.director = self.root / "director.md"
        self.director.write_text("Creative direction", encoding="utf-8")
        self.settings = {"referenceConsent": True, "consentFingerprint": fingerprint([self.reference])}
        atomic_json(self.root / "settings.json", self.settings)
        self.calls = []
        self.applied = []
        self.job = str(uuid4())

    def fake(self, job, refs, director, recent, size, path):
        self.calls.append((director, recent, size, path))
        image = job / "wallpaper.png"
        Image.new("RGB", (80, 60), "blue").save(image)
        return Result(image, "Fresh concept", "Synthetic prompt")

    def invoke(self, **kw):
        args = dict(director_file=self.director, generate=self.fake,
                    display_size=lambda: (160, 90), apply_wallpaper=self.applied.append,
                    job_id=self.job)
        args.update(kw)
        return run(self.root, **args)

    def status(self):
        return json.loads((self.root / "status.json").read_text())

    def test_success_and_legacy_history_metadata(self):
        self.assertEqual(self.invoke(), 0)
        record = history_at(self.root)[0]
        self.assertEqual((record["width"], record["height"]), (160, 90))  # resampled to the 160x90 screen
        self.assertEqual(record["id"], self.job)
        self.assertEqual(record["generation"]["reportedImagePrompt"], "Synthetic prompt")
        self.assertIn("creativeRotation", record)
        self.assertEqual(record["generation"]["visualDirection"]["sampleCount"], 0)
        self.assertLess(record["generation"]["visualObserved"]["warmth"], 0)
        self.assertIn("VISUAL NOVELTY", self.calls[0][0])
        self.assertEqual(self.status()["state"], "succeeded")
        self.assertEqual(self.applied[0].name, record["imageFile"])
        self.assertRegex(record["imageFile"], r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}Z_" + self.job + r"\.jpg$")
        self.assertEqual(wallpaper_file_id(record["imageFile"]), self.job)
        self.assertFalse((self.root / "jobs" / self.job).exists())
        self.assertEqual(self.invoke(mode="feedback", feedback_id=self.job, rating="favorite"), 0)
        self.assertTrue(history_at(self.root)[0]["favorite"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.invoke(mode="feedback", feedback_id=self.job, rating="like"), 0)
        self.assertEqual(history_at(self.root)[0]["rating"], "like")

    def test_ratings_reach_the_choice_of_direction(self):
        from parallellife.creative import direction
        with patch("parallellife.creative.random.randrange", return_value=0):
            self.assertEqual(self.invoke(), 0)
        style = history_at(self.root)[0]["creativeRotation"]["selected"]["creative"]
        self.assertEqual(style, "unhinged")
        save_feedback(self.root, self.job, "dislike")
        with patch("parallellife.worker.direction", side_effect=direction) as chosen:
            self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        self.assertEqual(chosen.call_args.kwargs["liking"]["creative.unhinged"], 0.8)
        # Changing one's mind removes the effect completely.
        save_feedback(self.root, self.job, "clear")
        with patch("parallellife.worker.direction", side_effect=direction) as chosen:
            self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        self.assertEqual(chosen.call_args.kwargs["liking"], {})

    def test_many_photos_take_turns_within_the_image_tool_limit(self):
        for i in range(8):
            Image.new("RGB", (40 + i, 60), "green").save(self.refs / f"more{i}.png")
        settings = {**self.settings, "consentFingerprint": fingerprint(list(self.refs.iterdir()))}
        atomic_json(self.root / "settings.json", settings)
        used = []
        def generate(job, refs, *args):
            self.assertEqual(len(refs), 5)
            self.assertEqual(set(refs), set((job / "references").iterdir()))
            used.append(frozenset(hashlib.sha256(ref.read_bytes()).hexdigest() for ref in refs))
            return self.fake(job, refs, *args)
        for _ in range(6):
            self.assertEqual(self.invoke(generate=generate, job_id=str(uuid4())), 0)
        self.assertTrue(all(len(photos) == 5 for photos in used))
        self.assertGreater(len(set(used)), 1)
        # A photo added without permission stops generation, whichever photos would be picked.
        Image.new("RGB", (99, 99), "blue").save(self.refs / "new.png")
        self.assertNotEqual(self.invoke(generate=generate, job_id=str(uuid4())), 0)
        self.assertEqual(len(used), 6)

    def test_wallpaper_names_legacy_and_timestamped(self):
        from datetime import datetime, timezone
        stamp = datetime(2026, 12, 19, 10, 12, 30, tzinfo=timezone.utc)
        name = wallpaper_filename(self.job, stamp)
        self.assertEqual(name, "2026-12-19_10-12-30Z_" + self.job + ".jpg")
        self.assertEqual(wallpaper_file_id(name), self.job)
        self.assertEqual(wallpaper_file_id(self.job + ".png"), self.job)
        for invalid in ("../" + name, "2026-02-30_10-12-30Z_" + self.job + ".jpg",
                        "arbitrary_" + self.job + ".jpg", self.job + ".exe"):
            with self.assertRaises(ValueError):
                wallpaper_file_id(invalid)

    def test_reported_style_is_stored_and_shown_to_the_next_generation(self):
        look = "Hand-pulled screen print, warm pastels, high oblique view"
        def styled(*args):
            result = self.fake(*args)
            return Result(result.image, result.concept, result.image_prompt, look)
        self.assertEqual(self.invoke(generate=styled), 0)
        self.assertEqual(history_at(self.root)[0]["generation"]["style"], look)
        self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        recent = self.calls[-1][1]
        self.assertEqual(recent[0]["style"], look)
        self.assertEqual(recent[0]["concept"], "Fresh concept")

    def test_legacy_history_observations_and_planned_metadata_roundtrip(self):
        self.assertEqual(self.invoke(), 0)
        records = history_at(self.root)
        records[0].pop("generation")
        atomic_json(self.root / "history.json", records)
        def planned(*args):
            result = self.fake(*args)
            return Result(result.image, result.concept, None, None, "Intended scene", "Intended ink")
        self.assertEqual(self.invoke(job_id=str(uuid4()), generate=planned), 0)
        self.assertIn("visualObserved", self.calls[-1][1][0])
        self.assertNotIn("generation", history_at(self.root)[1])
        self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        entry = self.calls[-1][1][0]
        self.assertNotIn("plannedImagePrompt", entry)  # the style already describes the look
        self.assertEqual(entry["plannedStyle"], "Intended ink")
        self.assertNotIn("style", entry)
        self.assertNotIn("imagePrompt", entry)

    def test_changed_consent_no_call(self):
        Image.new("RGB", (80, 60), "green").save(self.reference)
        self.assertEqual(self.invoke(), 1)
        self.assertFalse(self.calls)
        self.assertFalse(self.applied)
        self.assertFalse(history_at(self.root))
        self.assertEqual(self.status()["state"], "failed")

    def test_cancel_before_call_and_during(self):
        job = self.root / "jobs" / self.job
        job.mkdir(parents=True)
        (job / "cancel.request").touch()
        self.assertEqual(self.invoke(), 2)
        self.assertFalse(self.calls)
        def cancel(*args):
            result = self.fake(*args)
            (args[0] / "cancel.request").touch()
            return result
        self.assertEqual(self.invoke(generate=cancel, job_id=str(uuid4())), 2)
        self.assertFalse(self.applied)
        self.assertEqual(self.status()["state"], "cancelled")

    def test_native_entrypoint_uses_selected_runtime(self):
        from parallellife.runtime import Runtime
        runtime = Runtime(Path(sys.executable), self.root / "codex-home", "auto", "codex-cli 0.163.0")
        def protocol(runtime, job, refs, director, recent, size, **kwargs):
            self.assertEqual(len(refs), 1)
            self.assertTrue(refs[0].is_relative_to(job))
            self.assertEqual(kwargs["attempts"], 5)
            return self.fake(job, refs, director, recent, size, "")
        with patch("parallellife.bridge.select_runtime", return_value=runtime) as select, \
                patch("parallellife.bridge._native_protocol", side_effect=protocol):
            self.assertEqual(self.invoke(generate=generate), 0)
        select.assert_called_once()
        self.assertEqual(len(self.applied), 1)

    def test_busy_and_disabled_schedule(self):
        entered, release = threading.Event(), threading.Event()
        def owner():
            with worker_lock(self.root):
                entered.set()
                release.wait(5)
        thread = threading.Thread(target=owner)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            self.assertEqual(self.invoke(), 1)
            self.assertEqual(self.invoke(mode="scheduled"), 0)
        finally:
            release.set()
            thread.join(5)
        self.assertEqual(self.invoke(mode="scheduled"), 0)
        self.assertFalse((self.root / "status.json").exists())
        self.assertFalse(self.calls)

    def test_apply_failure_preserves_previous(self):
        self.assertEqual(self.invoke(), 0)
        previous = history_at(self.root)[0]
        def fail(_):
            raise OSError("private diagnostic")
        next_id = str(uuid4())
        self.assertEqual(self.invoke(job_id=next_id, apply_wallpaper=fail), 1)
        self.assertEqual(history_at(self.root), [previous])
        self.assertEqual(self.status()["wallpaperFile"], previous["imageFile"])
        self.assertFalse(list((self.root / "wallpapers").glob("*" + next_id + ".jpg")))
        self.assertNotIn("private diagnostic", self.status()["message"])

    def test_prefetch_and_consume_without_generation(self):
        self.settings.update(autoEnabled=True, intervalHours=6, prefetchCount=2)
        atomic_json(self.root / "settings.json", self.settings)
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(len(self.calls), 3)
        queue = self.root / "queue"
        self.assertEqual(len(list(queue.glob("*.json"))), 2)
        self.assertEqual(self.invoke(mode="scheduled", job_id=str(uuid4())), 0)
        self.assertEqual(len(self.calls), 3)
        self.settings["prefetchCount"] = 0
        atomic_json(self.root / "settings.json", self.settings)
        self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(history_at(self.root)), 2)
        self.assertEqual(len(list(queue.glob("*.json"))), 1)

    def test_recover_after_apply_failure_without_regenerating(self):
        def fail(_):
            raise OSError("synthetic application failure")
        self.assertEqual(self.invoke(apply_wallpaper=fail), 1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(history_at(self.root)[0]["id"], self.job)

    def test_recover_after_history_write_failure(self):
        def fail_history(path, value):
            if path.name == "history.json":
                raise OSError("synthetic persistence failure")
            atomic_json(path, value)
        with patch("parallellife.worker.atomic_json", side_effect=fail_history):
            self.assertEqual(self.invoke(), 1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(history_at(self.root)[0]["id"], self.job)

    def test_recover_after_queue_image_move_failure(self):
        replace = os.replace
        def fail_move(source, target):
            if Path(source).name == "validated.jpg":
                raise OSError("synthetic interrupted queue commit")
            replace(source, target)
        with patch("parallellife.worker.os.replace", side_effect=fail_move):
            self.assertEqual(self.invoke(), 1)
            self.assertEqual(self.invoke(job_id=str(uuid4())), 1)
            self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(history_at(self.root)[0]["id"], self.job)

    def test_outside_and_corrupt_result(self):
        def outside(*_):
            return Result(self.reference, "Outside", None)
        self.assertEqual(self.invoke(generate=outside), 1)
        def corrupt(job, *_):
            path = job / "wallpaper.png"
            path.write_bytes(b"not an image")
            return Result(path, "Corrupt", None)
        self.assertEqual(self.invoke(generate=corrupt, job_id=str(uuid4())), 1)
        self.assertFalse(self.applied)

    def test_retention_and_due(self):
        self.settings.update(autoEnabled=True, intervalHours=6, maxHistory=1)
        atomic_json(self.root / "settings.json", self.settings)
        self.assertEqual(self.invoke(mode="scheduled"), 0)
        self.assertEqual(self.invoke(mode="scheduled", job_id=str(uuid4())), 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.invoke(mode="feedback", feedback_id=self.job, rating="favorite"), 0)
        self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        self.assertEqual(len(history_at(self.root)), 2)
        self.assertEqual(self.invoke(mode="feedback", feedback_id=self.job, rating="unfavorite"), 0)
        # Unpinning is not a delete command. Normal retention runs at next installation.
        self.assertEqual(len(history_at(self.root)), 2)
        self.assertTrue(list((self.root / "wallpapers").glob("*" + self.job + ".jpg")))
        self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        self.assertEqual(len(history_at(self.root)), 1)
        self.assertFalse(list((self.root / "wallpapers").glob("*" + self.job + ".jpg")))

    def test_feedback_toggle_is_atomic_local_and_used_by_generation(self):
        self.assertEqual(self.invoke(), 0)
        status_before = self.status()
        save_feedback(self.root, self.job, "like", toggle=True)
        self.assertEqual(history_at(self.root)[0]["rating"], "like")
        save_feedback(self.root, self.job, "dislike", toggle=True)
        save_feedback(self.root, self.job, "favorite", toggle=True)
        record = history_at(self.root)[0]
        self.assertEqual(record["rating"], "dislike")
        self.assertTrue(record["favorite"])
        save_feedback(self.root, self.job, "dislike", toggle=True)
        self.assertIsNone(history_at(self.root)[0]["rating"])
        save_feedback(self.root, self.job, "like", toggle=True)
        self.assertEqual(self.status(), status_before)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.applied), 1)
        self.assertEqual(self.invoke(job_id=str(uuid4())), 0)
        self.assertEqual(self.calls[-1][1][0]["rating"], "like")
        self.assertTrue(self.calls[-1][1][0]["favorite"])


class BridgeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.job = self.root / "job"
        self.job.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.ref = self.job / "ref.png"
        self.ref.write_bytes(b"synthetic")
        self.id = str(uuid4())
        self.line = json.dumps({"type": "thread.started", "thread_id": self.id}).encode()

    def test_protocol_pins_auth_and_restricts_tools(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        args, prompt = prepare(runtime, self.job, [self.ref], "Director", [], (160, 90))
        self.assertIn('cli_auth_credentials_store="file"', args)
        self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
        self.assertFalse(any(arg.startswith(("default_permissions=", "permissions.parallel_life.")) for arg in args))
        self.assertIn("shell_tool", args)
        self.assertIn("mcp_servers={}", args)
        self.assertIn("--ignore-user-config", args)
        self.assertNotIn("danger-full-access", args)
        self.assertIn("num_last_images_to_include=1", prompt)
        self.assertIn("Leave referenced_image_paths unset", prompt)
        self.assertNotIn(str(self.ref), prompt)
        self.assertEqual(args[args.index("--image")+1], self.ref.name)
        self.assertIn("--ephemeral", args)
        self.assertEqual(thread_id(self.line), self.id)
        with self.assertRaises(GenerationError):
            thread_id(b'{"type":"thread.started","thread_id":"../outside"}')

    def test_connected_native_protocol_with_fake_runner(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        def fake(args, prompt, job, env, timeout):
            self.assertEqual(env["CODEX_HOME"], str(self.home))
            self.assertIn('cli_auth_credentials_store="file"', args)
            self.assertEqual(timeout, 600)
            folder = self.home / "generated_images" / self.id
            folder.mkdir(parents=True)
            Image.new("RGB", (80, 60), "blue").save(folder / "call_1.png")
            (job / "result.json").write_text('{"concept":"Native fixture","imagePrompt":null}')
            return self.id
        result = _native_protocol(runtime, self.job, [self.ref], "Director", [], (160,90), runner=fake)
        self.assertEqual(result.concept, "Native fixture")
        self.assertTrue(result.image.is_file())

    def test_artifact_only_for_owned_thread_and_metadata(self):
        folder = self.home / "generated_images" / self.id
        folder.mkdir(parents=True)
        other = self.home / "generated_images" / str(uuid4())
        other.mkdir()
        (other / "other.png").write_bytes(b"unrelated")
        (folder / "call_1.png").write_bytes(b"synthetic")
        image = copy_artifact(self.home, self.id, self.job, time.time())
        self.assertEqual(image.read_bytes(), b"synthetic")
        (self.job / "result.json").write_text('{"concept":"Test","imagePrompt":null}')
        self.assertEqual(read_result(self.job, image).concept, "Test")
        (self.job / "result.json").write_text('{"concept":"Test","imageFile":"outside"}')
        with self.assertRaises(GenerationError):
            read_result(self.job, image)
        (folder / "call_2.png").write_bytes(b"duplicate")
        with self.assertRaises(GenerationError):
            copy_artifact(self.home, self.id, self.job, time.time())

    def test_reported_style_is_optional_and_sanitized(self):
        image = self.job / "wallpaper.png"
        image.write_bytes(b"synthetic")
        def read(text):
            (self.job / "result.json").write_text(text)
            return read_result(self.job, image).style
        self.assertIsNone(read('{"concept":"C","imagePrompt":null}'))
        self.assertIsNone(read('{"concept":"C","imagePrompt":null,"style":null}'))
        self.assertEqual(read('{"concept":"C","imagePrompt":null,"style":"  Ink wash, cool grey  "}'), "Ink wash, cool grey")
        self.assertIsNone(read('{"concept":"C","imagePrompt":null,"style":"' + "x" * 301 + '"}'))
        self.assertIsNone(read('{"concept":"C","imagePrompt":null,"style":"two\\nlines"}'))
        with self.assertRaises(GenerationError):
            read('{"concept":"C","imagePrompt":null,"style":"ok","extra":1}')

    def test_prompt_and_schema_request_a_style(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        args, prompt = prepare(runtime, self.job, [self.ref], "Director", [], (160, 90))
        schema = json.loads((self.job / "codex-schema.json").read_text())
        self.assertIn("style", schema["required"])
        self.assertIn("style", schema["properties"])
        self.assertIn("Also return style", prompt)
        self.assertIn("actual image-tool prompt", prompt)

    def test_partial_final_metadata_preserves_valid_fields(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        def fake(args, prompt, job, env, timeout):
            folder = self.home / "generated_images" / self.id
            folder.mkdir(parents=True)
            Image.new("RGB", (80, 60), "blue").save(folder / "call_1.png")
            (job / "event-metadata.json").write_text(json.dumps({"imagePrompt": "Earlier prompt", "style": "Earlier style"}))
            (job / "result.json").write_text(json.dumps({"style": "Final style", "concept": None}))
            return self.id
        result = _native_protocol(runtime, self.job, [self.ref], "Director", [], (160,90), runner=fake)
        self.assertEqual(result.style, "Final style")
        self.assertEqual(result.image_prompt, "Earlier prompt")
        self.assertIn("did not return a valid description", result.concept)

    def test_planned_only_metadata_survives_missing_final_without_claiming_actual_style(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        def fake(args, prompt, job, env, timeout):
            folder = self.home / "generated_images" / self.id
            folder.mkdir(parents=True)
            Image.new("RGB", (80, 60), "blue").save(folder / "call_1.png")
            (job / "event-metadata.json").write_text(json.dumps({"plannedImagePrompt": "Plan", "plannedStyle": "Ink"}))
            (job / "result.json").write_text("{broken")
            raise ProcessFailure("timeout", None, self.id)
        result = _native_protocol(runtime, self.job, [self.ref], "Director", [], (160,90), runner=fake)
        self.assertIsNone(result.style)
        self.assertIsNone(result.image_prompt)
        self.assertEqual(result.planned_style, "Ink")
        self.assertEqual(result.planned_image_prompt, "Plan")

    def test_completed_agent_message_metadata_is_retained(self):
        event = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps({"style": "Ink wash", "imagePrompt": "Scene"})}})
        script = "import sys; sys.stdin.read(); print(" + repr(self.line.decode()) + "); print(" + repr(event) + ")"
        run_process([sys.executable, "-c", script], "", self.job, dict(os.environ), 10)
        self.assertEqual(json.loads((self.job / "event-metadata.json").read_text()), {"style": "Ink wash", "imagePrompt": "Scene"})

    def test_subprocess_unicode_and_output_drain(self):
        script = ("import sys; data=sys.stdin.read(); assert data == 'hello \\u0416'; "
                  "print(" + repr(self.line.decode()) + ", flush=True); "
                  "print('x'*2000000); print('y'*2000000,file=sys.stderr)")
        self.assertEqual(run_process([sys.executable, "-c", script], "hello Ж", self.job,
                                     {**os.environ, "PYTHONIOENCODING":"utf-8"}, 10), self.id)

    def test_process_finds_session_after_noise_and_classifies_failure(self):
        error = json.dumps({"type": "turn.failed", "error": {"message": "HTTP 429 private fixture text"}})
        script = ("import sys; sys.stdin.read(); print('diagnostic preamble'); print(" +
                  repr(self.line.decode()) + "); print(" + repr(error) + "); sys.exit(7)")
        with self.assertRaises(ProcessFailure) as caught:
            run_process([sys.executable, "-c", script], "", self.job, dict(os.environ), 10)
        self.assertEqual(caught.exception.diagnostic(), {"category":"quota", "exitCode":7, "sessionStarted":True})
        self.assertEqual(caught.exception.thread, self.id)
        self.assertNotIn("private fixture text", str(caught.exception))

    def test_process_classifies_config_error_before_session(self):
        script = "import sys; sys.stdin.read(); print('error loading config: private path', file=sys.stderr); sys.exit(2)"
        with self.assertRaises(ProcessFailure) as caught:
            run_process([sys.executable, "-c", script], "", self.job, dict(os.environ), 10)
        self.assertEqual(caught.exception.diagnostic(), {"category":"configuration", "exitCode":2, "sessionStarted":False})
        self.assertNotIn("private path", str(caught.exception))

    def test_completed_owned_artifact_recovered_after_process_failure(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        def fake(args, prompt, job, env, timeout):
            folder = self.home / "generated_images" / self.id
            folder.mkdir(parents=True)
            Image.new("RGB", (80, 60), "blue").save(folder / "call_1.png")
            (job / "result.json").write_text('{"concept":"Recovered fixture","imagePrompt":null}')
            raise ProcessFailure("network", 1, self.id)
        result = _native_protocol(runtime, self.job, [self.ref], "Director", [], (160,90), runner=fake)
        self.assertEqual(result.concept, "Recovered fixture")
        self.assertTrue(result.image.is_file())

    def test_owned_image_without_description_is_recovered(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        def fake(args, prompt, job, env, timeout):
            folder = self.home / "generated_images" / self.id
            folder.mkdir(parents=True)
            Image.new("RGB", (80, 60), "blue").save(folder / "call_1.png")
            raise ProcessFailure("timeout", None, self.id)
        result = _native_protocol(runtime, self.job, [self.ref], "Director", [], (160,90), runner=fake)
        self.assertIn("did not return a valid description", result.concept)
        self.assertIsNone(result.image_prompt)
        with Image.open(result.image) as image:
            self.assertEqual(image.size, (80,60))

    def test_retry_only_before_session_on_transport_failure(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        calls = []
        def fake(args, prompt, job, env, timeout):
            calls.append(1)
            if len(calls) < 3:
                raise ProcessFailure("network", 1, None)
            folder = self.home / "generated_images" / self.id
            folder.mkdir(parents=True)
            Image.new("RGB", (80, 60)).save(folder / "call_1.png")
            return self.id
        with patch("parallellife.bridge.retry_pause") as pause:
            result = _native_protocol(runtime, self.job, [self.ref], "Director", [], (160,90),
                                      runner=fake, attempts=5)
        self.assertEqual(len(calls), 3)
        self.assertEqual([call.args[1] for call in pause.call_args_list], [15,30])
        self.assertTrue(result.image.is_file())

    def test_no_retry_after_session_or_quota_error(self):
        runtime = Runtime(Path(sys.executable), self.home, "file", "codex-cli 0.163.0")
        for category, thread in (("network", self.id), ("quota", None), ("timeout", None)):
            with self.subTest(category=category):
                with patch("parallellife.bridge.prepare", return_value=([], "")), \
                        patch("parallellife.bridge.retry_pause") as pause:
                    calls = []
                    def fail(*args):
                        calls.append(1)
                        raise ProcessFailure(category, 1, thread)
                    with self.assertRaises(ProcessFailure):
                        _native_protocol(runtime, self.job, [self.ref], "Director", [], (160,90),
                                         runner=fail, attempts=5)
                    self.assertEqual(len(calls), 1)
                    pause.assert_not_called()

    def test_stalled_process_returns_owned_image_after_grace(self):
        folder = self.home / "generated_images" / self.id
        folder.mkdir(parents=True)
        path = folder / "call_1.png"
        script = ("import sys,time,pathlib; sys.stdin.read(); print(" +
                  repr(self.line.decode()) + ",flush=True); from PIL import Image; Image.new('RGB',(80,60)).save(" +
                  repr(str(path)) + "); time.sleep(20)")
        started = time.monotonic()
        with patch("parallellife.bridge.IMAGE_GRACE_SECONDS", .1):
            self.assertEqual(run_process([sys.executable, "-c", script], "", self.job,
                                         {**os.environ, "CODEX_HOME": str(self.home)}, 10), self.id)
        self.assertLess(time.monotonic() - started, 8)
        self.assertTrue(path.is_file())

    def test_stalled_incomplete_image_does_not_trigger_grace(self):
        folder = self.home / "generated_images" / self.id
        folder.mkdir(parents=True)
        path = folder / "call_1.png"
        script = ("import sys,time,pathlib; sys.stdin.read(); print(" +
                  repr(self.line.decode()) + ",flush=True); pathlib.Path(" +
                  repr(str(path)) + ").write_bytes(b'not a PNG'); time.sleep(20)")
        with patch("parallellife.bridge.IMAGE_GRACE_SECONDS", .1):
            with self.assertRaises(ProcessFailure) as caught:
                run_process([sys.executable, "-c", script], "", self.job,
                            {**os.environ, "CODEX_HOME": str(self.home)}, 3)
        self.assertEqual(caught.exception.category, "timeout")

    def test_timeout_and_cancel(self):
        args = [sys.executable, "-c", "import time; time.sleep(20)"]
        start = time.monotonic()
        with self.assertRaisesRegex(GenerationError, "timed out"):
            run_process(args, "", self.job, dict(os.environ), 1)
        self.assertLess(time.monotonic() - start, 8)
        timer = threading.Timer(.2, lambda: (self.job / "cancel.request").touch())
        timer.start()
        try:
            with self.assertRaises(Cancelled):
                run_process(args, "", self.job, dict(os.environ), 10)
        finally:
            timer.join()


if __name__ == "__main__":
    unittest.main()
