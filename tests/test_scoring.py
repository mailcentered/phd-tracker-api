import pytest

from app.services.scoring import (
    CompetitionInputs, ProfileInputs, SupervisorInputs,
    estimate_applicants, base_odds_from_competition,
    profile_multiplier, supervisor_multiplier, supervisor_evidence_count,
    score_position, infer_uni_tier, infer_field_heat,
)


class TestCompetition:
    def test_elite_draws_more_than_regional(self):
        elite = estimate_applicants(CompetitionInputs(uni_tier="elite"))
        regional = estimate_applicants(CompetitionInputs(uni_tier="regional"))
        assert elite > regional * 3

    def test_unfunded_draws_fewer(self):
        funded = estimate_applicants(CompetitionInputs(funding_type="fully_funded"))
        unfunded = estimate_applicants(CompetitionInputs(funding_type="unfunded"))
        assert unfunded < funded

    def test_hot_field_draws_more(self):
        hot = estimate_applicants(CompetitionInputs(field_heat="very_high"))
        niche = estimate_applicants(CompetitionInputs(field_heat="niche"))
        assert hot > niche * 2

    def test_wide_syndication_increases_pool(self):
        one = estimate_applicants(CompetitionInputs(aggregator_count=1))
        five = estimate_applicants(CompetitionInputs(aggregator_count=5))
        assert five > one

    def test_applying_early_faces_smaller_pool(self):
        day1 = estimate_applicants(CompetitionInputs(days_since_posted=1))
        day30 = estimate_applicants(CompetitionInputs(days_since_posted=30))
        assert day1 < day30

    def test_explicit_count_overrides_estimate(self):
        c = CompetitionInputs(uni_tier="elite", explicit_applicant_count=12)
        assert estimate_applicants(c) == 12.0

    def test_never_below_floor(self):
        c = CompetitionInputs(uni_tier="regional", funding_type="unfunded",
                              field_heat="niche", days_since_posted=1)
        assert estimate_applicants(c) >= 3.0

    def test_bigger_pool_means_worse_base_odds(self):
        small = base_odds_from_competition(10)
        large = base_odds_from_competition(200)
        assert small > large


class TestProfileFit:
    def test_ineligible_is_zero(self):
        p = ProfileInputs(eligible=False, topic_similarity=0.99)
        assert profile_multiplier(p) == 0.0

    def test_unmet_hard_requirement_is_zero(self):
        p = ProfileInputs(meets_hard_requirements=False, topic_similarity=0.99)
        assert profile_multiplier(p) == 0.0

    def test_strong_topic_match_beats_weak(self):
        strong = profile_multiplier(ProfileInputs(topic_similarity=0.95))
        weak = profile_multiplier(ProfileInputs(topic_similarity=0.15))
        assert strong > weak * 3

    def test_publications_help(self):
        with_pub = profile_multiplier(ProfileInputs(has_publications=True))
        without = profile_multiplier(ProfileInputs(has_publications=False))
        assert with_pub > without

    def test_degree_mismatch_penalised(self):
        matched = profile_multiplier(ProfileInputs(degree_match=True))
        mismatched = profile_multiplier(ProfileInputs(degree_match=False))
        assert mismatched < matched

    def test_multiplier_is_bounded(self):
        best = profile_multiplier(ProfileInputs(
            topic_similarity=1.0, method_overlap=1.0, has_publications=True))
        assert best <= 5.0


class TestSupervisor:
    def test_positive_reply_is_strongest_signal(self):
        pos = supervisor_multiplier(SupervisorInputs(reply_state="positive"))
        none = supervisor_multiplier(SupervisorInputs(reply_state="none_yet"))
        assert pos > none * 2

    def test_discouraging_reply_tanks_score(self):
        m = supervisor_multiplier(SupervisorInputs(reply_state="discouraging"))
        assert m < 0.5

    def test_silence_ignored_before_fair_window(self):
        early = supervisor_multiplier(
            SupervisorInputs(reply_state="no_reply", days_since_contact=3))
        assert early == pytest.approx(1.0)

    def test_silence_counts_after_fair_window(self):
        late = supervisor_multiplier(
            SupervisorInputs(reply_state="no_reply", days_since_contact=21))
        assert late < 1.0

    def test_no_recent_intake_penalised(self):
        none_recent = supervisor_multiplier(SupervisorInputs(recent_intake="none_recent"))
        unknown = supervisor_multiplier(SupervisorInputs(recent_intake="unknown"))
        assert none_recent < unknown

    def test_unknown_everything_is_neutral(self):
        assert supervisor_multiplier(SupervisorInputs()) == pytest.approx(1.0)

    def test_evidence_count(self):
        assert supervisor_evidence_count(SupervisorInputs()) == 0
        assert supervisor_evidence_count(SupervisorInputs(
            reply_state="positive", recent_intake="recent",
            supervises_international="yes", group_size=12)) == 4


