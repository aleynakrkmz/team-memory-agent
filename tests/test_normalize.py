"""datagen/normalize.py: one written form for words heard right but written differently (WER and title match).
The pairs are the forms Kokoro reads and faster-whisper writes back (docs/audio_condition.md)."""

import pytest

from datagen.normalize import fold_accents, normalize_words
from eval.scorer import desc_similarity

SAME = [
    # accents (Turkish names)
    ("Gözde will do it", "Gozde will do it"), ("Çağrı and Şule", "Cagri and Sule"), ("İrem", "irem"),
    # contractions
    ("I'll send it", "I will send it"), ("we don't know", "we do not know"), ("it's done", "it is done"),
    ("we're gonna ship", "we are going to ship"), ("I can't", "I cannot"),
    # hyphens and compounds
    ("the follow-up", "the follow up"), ("the follow-up", "the followup"), ("the sign-up page", "the signup page"),
    ("log in screen", "login screen"), ("e-mail", "email"), ("front-end work", "frontend work"),
    # dotted acronyms and times
    ("the API docs", "the A.P.I. docs"), ("by 3pm", "by 3 p.m."), ("by 3 PM", "by three pm"),
    # fillers
    ("um, okay so", "okay so"), ("uh we need it", "we need it"),
    # British and American spelling
    ("colour scheme", "color scheme"), ("prioritise the login", "prioritize the login"),
    ("it was cancelled", "it was canceled"),
    # numbers and dates
    ("by the 11th", "by the eleventh"), ("by the 21st", "by the twenty-first"), ("21 tasks", "twenty one tasks"),
    ("in 2026", "in twenty twenty six"), ("in 2026", "in two thousand twenty six"), ("about 120 tests",
    "about a hundred and twenty tests"), ("1,000 users", "one thousand users"), ("3.5 days", "three point five days"),
    ("December 11", "December eleventh"), ("Dec 11th", "December 11"),
    # symbols and spellings
    ("50% done", "fifty percent done"), ("$500", "five hundred dollars"), ("Q&A", "Q and A"),
    ("Okay.", "OK"), ("alright", "all right"),
]

DIFFERENT = [
    ("Fine, the 11th", "Find the 11th"),            # a real mishearing stays an error
    ("Burak", "Burke"),                              # a name heard wrong stays an error
    ("there", "their"),
    ("the 11th of December", "December 11"),         # word order is not changed
    ("one two", "12"),
]


@pytest.mark.parametrize("a,b", SAME)
def test_forms_of_the_same_words_are_equal(a, b):
    assert normalize_words(a) == normalize_words(b)


@pytest.mark.parametrize("a,b", DIFFERENT)
def test_different_words_stay_different(a, b):
    assert normalize_words(a) != normalize_words(b)


def test_raw_words_keep_letters_with_accents_whole():
    assert normalize_words("Gözde, I'll call Çağrı.", canonical_form=False) == ["gözde", "i'll", "call", "çağrı"]
    assert fold_accents("Çağrı Işık") == "Cagri Isik"


def test_title_match_uses_the_same_forms():
    assert desc_similarity("Sign-up page", "Signup page") == 1.0
    assert desc_similarity("Log in screen", "Login screen") == 1.0
    assert desc_similarity("Phase two rollout", "Phase 2 rollout") == 1.0
    assert desc_similarity("E-mail templates", "Email template") == 1.0
    assert desc_similarity("payment API endpoint", "API documentation") < 0.6


def test_stress_sample_wer_counts_only_real_mishearings():
    """samples/audio_stress was written to contain every form above; whisper's transcript of its Kokoro audio is
    in samples/audio_stress_from_audio. What is left after normalization are real errors: names Kokoro's English
    voice said wrong ("Çağrı" -> "Sagri", "Şule" -> "Shul", "İrem" -> "I am") and one word moved across a pause."""
    from datagen.audio import wer_project
    from tests.demo_support import ROOT
    result = wer_project(ROOT / "samples" / "audio_stress", ROOT / "samples" / "audio_stress_from_audio")
    total, raw = result["total"], result["total_raw"]
    assert (total["substitutions"], total["deletions"], total["insertions"]) == (5, 1, 2)
    assert total["wer"] == 0.05 and raw["wer"] > 0.15
