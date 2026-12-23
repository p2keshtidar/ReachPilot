import pytest

from reachpilot.llm.fake import FakeLLM
from reachpilot.profile import TargetProfile, build_profile


def fixed(user: str) -> TargetProfile:
    return TargetProfile(
        mode="sales",
        offer_summary="Webdesign für Restaurants",
        keywords=["Restaurant", "Website"],
        industries=["restaurant"],
        regions=["Frankfurt am Main"],
        roles_to_address=["Inhaber"],
    )


def test_profile_fields_kept_and_mode_forced():
    llm = FakeLLM({TargetProfile: fixed})
    p = build_profile("Ich verkaufe Websites an Restaurants in Frankfurt", "inquiry", llm)
    assert p.mode == "inquiry"
    assert p.industries == ["restaurant"] and p.regions == ["Frankfurt am Main"]
    assert "Restaurants in Frankfurt" in llm.calls[0][1]


def test_empty_description_rejected():
    with pytest.raises(ValueError):
        build_profile("   ", "sales", FakeLLM())


def test_unknown_mode_rejected():
    with pytest.raises(ValueError):
        build_profile("text", "spam", FakeLLM())


def test_profile_text_contains_offer_and_keywords():
    p = fixed("")
    assert "Webdesign" in p.as_text() and "Restaurant" in p.as_text()
