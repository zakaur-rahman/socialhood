"""GR-49: the drafted brand profile is kept within the AI settings' limits, and the website pages
and captions it reads are picked and bounded."""

from __future__ import annotations

from socialhood.schemas.ai import AiSettingsUpdate, BrandProfileSources
from socialhood.services.brand_profile import BrandProfileOut, bounded, clean, pick_pages

SOURCES = BrandProfileSources(website_pages=1, post_captions=2)


def test_invalid_choices_are_dropped_and_valid_ones_normalised() -> None:
    out = clean(BrandProfileOut(tone=" Playful ", emoji_policy="many"), SOURCES)
    assert out.tone == "playful"
    assert out.emoji_policy is None
    assert out.sources == SOURCES


def test_text_and_lists_are_cut_to_the_settings_limits() -> None:
    raw = BrandProfileOut(
        business_name="  Maple   Bakery " + "x" * 200,
        business_description="word " * 400,
        sign_off="   ",
        do_list=[
            "Mention the daily bake",
            "mention the  daily bake",
            "",
            *[f"do {i}" for i in range(9)],
        ],
        dont_list=["y" * 300],
    )
    out = clean(raw, SOURCES)
    assert out.business_name is not None
    assert out.business_name.startswith("Maple Bakery x")
    assert len(out.business_name) == 80
    assert out.business_description is not None
    assert len(out.business_description) <= 1000
    assert out.sign_off is None
    assert out.do_list == ["Mention the daily bake", "do 0", "do 1", "do 2", "do 3"]
    assert out.dont_list == ["y" * 120]
    # What the web applies passes PUT …/ai-settings' validation.
    AiSettingsUpdate.model_validate(out.model_dump(exclude={"sources"}, exclude_none=True))


def test_home_then_about_pages_come_first() -> None:
    pages = [
        ("https://maple.example/menu", 1, "menu"),
        ("https://maple.example/about-us", 1, "about"),
        ("https://maple.example/", 0, "home"),
        *[(f"https://maple.example/p{i}", 2, f"p{i}") for i in range(10)],
    ]
    picked = pick_pages(pages)
    assert picked[:3] == ["home", "about", "menu"]
    assert len(picked) == 8


def test_texts_are_bounded_each_and_in_total() -> None:
    assert bounded(["  ab  ", "", "cdef", "gh"], each=3, total=6) == ["ab", "cde"]
