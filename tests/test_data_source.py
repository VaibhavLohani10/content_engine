import json
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "Scripts")))

from english_short_generator import normalize_google_sheet_csv_url, resolve_branding_asset, load_visible_brand_frame, find_music_files
import hired_short_generator
import interview_short_generator
from sync_google_sheets import sync_target


class DataSourceTests(unittest.TestCase):
    def test_google_sheet_edit_url_converts_to_csv_export(self):
        url = "https://docs.google.com/spreadsheets/d/abc123/edit?gid=0#gid=0"
        self.assertEqual(
            normalize_google_sheet_csv_url(url),
            "https://docs.google.com/spreadsheets/d/abc123/export?format=csv&gid=0",
        )

    def test_hired_sheet_url_is_configured_for_the_correct_tab(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        with open(os.path.join(project_root, "config.json"), encoding="utf-8") as handle:
            config = json.load(handle)

        self.assertEqual(
            normalize_google_sheet_csv_url(config["hired"]["sheet_url"]),
            "https://docs.google.com/spreadsheets/d/11NdbYyFY0GLyv3BpJdOZa0eZcp0cNu6JxtrcIdgI7-4/export?format=csv&gid=230230718",
        )

    def test_interview_tts_creates_missing_question_and_strong_answer_audio(self):
        row = {
            "_line": 2,
            "question": "Tell me about yourself.",
            "weak_answer": "I am hardworking.",
            "strong_answer": "I have two years of experience.",
            "question_audio": "",
            "answer_audio": "recorded_answer.mp3",
        }
        with patch.object(interview_short_generator.tts_helper, "speak", return_value="question.mp3") as speak:
            interview_short_generator.attach_tts(row, {"enabled": True})

        speak.assert_called_once_with(row["question"], {"enabled": True})
        self.assertEqual(row["question_audio"], "question.mp3")
        self.assertEqual(row["answer_audio"], "recorded_answer.mp3")
        wr_row = interview_short_generator.to_wr_row(row)
        self.assertEqual(wr_row["wrong_audio"], "question.mp3")
        self.assertEqual(wr_row["correct_audio"], "recorded_answer.mp3")

    def test_hired_tts_generates_configured_voice_phrases(self):
        with patch.object(hired_short_generator.tts_helper, "ensure_phrases") as ensure_phrases:
            hired_short_generator.ensure_tts_phrases({}, hired_short_generator.HR_DEFAULTS)

        phrases = ensure_phrases.call_args.args[2]
        self.assertEqual(phrases["interviewer_asks"], "The interviewer asks...")
        self.assertEqual(phrases["who_gets_the_job"], "Who gets the job? Comment A or B!")
        self.assertEqual(phrases["outro"], "Follow for more interview tips!")

    def test_run_all_forwards_tts_to_supported_generators(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        runner_path = os.path.join(project_root, "Scripts", "run_all.py")
        spec = importlib.util.spec_from_file_location("content_run_all_tts_test", runner_path)
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)

        calls = []
        with patch.object(runner, "run_script", side_effect=lambda *args: calls.append(args)):
            for content_type, script_name in (
                ("interview", "interview_short_generator.py"),
                ("paragraph", "paragraph_short_generator.py"),
                ("hired", "hired_short_generator.py"),
            ):
                with patch("sys.argv", ["run_all.py", content_type, "--skip-sync", "--tts"]):
                    runner.main()
                self.assertEqual(calls[-1][0], script_name)
                self.assertIn("--tts", calls[-1])

    def test_missing_sheet_url_preserves_existing_fallback_csv(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = os.path.join(temp_dir, "fallback.csv")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write("existing data")

            with self.assertRaisesRegex(RuntimeError, "No Google Sheet URL configured"):
                sync_target("test", "", target)

            with open(target, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "existing data")

    def test_branding_asset_lookup_prefers_expected_logo_and_social_locations(self):
        logo_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "branding", "English_Made_Playful_animated.webp"))
        social_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "branding", "social", "logo.webp"))
        self.assertEqual(os.path.normcase(os.path.normpath(resolve_branding_asset("logo", ["branding/English_Made_Playful_animated.webp"]))), os.path.normcase(os.path.normpath(logo_path)))
        self.assertEqual(os.path.normcase(os.path.normpath(resolve_branding_asset("instagram", ["branding/social/logo.webp"]))), os.path.normcase(os.path.normpath(social_path)))

    def test_animated_logo_uses_first_visible_frame(self):
        path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "branding", "English_Made_Playful_animated.webp"))
        frame = load_visible_brand_frame(path)
        self.assertIsNotNone(frame)
        self.assertEqual(frame.mode, "RGBA")
        self.assertIsNotNone(frame.getchannel("A").getbbox())

    def test_run_all_and_sync_cli_expose_diwali(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        run_all_help = subprocess.run([sys.executable, os.path.join(project_root, "run_all.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(run_all_help.returncode, 0)
        self.assertIn("diwali", run_all_help.stdout.lower())
        self.assertIn("interview", run_all_help.stdout.lower())
        self.assertIn("paragraph", run_all_help.stdout.lower())
        self.assertIn("hired", run_all_help.stdout.lower())
        self.assertIn("--tts", run_all_help.stdout.lower())

        sync_help = subprocess.run([sys.executable, os.path.join(project_root, "Scripts", "sync_google_sheets.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(sync_help.returncode, 0)
        self.assertIn("diwali", sync_help.stdout.lower())
        self.assertIn("interview", sync_help.stdout.lower())
        self.assertIn("paragraph", sync_help.stdout.lower())
        self.assertIn("hired", sync_help.stdout.lower())

    def test_wrong_right_preview_is_integrated_with_runners(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        run_all_help = subprocess.run([sys.executable, os.path.join(project_root, "run_all.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(run_all_help.returncode, 0)
        self.assertIn("wrongright", run_all_help.stdout.lower())

        preview_dir = os.path.join(project_root, "Testing", "WrongRightPreview")
        if os.path.exists(preview_dir):
            for name in os.listdir(preview_dir):
                os.remove(os.path.join(preview_dir, name))
        else:
            os.makedirs(preview_dir, exist_ok=True)

        result = subprocess.run(
            [
                sys.executable,
                os.path.join(project_root, "Scripts", "Wrong_right_short_generator.py"),
                "--preview",
                "--limit",
                "1",
                "--output",
                preview_dir,
            ],
            capture_output=True,
            text=True,
            cwd=project_root,
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertTrue(os.path.exists(os.path.join(preview_dir, "preview_001_wrong.png")))
        self.assertTrue(os.path.exists(os.path.join(preview_dir, "preview_001_correct.png")))

    def test_english_generator_accepts_limit(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        preview_dir = os.path.join(project_root, "Testing", "EnglishLimitPreview")
        if os.path.exists(preview_dir):
            for name in os.listdir(preview_dir):
                os.remove(os.path.join(preview_dir, name))
        else:
            os.makedirs(preview_dir, exist_ok=True)

        result = subprocess.run(
            [
                sys.executable,
                os.path.join(project_root, "Scripts", "english_short_generator.py"),
                "--input",
                os.path.join(project_root, "Input", "Quiz", "quiz_questions.csv"),
                "--preview",
                "--limit",
                "1",
                "--output",
                preview_dir,
            ],
            capture_output=True,
            text=True,
            cwd=project_root,
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertTrue(os.path.exists(os.path.join(preview_dir, "preview_001_question.png")))

    def test_music_files_are_discovered_from_a_folder(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        music_dir = os.path.join(project_root, "Audio", "TestMusic")
        os.makedirs(music_dir, exist_ok=True)
        for name in ("track_a.mp3", "track_b.wav"):
            with open(os.path.join(music_dir, name), "wb") as handle:
                handle.write(b"fake")

        files = find_music_files(music_dir)
        self.assertTrue(any(os.path.basename(path).lower().endswith(".mp3") for path in files))
        self.assertTrue(any(os.path.basename(path).lower().endswith(".wav") for path in files))

    def test_diwali_preview_generates_files_using_project_root(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        output_dir = os.path.join(project_root, "Testing", "DiwaliRegression")
        if os.path.exists(output_dir):
            for name in os.listdir(output_dir):
                os.remove(os.path.join(output_dir, name))
        else:
            os.makedirs(output_dir, exist_ok=True)

        result = subprocess.run(
            [sys.executable, os.path.join(project_root, "Scripts", "diwali", "diwali_short_generator.py"), "--preview", "--limit", "1", "--output", output_dir],
            capture_output=True,
            text=True,
            cwd=project_root,
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertTrue(os.path.exists(os.path.join(output_dir, "preview_001_question.png")))
        self.assertTrue(os.path.exists(os.path.join(output_dir, "preview_001_answer.png")))

    def test_diwali_music_uses_single_track_per_video(self):
        module_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "Scripts", "diwali", "diwali_short_generator.py"))
        spec = __import__("importlib.util").util.spec_from_file_location("diwali_single_track_regression", module_path)
        module = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(module)

        self.assertEqual(module.DIWALI_DEFAULTS["sounds"]["music"]["count"], 1)

    def test_diwali_audio_settings_can_disable_all_noise(self):
        module_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "Scripts", "diwali", "diwali_short_generator.py"))
        spec = __import__("importlib.util").util.spec_from_file_location("diwali_audio_regression", module_path)
        module = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(module)

        section = {
            "audio": {
                "volume": 0.1,
                "clock_ticks": False,
                "riser": False,
                "transition_voice": False,
                "intro_tone": False,
                "answer_ding": False,
                "end_tone": False,
            },
            "sounds": {"fireworks": False, "chime": False},
        }

        audio = module.resolve_audio_cfg(section)
        sounds = module.resolve_sound_cfg(section)
        self.assertFalse(audio["clock_ticks"])
        self.assertFalse(audio["riser"])
        self.assertFalse(audio["transition_voice"])
        self.assertFalse(audio["intro_tone"])
        self.assertFalse(audio["answer_ding"])
        self.assertFalse(audio["end_tone"])
        self.assertFalse(sounds["fireworks"])
        self.assertFalse(sounds["chime"])


if __name__ == "__main__":
    unittest.main()