class TestCombinedScore:
    def test_ineligible_scores_zero_and_explains(self):
        r = score_position(CompetitionInputs(), ProfileInputs(eligible=False),
                           SupervisorInputs())
        assert r.probability == 0.0
        assert r.breakdown["blocked"] is True

    def test_probability_within_bounds(self):
        r = score_position(
            CompetitionInputs(uni_tier="regional", field_heat="niche"),
            ProfileInputs(topic_similarity=1.0, method_overlap=1.0, has_publications=True),
            SupervisorInputs(reply_state="positive", recent_intake="recent",
                             supervises_international="yes", group_size=20))
        assert 0.0 <= r.probability <= 100.0
        assert r.low <= r.probability <= r.high

    def test_elite_uni_scores_lower_than_mid_all_else_equal(self):
        prof = ProfileInputs(topic_similarity=0.8)
        sup = SupervisorInputs()
        elite = score_position(CompetitionInputs(uni_tier="elite"), prof, sup)
        mid = score_position(CompetitionInputs(uni_tier="mid"), prof, sup)
        assert elite.probability < mid.probability

    def test_positive_prof_reply_raises_score(self):
        comp = CompetitionInputs()
        prof = ProfileInputs(topic_similarity=0.7)
        cold = score_position(comp, prof, SupervisorInputs())
        warm = score_position(comp, prof, SupervisorInputs(reply_state="positive"))
        assert warm.probability > cold.probability

    def test_no_supervisor_evidence_gives_low_confidence(self):
        r = score_position(CompetitionInputs(), ProfileInputs(), SupervisorInputs())
        assert r.confidence == "low"

    def test_rich_supervisor_evidence_gives_high_confidence(self):
        r = score_position(
            CompetitionInputs(), ProfileInputs(),
            SupervisorInputs(reply_state="positive", recent_intake="recent",
                             supervises_international="yes"))
        assert r.confidence == "high"

    def test_low_confidence_band_is_wider(self):
        thin = score_position(CompetitionInputs(), ProfileInputs(topic_similarity=0.7),
                              SupervisorInputs())
        rich = score_position(CompetitionInputs(), ProfileInputs(topic_similarity=0.7),
                              SupervisorInputs(reply_state="positive",
                                               recent_intake="recent",
                                               supervises_international="yes"))
        assert (thin.high - thin.low) / thin.probability > (rich.high - rich.low) / rich.probability

    def test_breakdown_exposes_all_factors(self):
        r = score_position(CompetitionInputs(), ProfileInputs(), SupervisorInputs())
        for k in ("estimated_applicants", "base_rate_pct",
                  "profile_multiplier", "supervisor_multiplier"):
            assert k in r.breakdown

    def test_realistic_scores_are_not_absurdly_high(self):
        """A strong candidate at a strong uni should not read as near-certain."""
        r = score_position(
            CompetitionInputs(uni_tier="strong"),
            ProfileInputs(topic_similarity=0.9, method_overlap=0.9,
                          has_publications=True),
            SupervisorInputs(reply_state="positive", recent_intake="recent"))
        assert r.probability < 80.0

    def test_weak_candidate_at_elite_uni_is_near_hopeless(self):
        r = score_position(
            CompetitionInputs(uni_tier="elite", field_heat="very_high"),
            ProfileInputs(topic_similarity=0.2, method_overlap=0.2),
            SupervisorInputs(reply_state="no_reply", days_since_contact=30))
        assert r.probability < 3.0


class TestInference:
    def test_elite_detection(self):
        assert infer_uni_tier("Univ of Oxford") == "elite"
        assert infer_uni_tier("MIT") == "elite"

    def test_strong_detection(self):
        assert infer_uni_tier("Univ of Glasgow") == "strong"
        assert infer_uni_tier("TU Delft") == "strong"

    def test_unknown_defaults_to_mid(self):
        assert infer_uni_tier("Some Regional College") == "mid"

    def test_field_heat_detection(self):
        assert infer_field_heat("Agentic LLM systems for lit review") == "very_high"
        assert infer_field_heat("Deep learning for crop yield") == "high"
        assert infer_field_heat("Wearable stress detection using sensors") == "moderate"
