import json
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "Scripts")))

import english_short_generator as quiz_generator
from english_short_generator import normalize_google_sheet_csv_url, resolve_branding_asset, load_visible_brand_frame, find_music_files
import hired_short_generator
import interview_short_generator
import make_schedule_rows
import paragraph_short_generator
import update_content_sheet_status
import Wrong_right_short_generator
import idiom_short_generator
import tts_helper
import word_short_generator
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
        settings = {"voice_en": "voice-en-a"}
        with patch.object(hired_short_generator, "find_voice_file", return_value="existing-phrase.mp3"), \
                patch.object(hired_short_generator.tts_helper, "speak",
                             side_effect=["clip-a.mp3", "clip-b.mp3", "clip-c.mp3", "clip-d.mp3", "clip-e.mp3"]):
            voice = hired_short_generator.tts_voice_for_video(
                {}, hired_short_generator.HR_DEFAULTS, settings
            )

        self.assertEqual(len(voice["clips"]), 5)
        self.assertEqual(voice["clips"][0]["file"], "clip-a.mp3")
        self.assertEqual(voice["clips"][-1]["file"], "clip-e.mp3")

    def test_hired_tts_reads_csv_content_and_schedules_narration_without_overlap(self):
        settings = {"enabled": True, "voice_en": "voice-en-a"}
        hired_conf = hired_short_generator.copy.deepcopy(hired_short_generator.HR_DEFAULTS)
        row = {
            "question": "Why should we hire you?",
            "answer_a": "I work hard.",
            "answer_b": "I improved sales by 30%.",
            "winner": "B",
            "reason": "B gives a measurable result.",
            "weak_point": "A does not show evidence.",
        }
        spoken = []
        countdown_digits = [3, 2, 1]

        def fake_speak(text, _settings):
            spoken.append(text)
            return f"tts-{len(spoken)}.mp3"

        with patch.dict(hired_short_generator.eg.CONFIG, {"countdown": {"digits": countdown_digits}}), \
                patch.object(hired_short_generator.tts_helper, "speak", side_effect=fake_speak), \
                patch.object(hired_short_generator, "decode_audio",
                             return_value=np.zeros(hired_short_generator.eg.SAMPLE_RATE)):
            voice = hired_short_generator.tts_voice_for_video({}, hired_conf, settings, row=row)

        self.assertIn(row["question"], spoken)
        self.assertIn("Candidate A says: " + row["answer_a"], spoken)
        self.assertIn("Candidate B says: " + row["answer_b"], spoken)
        self.assertIn(row["reason"], spoken)
        self.assertIn("Avoid this: " + row["weak_point"], spoken)
        self.assertEqual(len(voice["clips"]), 11)

        for scene in ("question", "verdict"):
            clips = sorted((clip for clip in voice["clips"] if clip["scene"] == scene),
                           key=lambda clip: clip["at"])
            self.assertTrue(all(left["at"] + 1 <= right["at"]
                                for left, right in zip(clips, clips[1:])))
        self.assertGreater(
            hired_conf["_timings"]["verdict"]["follow"],
            hired_conf["_timings"]["verdict"]["why"],
        )
        self.assertGreaterEqual(
            hired_conf["durations"][0],
            hired_conf["countdown_start"] + len(countdown_digits),
        )

    def test_wrong_right_why_cue_uses_configured_short_gap(self):
        conf = {
            "durations": [5.5, 8.0],
            "countdown_start": 2.0,
            "voice": {
                "enabled": True,
                "folder": "",
                "files": {
                    "dont_say_this": None,
                    "can_you_fix_it": None,
                    "instead_say_this": None,
                    "why": "why.mp3",
                },
                "gap": 0.1,
            },
        }
        row = {
            "correct_audio": "answer.mp3",
            "explanation": "A reason.",
        }
        with patch.dict(Wrong_right_short_generator.eg.CONFIG, {"countdown": {"digits": [3, 2, 1]}}), \
                patch.object(Wrong_right_short_generator, "find_voice_file",
                          side_effect=lambda _folder, name: name), \
                patch.object(Wrong_right_short_generator, "decode_audio",
                             return_value=np.zeros(Wrong_right_short_generator.eg.SAMPLE_RATE)):
            Wrong_right_short_generator.plan_row(row, conf)

        answer_start, why_start = [clip[0] for clip in Wrong_right_short_generator.PLAN["clips"]]
        self.assertAlmostEqual(why_start - (answer_start + 1.0), 0.1)

    def test_source_sheet_status_adds_column_and_marks_nonempty_rows(self):
        class FakeResponse:
            def json(self):
                return {"values": [["question", "answer"], ["Q?", "A."], ["", ""]]}

        class FakeApi:
            def __init__(self):
                self.calls = []

            def request(self, method, url, **kwargs):
                self.calls.append((method, url, kwargs))
                return FakeResponse()

        api = FakeApi()
        marked = update_content_sheet_status.update_tab_status(api, "sheet-id", "Quiz")

        self.assertEqual(marked, 1)
        writes = [call for call in api.calls if call[0] == "PUT"]
        self.assertEqual(len(writes), 2)
        self.assertIn("C1", writes[0][1])
        self.assertEqual(writes[0][2]["json"]["values"], [["status"]])
        self.assertIn("C2%3AC3", writes[1][1])
        self.assertEqual(
            writes[1][2]["json"]["values"],
            [["content created by script"], [""]],
        )

    def test_source_status_routes_configured_sheet_gids_to_tabs(self):
        source_sections = {
            "data_source": ("url", 0),
            "word": ("sheet_url", 1),
            "idiom": ("sheet_url", 2),
            "wrongright": ("sheet_url", 3),
            "interview": ("sheet_url", 4),
            "paragraph": ("sheet_url", 5),
            "hired": ("sheet_url", 6),
        }
        config = {}
        for section, (url_key, gid) in source_sections.items():
            config[section] = {
                url_key: f"https://docs.google.com/spreadsheets/d/sheet-id/edit?gid={gid}#gid={gid}"
            }

        class FakeResponse:
            def __init__(self, value):
                self.value = value

            def json(self):
                return self.value

        class FakeApi:
            def __init__(self):
                self.calls = []

            def request(self, method, url, **kwargs):
                self.calls.append((method, url, kwargs))
                if method == "GET" and url.endswith("/sheet-id"):
                    return FakeResponse({
                        "sheets": [
                            {"properties": {"sheetId": gid, "title": f"Tab {gid}"}}
                            for gid in range(7)
                        ]
                    })
                if method == "GET":
                    return FakeResponse({"values": [["question", "status"], ["Q?", ""]]})
                return FakeResponse({})

        api = FakeApi()
        update_content_sheet_status.mark_source_sheets(api, config)

        tab_reads = [call[1] for call in api.calls if call[0] == "GET" and "/values/" in call[1]]
        self.assertEqual(len(tab_reads), 7)
        for gid in range(7):
            self.assertIn(f"Tab%20{gid}", tab_reads[gid])

    def test_schedule_rows_use_first_contiguous_empty_range(self):
        occupied_rows = {2, 3, 4, 5, 6, *range(1001, 1013)}

        self.assertEqual(make_schedule_rows.first_available_row(occupied_rows, 12), 7)
        self.assertEqual(make_schedule_rows.first_available_row({2, 3, 5}, 2), 6)
        self.assertEqual(make_schedule_rows.first_available_row(set(), 2), 2)

    def test_paragraph_tts_cache_detects_changed_text_voice_or_rate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            audio_path = os.path.join(temp_dir, "001.mp3")
            manifest_path = paragraph_short_generator.tts_manifest_path(audio_path)
            signature = paragraph_short_generator.tts_signature("Old paragraph", "en-IN-NeerjaNeural", "-5%")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                json.dump(signature, handle)

            self.assertTrue(paragraph_short_generator.tts_cache_matches(
                audio_path, "Old paragraph", "en-IN-NeerjaNeural", "-5%"
            ))
            self.assertFalse(paragraph_short_generator.tts_cache_matches(
                audio_path, "New paragraph", "en-IN-NeerjaNeural", "-5%"
            ))
            self.assertFalse(paragraph_short_generator.tts_cache_matches(
                audio_path, "Old paragraph", "en-US-AriaNeural", "-5%"
            ))
            self.assertFalse(paragraph_short_generator.tts_cache_matches(
                audio_path, "Old paragraph", "en-IN-NeerjaNeural", "+0%"
            ))

            os.remove(manifest_path)
            self.assertIsNone(paragraph_short_generator.tts_cache_matches(
                audio_path, "Old paragraph", "en-IN-NeerjaNeural", "-5%"
            ))

    def test_interview_tts_replaces_fixed_phrase_files_per_video(self):
        settings = {"voice_en": "voice-en-a"}
        voice_config = {"voice": {"folder": "voice", "files": {"dont_say_this": "recorded_phrase.mp3"}}}
        with patch.object(interview_short_generator.tts_helper, "speak", return_value="video-phrase.mp3"):
            voice = interview_short_generator.tts_voice_for_video(voice_config, settings)

        self.assertEqual(voice["files"]["dont_say_this"], "video-phrase.mp3")

    def test_tts_phrases_use_video_voice_and_replace_fixed_clip(self):
        settings = {"voice_en": "voice-en-a"}
        voice = {"clips": [{"file": "Audio/Voice/Quiz/choose_answer.mp3"}]}
        with patch.object(tts_helper, "speak", return_value="Audio/TTS/choose_answer.mp3") as speak:
            paths = tts_helper.synthesize_phrases(settings, {"choose_answer": "Choose the answer!"})
            selected = tts_helper.apply_phrase_audio(voice, paths)

        speak.assert_called_once_with("Choose the answer!", settings)
        self.assertEqual(selected["clips"][0]["file"], "Audio/TTS/choose_answer.mp3")
        self.assertEqual(selected["clips"][0]["_tts_phrase_key"], "choose_answer")
        self.assertEqual(voice["clips"][0]["file"], "Audio/Voice/Quiz/choose_answer.mp3")

    def test_wrong_right_phrases_use_per_video_audio_paths(self):
        opts = {
            "enabled": True,
            "phrases": {"dont_say_this": "Don't say this!"},
            "read_wrong": False,
            "read_correct": False,
            "read_explanation": False,
            "read_example": False,
        }
        conf = {"voice": {"enabled": True, "files": {"dont_say_this": "recorded_clip"}}}
        with patch.object(Wrong_right_short_generator.tts_helper, "settings", return_value=opts), \
                patch.object(Wrong_right_short_generator.tts_helper, "for_video", return_value=opts), \
                patch.object(Wrong_right_short_generator.tts_helper, "synthesize_phrases",
                             return_value={"dont_say_this": "Audio/TTS/row-voice.mp3"}):
            Wrong_right_short_generator.attach_tts({}, conf)

        self.assertEqual(conf["voice"]["files"]["dont_say_this"], "Audio/TTS/row-voice.mp3")

    def test_quiz_uses_no_tts_gaps_and_shows_follow_block_during_outro(self):
        config = {
            "video": {"durations": [2.0, 2.0]},
            "countdown": {"digits": [3], "start_at": 0.5},
            "english": {"tts": {"gap": 0.0}},
        }
        settings = {
            "enabled": True,
            "gain": 1.0,
            "effects_scale": 0.5,
            "music_duck": 0.45,
            "clips": [],
        }
        audio = (np.zeros(4410), 0.1)
        row = {
            "_voice_settings": settings,
            "_tts_audio": {
                "question": "question.mp3",
                "options": ["option_a.mp3", "option_b.mp3", "option_c.mp3"],
                "correct": "correct.mp3",
                "explanation": "explanation.mp3",
            },
        }
        with patch.object(quiz_generator, "CONFIG", config), \
                patch.object(quiz_generator, "_quiz_clip", return_value=audio) as cue_clip, \
                patch.object(quiz_generator, "_quiz_audio", return_value=audio), \
                patch.object(quiz_generator, "plan_voice", return_value={"clips": []}):
            quiz_generator.prepare_quiz_voice(row)

        choose_start = quiz_generator.QUIZ_VOICE_PLAN["clips"][0][0]
        clips = quiz_generator.QUIZ_VOICE_PLAN["clips"]
        question_start = clips[1][0]
        answer_is_start = clips[5][0]
        correct_start = clips[6][0]
        why_start = clips[7][0]
        outro_start = quiz_generator.QUIZ_VOICE_PLAN["clips"][-1][0]
        self.assertAlmostEqual(question_start - choose_start - audio[1], 0.0)
        self.assertAlmostEqual(answer_is_start, config["video"]["durations"][0])
        self.assertAlmostEqual(correct_start - answer_is_start - audio[1], 0.0)
        self.assertAlmostEqual(why_start - correct_start - audio[1], 0.0)
        self.assertEqual(cue_clip.call_args_list[-1].args[1], "outro")
        self.assertAlmostEqual(quiz_generator.QUIZ_FOLLOW_DELAY, outro_start - config["video"]["durations"][0])
        self.assertGreater(config["video"]["durations"][1] - 1 / 30,
                           quiz_generator.QUIZ_FOLLOW_DELAY + 0.15)

    def test_quiz_tts_says_option_letters(self):
        config = {
            "english": {
                "voice": {"enabled": True, "clips": []},
                "tts": {"enabled": True, "read_options": True},
            },
        }
        settings = {
            "enabled": True,
            "voice_en": "en-IN-NeerjaNeural",
            "phrases": {},
            "read_options": True,
            "read_question": False,
            "read_correct": False,
            "read_explanation": False,
            "read_example": False,
        }
        row = {
            "option_a": "apple",
            "option_b": "banana",
            "option_c": "cherry",
            "correct_option": "A",
            "question_audio": "",
            "option_a_audio": "",
            "option_b_audio": "",
            "option_c_audio": "",
            "correct_audio": "",
            "explanation_audio": "",
            "example_audio": "",
        }
        with patch.object(quiz_generator, "CONFIG", config), \
                patch.object(quiz_generator.tts_helper, "settings", return_value=settings), \
                patch.object(quiz_generator.tts_helper, "for_video", return_value=settings), \
                patch.object(quiz_generator.tts_helper, "synthesize_phrases", return_value={}), \
                patch.object(quiz_generator.tts_helper, "speak", return_value="option.mp3") as speak:
            quiz_generator.attach_quiz_tts(row)

        self.assertEqual(
            [call.args[0] for call in speak.call_args_list],
            ["A. apple", "B. banana", "C. cherry"],
        )

    def test_quiz_option_words_are_brown_and_letters_remain_blue(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        config = quiz_generator.apply_script_overrides(
            quiz_generator.load_config(os.path.join(project_root, "config.json")),
            "english",
        )
        with patch.object(quiz_generator, "CONFIG", {}), \
                patch.object(quiz_generator, "COL", {}), \
                patch.object(quiz_generator, "W", 1080), \
                patch.object(quiz_generator, "H", 1920), \
                patch.object(quiz_generator, "S", 3.0), \
                patch.object(quiz_generator, "FONT_DIRS", [os.path.join(project_root, "fonts")]):
            quiz_generator.configure(config)
            scene = quiz_generator.build_question_scene(
                {
                    "question": "Choose the fruit.",
                    "option_a": "apple",
                    "option_b": "banana",
                    "option_c": "cherry",
                },
                quiz_generator.make_base(),
            )

        card = next(
            anim.sprite for anim in scene.anims
            if isinstance(anim, quiz_generator.Anim)
            and anim.sprite.size == (quiz_generator.P(312), quiz_generator.P(62))
        )
        option_brown = tuple(config["colors"]["option_text"]) + (255,)
        option_navy = tuple(config["colors"]["navy"]) + (255,)
        pixels = card.load()
        self.assertTrue(any(
            pixels[x, y] == option_brown
            for x in range(card.width)
            for y in range(card.height)
        ))
        self.assertTrue(any(
            pixels[x, y] == option_navy
            for x in range(quiz_generator.P(18), quiz_generator.P(50))
            for y in range(quiz_generator.P(12), quiz_generator.P(50))
        ))

    def test_quiz_long_options_wrap_and_make_room_for_countdown(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        config = quiz_generator.apply_script_overrides(
            quiz_generator.load_config(os.path.join(project_root, "config.json")),
            "english",
        )
        with patch.object(quiz_generator, "CONFIG", {}), \
                patch.object(quiz_generator, "COL", {}), \
                patch.object(quiz_generator, "W", 1080), \
                patch.object(quiz_generator, "H", 1920), \
                patch.object(quiz_generator, "S", 3.0), \
                patch.object(quiz_generator, "FONT_DIRS", [os.path.join(project_root, "fonts")]):
            quiz_generator.configure(config)
            scene = quiz_generator.build_question_scene(
                {
                    "question": "Which sentence is grammatically correct?",
                    "option_a": "I would appreciate it if you could send me the revised schedule before the meeting tomorrow afternoon.",
                    "option_b": "Please send the schedule tomorrow.",
                    "option_c": "The meeting is tomorrow.",
                },
                quiz_generator.make_base(),
            )

        cards = [
            anim for anim in scene.anims
            if isinstance(anim, quiz_generator.Anim)
            and anim.x == quiz_generator.P(24)
            and anim.sprite.size[0] == quiz_generator.P(312)
            and anim.y >= quiz_generator.P(290)
        ]
        countdowns = [
            anim for anim in scene.anims
            if isinstance(anim, quiz_generator.Anim)
            and anim.sprite.size == (quiz_generator.P(60), quiz_generator.P(60))
        ]
        self.assertEqual(len(cards), 3)
        self.assertGreater(cards[0].sprite.height, quiz_generator.P(62))
        self.assertLessEqual(
            cards[-1].y + cards[-1].sprite.height + quiz_generator.P(12),
            countdowns[0].y,
        )

    def test_quiz_long_correct_answer_wraps_before_why_card(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        config = quiz_generator.apply_script_overrides(
            quiz_generator.load_config(os.path.join(project_root, "config.json")),
            "english",
        )
        row = {
            "option_a": "I would appreciate it if you could send me the revised schedule before the meeting tomorrow afternoon.",
            "option_b": "Please send the schedule tomorrow.",
            "option_c": "The meeting is tomorrow.",
            "correct_option": "A",
            "explanation": "Use the correct sentence.",
        }
        with patch.object(quiz_generator, "CONFIG", {}), \
                patch.object(quiz_generator, "COL", {}), \
                patch.object(quiz_generator, "W", 1080), \
                patch.object(quiz_generator, "H", 1920), \
                patch.object(quiz_generator, "S", 3.0), \
                patch.object(quiz_generator, "FONT_DIRS", [os.path.join(project_root, "fonts")]), \
                patch.object(quiz_generator, "build_logo_layer", return_value=None), \
                patch.object(quiz_generator, "build_social_follow_block", return_value=(None, None)):
            quiz_generator.configure(config)
            scene = quiz_generator.build_answer_scene(row, quiz_generator.make_base())

        answer_card = next(
            anim for anim in scene.anims
            if isinstance(anim, quiz_generator.Anim)
            and anim.x == quiz_generator.P(24)
            and anim.y == quiz_generator.P(120)
        )
        why_card = next(
            anim for anim in scene.anims
            if isinstance(anim, quiz_generator.Anim)
            and anim.x == quiz_generator.P(24)
            and anim.y == quiz_generator.P(224)
        )
        self.assertGreater(answer_card.sprite.height, quiz_generator.P(72))
        self.assertLessEqual(
            answer_card.y + answer_card.sprite.height + quiz_generator.P(12),
            why_card.y,
        )

    def test_quiz_tts_trims_silence_at_clip_edges(self):
        sample_rate = quiz_generator.SAMPLE_RATE
        lead = np.zeros(int(sample_rate * 0.2))
        voice = 0.2 * np.sin(2 * np.pi * 440 * np.arange(int(sample_rate * 0.5)) / sample_rate)
        tail = np.zeros(int(sample_rate * 0.3))
        samples = np.concatenate((lead, voice, tail))

        trimmed, seconds = quiz_generator.trim_quiz_audio((samples, len(samples) / sample_rate))

        self.assertLess(seconds, 0.62)
        self.assertGreater(seconds, 0.55)

    def test_word_tts_uses_shorter_pause_between_meaning_languages(self):
        config = {"word": dict(word_short_generator.WORD_DEFAULTS)}
        row = {
            "meaning": "first meaning",
            "meaning_hi": "दूसरा अर्थ",
            "example": "",
            "example_hi": "",
            "_tts_parts": [
                {"scene": "meaning", "path": "meaning-en.mp3"},
                {"scene": "meaning", "path": "meaning-hi.mp3"},
            ],
            "_voice_settings": {"clips": []},
        }
        with patch.object(word_short_generator.eg, "CONFIG", config), \
                patch.object(word_short_generator.tts_helper, "settings", return_value={"gap": 0.1}), \
                patch.object(word_short_generator.eg, "decode_voice_file", return_value=np.zeros(4410)):
            word_short_generator.prepare_word_tts_timing(row)

        first, second = row["_tts_layout"]
        self.assertAlmostEqual(second["at"] - first["at"] - 0.1, 0.1)

    def test_idiom_follow_block_starts_shortly_after_narration(self):
        config = {
            "idiom": dict(idiom_short_generator.IDIOM_DEFAULTS),
            "countdown": {"digits": [3, 2, 1]},
        }
        row = {
            "_tts_parts": [{"scene": "answer", "path": "meaning.mp3", "kind": "read_meaning"}],
            "_voice_settings": {"clips": []},
        }
        with patch.object(idiom_short_generator.eg, "CONFIG", config), \
                patch.object(idiom_short_generator.tts_helper, "settings", return_value={"gap": 0.2}), \
                patch.object(idiom_short_generator.eg, "decode_voice_file", return_value=np.zeros(88200)), \
                patch.object(idiom_short_generator, "IDIOM_FOLLOW_DELAY", 2.3):
            idiom_short_generator.prepare_idiom_tts_timing(row)
            follow_delay = idiom_short_generator.IDIOM_FOLLOW_DELAY

        self.assertAlmostEqual(follow_delay, 2.5)

    def test_tts_selects_one_random_voice_for_a_video(self):
        settings = {
            "voice_en": ["en-IN-NeerjaNeural", "en-US-AriaNeural", "en-GB-SoniaNeural"],
            "voice_hi": "hi-IN-SwaraNeural",
        }
        with patch.object(
            tts_helper.random, "choice",
            side_effect=["en-US-AriaNeural", "en-GB-SoniaNeural"],
        ) as choose:
            first_video = tts_helper.for_video(settings)
            second_video = tts_helper.for_video(settings)

        self.assertEqual(first_video["voice_en"], "en-US-AriaNeural")
        self.assertEqual(second_video["voice_en"], "en-GB-SoniaNeural")
        self.assertEqual(first_video["voice_hi"], "hi-IN-SwaraNeural")
        self.assertEqual(settings["voice_en"], ["en-IN-NeerjaNeural", "en-US-AriaNeural", "en-GB-SoniaNeural"])
        self.assertEqual(choose.call_count, 2)

    def test_run_all_forwards_tts_to_supported_generators(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        runner_path = os.path.join(project_root, "Scripts", "run_all.py")
        spec = importlib.util.spec_from_file_location("content_run_all_tts_test", runner_path)
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)

        calls = []
        with patch.object(runner, "run_script", side_effect=lambda *args: calls.append(args)), \
                patch.object(runner, "clear_existing_videos"):
            for content_type, script_name in (
                ("interview", "interview_short_generator.py"),
                ("paragraph", "paragraph_short_generator.py"),
                ("hired", "hired_short_generator.py"),
            ):
                with patch("sys.argv", ["run_all.py", content_type, "--skip-sync", "--tts"]):
                    runner.main()
                self.assertEqual(calls[-1][0], script_name)
                self.assertIn("--tts", calls[-1])

    def test_run_all_skips_diwali_render_and_sync(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        runner_path = os.path.join(project_root, "Scripts", "run_all.py")
        spec = importlib.util.spec_from_file_location("content_run_all_without_diwali_test", runner_path)
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)

        calls = []
        with patch.object(runner, "run_script", side_effect=lambda *args: calls.append(args)), \
                patch.object(runner, "clear_existing_videos"), \
                patch("sys.argv", ["run_all.py", "all"]):
            runner.main()

        self.assertEqual(calls[0], ("sync_google_sheets.py", "--type", "all", "--exclude-diwali"))
        generated_scripts = [call[0] for call in calls[1:]]
        self.assertNotIn("diwali/diwali_short_generator.py", generated_scripts)
        self.assertEqual(len(generated_scripts), 7)

    def test_run_all_clears_only_top_level_mp4s_in_selected_output(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        runner_path = os.path.join(project_root, "Scripts", "run_all.py")
        spec = importlib.util.spec_from_file_location("content_run_all_cleanup_test", runner_path)
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)

        with tempfile.TemporaryDirectory() as temp_dir:
            quiz_dir = os.path.join(temp_dir, "Quiz")
            idiom_dir = os.path.join(temp_dir, "Idioms")
            nested_dir = os.path.join(quiz_dir, "archive")
            os.makedirs(nested_dir)
            os.makedirs(idiom_dir)
            for path in (
                os.path.join(quiz_dir, "old.mp4"),
                os.path.join(quiz_dir, "keep.png"),
                os.path.join(nested_dir, "nested.mp4"),
                os.path.join(idiom_dir, "other.mp4"),
            ):
                with open(path, "wb") as handle:
                    handle.write(b"test")

            calls = []

            def run_after_cleanup(*args):
                calls.append(args)
                self.assertFalse(os.path.exists(os.path.join(quiz_dir, "old.mp4")))

            with patch.object(runner, "run_script", side_effect=run_after_cleanup), \
                    patch("sys.argv", [
                        "run_all.py", "quiz", "--skip-sync", "--output-root", temp_dir,
                    ]):
                runner.main()

            self.assertTrue(os.path.isfile(os.path.join(quiz_dir, "keep.png")))
            self.assertTrue(os.path.isfile(os.path.join(nested_dir, "nested.mp4")))
            self.assertTrue(os.path.isfile(os.path.join(idiom_dir, "other.mp4")))
            self.assertEqual(calls[0][0], "english_short_generator.py")

    def test_sync_all_can_skip_diwali_without_disabling_standalone_sync(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        sync_path = os.path.join(project_root, "Scripts", "sync_google_sheets.py")
        spec = importlib.util.spec_from_file_location("content_sync_without_diwali_test", sync_path)
        sync = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sync)

        targets = []
        with patch.object(sync, "sync_target", side_effect=lambda *args: targets.append(args)), \
                patch("sys.argv", ["sync_google_sheets.py", "--type", "all", "--exclude-diwali"]):
            sync.main()
        self.assertNotIn("diwali", [target[0] for target in targets])

        targets.clear()
        with patch.object(sync, "sync_target", side_effect=lambda *args: targets.append(args)), \
                patch("sys.argv", ["sync_google_sheets.py", "--type", "diwali"]):
            sync.main()
        self.assertEqual([target[0] for target in targets], ["diwali"])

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
