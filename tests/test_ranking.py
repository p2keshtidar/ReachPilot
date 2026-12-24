import numpy as np

from reachpilot.agent.research import OrgFacts
from reachpilot.embed import HashEmbedder
from reachpilot.profile import TargetProfile
from reachpilot.ranking import N_FEATURES, Ranker, features, reasons_for, rule_score
from reachpilot.sources.base import Candidate

P = TargetProfile(
    mode="job_application",
    offer_summary="Werkstudent Backend-Entwicklung mit Python",
    keywords=["Python", "Backend"],
    regions=["Frankfurt am Main"],
    exclusions=["Zeitarbeit"],
)
E = HashEmbedder()


def cand(name, city="Frankfurt am Main", title=None):
    return Candidate(name=name, city=city, title=title, source="t", source_url="u")


def test_feature_vector_shape():
    x = features(P, cand("A", title="Werkstudent Python Backend"), None, E)
    assert x.shape == (N_FEATURES,)


def test_exclusion_lowers_score():
    good = features(P, cand("Software GmbH", title="Werkstudent Python Backend"), None, E)
    bad = features(P, cand("Zeitarbeit Plus", title="Werkstudent Python Backend"), None, E)
    assert rule_score(bad) < rule_score(good)


def test_region_and_hiring_raise_score():
    facts = OrgFacts(summary="Softwarefirma", hiring=True, emails=["jobs@x.de"])
    near = features(P, cand("X", title="Python Backend"), facts, E)
    far = features(P, cand("X", city="Hamburg", title="Python Backend"), None, E)
    assert rule_score(near) > rule_score(far)


def test_only_a_measured_distance_says_outside():
    unknown = cand("X", city="Eschborn", title="Python")
    assert not any("Region" in r for r in reasons_for(features(P, unknown, None, E)))
    far = unknown.model_copy(update={"distance_km": 300.0})
    assert "Außerhalb deiner Region" in reasons_for(features(P, far, None, E))


def test_not_fitted_with_few_labels():
    r = Ranker()
    X = np.random.default_rng(0).random((5, N_FEATURES + 4))
    assert r.fit(X, np.array([1, 0, 1, 0, 1])) is False and not r.fitted


def test_learns_separable_preference():
    rng = np.random.default_rng(1)
    pos = np.hstack([np.full((10, N_FEATURES), 0.5), rng.random((10, 4)) + [5, 0, 0, 0]])
    neg = np.hstack([np.full((10, N_FEATURES), 0.5), rng.random((10, 4))])
    r = Ranker()
    assert r.fit(np.vstack([pos, neg]), np.array([1] * 10 + [0] * 10))
    assert r.score(pos[0])[0] > r.score(neg[0])[0]


def test_reasons_are_human_readable():
    x = features(P, cand("Software GmbH", title="Werkstudent Python Backend"), OrgFacts(summary="s", hiring=True), E)
    value, reasons = Ranker().score(np.concatenate([x, np.zeros(4)]))
    assert 0 <= value <= 1 and reasons and all(isinstance(r, str) for r in reasons)
