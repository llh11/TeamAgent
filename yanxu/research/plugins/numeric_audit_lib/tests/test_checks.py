"""Rule-level tests for the five deterministic checks."""

import pytest

from numeric_audit_lib import audit_document


def _checks(chunks, rule=None, status=None):
    report = audit_document(chunks)
    out = report["checks"]
    if rule is not None:
        out = [c for c in out if c["rule"] == rule]
    if status is not None:
        out = [c for c in out if c["status"] == status]
    return out


def _one(text, rule, kind="text", anchor="A1"):
    return _checks([{"anchor_id": anchor, "kind": kind, "text": text}], rule=rule)


# ---------------------------------------------------------------------------
# 1. sample_size_sum
# ---------------------------------------------------------------------------


class TestSampleSizeSum:
    def test_mismatch_is_flagged_and_anchored(self):
        found = _one("Total N=100, Group A (n=62), Group B (n=49).", "sample_size_sum", anchor="D01_p1_c02")
        assert len(found) == 1
        c = found[0]
        assert c["status"] == "flagged"
        assert c["severity"] == "high"
        assert c["anchor_id"] == "D01_p1_c02"
        assert c["group_sum"] == 111
        assert c["total_n"] == 100
        assert "sum([62, 49]) = 111" in c["observed"]

    def test_consistent_sum_passes(self):
        found = _one("Total N = 100. Group A (n=62) and Group B (n=38).", "sample_size_sum")
        assert len(found) == 1
        assert found[0]["status"] == "passed"
        assert found[0]["severity"] == "info"

    def test_chinese_patterns(self):
        found = _one("共纳入100例，其中实验组62例，对照组49例。", "sample_size_sum")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"
        assert found[0]["group_sum"] == 111

    def test_chinese_consistent(self):
        found = _one("总样本量 N=100，实验组 62 例，对照组 38 例。", "sample_size_sum")
        assert len(found) == 1
        assert found[0]["status"] == "passed"

    def test_single_group_is_not_flagged(self):
        assert _one("Total N=100, Group A (n=62) completed the task.", "sample_size_sum") == []

    def test_generic_n_requires_at_least_two_values(self):
        assert _one("Total N=100; n=23 were excluded.", "sample_size_sum") == []
        found = _one("Total N=100; n=62 in wave one and n=49 in wave two.", "sample_size_sum")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"

    def test_no_total_n_no_check(self):
        assert _one("Group A (n=62), Group B (n=49).", "sample_size_sum") == []


# ---------------------------------------------------------------------------
# 2. percentage_closure
# ---------------------------------------------------------------------------


class TestPercentageClosure:
    def test_sum_112_is_flagged(self):
        found = _one(
            "Group A accounted for 63.0% and Group B accounted for 49.0% of the sample.",
            "percentage_closure",
            anchor="P1",
        )
        assert len(found) == 1
        c = found[0]
        assert c["status"] == "flagged"
        assert c["anchor_id"] == "P1"
        assert c["sum"] == pytest.approx(112.0)
        assert c["deviation"] == pytest.approx(12.0)

    def test_chinese_percentages(self):
        found = _one("两组占比分别为 62.5% 和 49.0%。", "percentage_closure")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"
        assert found[0]["sum"] == pytest.approx(111.5)

    def test_perfect_closure_passes(self):
        found = _one(
            "Group A accounted for 62.0% and Group B accounted for 38.0%, respectively.",
            "percentage_closure",
        )
        assert len(found) == 1
        assert found[0]["status"] == "passed"

    @pytest.mark.parametrize(
        "a,b,status",
        [
            (50.8, 50.7, "passed"),  # 101.5 boundary inside tolerance
            (50.9, 50.7, "flagged"),  # 101.6 outside
            (49.3, 49.2, "passed"),  # 98.5 boundary inside tolerance
            (49.2, 49.2, "flagged"),  # 98.4 outside
        ],
    )
    def test_tolerance_boundaries(self, a, b, status):
        found = _one(f"Group A {a}% and Group B {b}%.", "percentage_closure")
        assert len(found) == 1
        assert found[0]["status"] == status

    def test_three_way_rounding_is_within_tolerance(self):
        found = _one("The proportions were 33.3%, 33.3%, and 33.3%.", "percentage_closure")
        assert len(found) == 1
        assert found[0]["status"] == "passed"

    def test_metric_percentages_are_not_treated_as_distribution(self):
        assert _one("Accuracy was 91.0% and precision was 85.0%.", "percentage_closure") == []

    def test_single_percentage_not_checked(self):
        assert _one("Group A accounted for 63.0% of the sample.", "percentage_closure") == []

    def test_no_distribution_context_not_checked(self):
        assert _one("Scores rose from 40.0% to 55.0% after training.", "percentage_closure") == []


# ---------------------------------------------------------------------------
# 3. grim_consistency
# ---------------------------------------------------------------------------


class TestGrimConsistency:
    def test_inconsistent_mean_is_flagged(self):
        found = _one("For the secondary scale (N = 23), M = 3.45 (SD = 1.02).", "grim_consistency", anchor="G1")
        assert len(found) == 1
        c = found[0]
        assert c["status"] == "flagged"
        assert c["anchor_id"] == "G1"
        assert c["n"] == 23
        assert c["mean"] == pytest.approx(3.45)
        assert c["nearest_valid_mean"] == pytest.approx(3.43)

    @pytest.mark.parametrize("mean", ["3.43", "3.48"])
    def test_valid_neighbours_pass(self, mean):
        found = _one(f"N = 23, M = {mean}", "grim_consistency")
        assert len(found) == 1
        assert found[0]["status"] == "passed"

    def test_n_100_always_consistent_for_two_decimals(self):
        found = _one("For the primary scale (N = 100), the mean score was 4.21 (SD = 0.58).", "grim_consistency")
        assert len(found) == 1
        assert found[0]["status"] == "passed"
        assert found[0]["integer_sum"] == 421

    def test_n_above_100_is_out_of_scope(self):
        assert _one("N = 101, M = 3.45", "grim_consistency") == []

    def test_one_decimal_mean_is_out_of_scope(self):
        assert _one("N = 23, M = 3.4", "grim_consistency") == []

    def test_chinese_grim_pattern(self):
        found = _one("样本量 23，均值 3.45。", "grim_consistency")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"

    def test_participants_pattern(self):
        found = _one("In 23 participants the mean was 3.45.", "grim_consistency")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"

    def test_sd_is_not_mistaken_for_mean(self):
        assert _one("N = 23, SD = 3.45", "grim_consistency") == []


# ---------------------------------------------------------------------------
# 4. pvalue_range
# ---------------------------------------------------------------------------


class TestPvalueRange:
    def test_p_above_one_is_flagged(self):
        found = _one("The difference was significant (p = 1.25).", "pvalue_range", anchor="PV1")
        assert len(found) == 1
        c = found[0]
        assert c["status"] == "flagged"
        assert c["anchor_id"] == "PV1"
        assert c["p_value"] == pytest.approx(1.25)

    def test_negative_p_is_flagged(self):
        found = _one("A negative probability was reported (p = -0.03).", "pvalue_range")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"

    def test_p_above_005_with_significance_claim_is_flagged(self):
        found = _one("Another comparison was significant (p = 0.08).", "pvalue_range")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"
        assert found[0]["claims_significance"] is True

    def test_p_above_005_with_negated_claim_passes(self):
        found = _one("No significant difference was found between groups (p = 0.410).", "pvalue_range")
        assert len(found) == 1
        assert found[0]["status"] == "passed"

    def test_p_above_005_without_claim_passes(self):
        found = _one("The association was weak (p = 0.21).", "pvalue_range")
        assert len(found) == 1
        assert found[0]["status"] == "passed"

    def test_p_below_005_with_claim_passes(self):
        found = _one(
            "The intervention group showed a significant improvement over the control group (p = 0.032).",
            "pvalue_range",
        )
        assert len(found) == 1
        assert found[0]["status"] == "passed"

    def test_p_equal_005_is_not_above_threshold(self):
        found = _one("A significant difference was observed (p = 0.05).", "pvalue_range")
        assert len(found) == 1
        assert found[0]["status"] == "passed"

    def test_p_greater_than_005_with_claim_is_flagged(self):
        found = _one("The groups differed significantly (p > 0.05).", "pvalue_range")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"

    def test_chinese_p_value_forms(self):
        found = _one("两组差异显著（p值为0.08）。", "pvalue_range")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"
        found2 = _one("两组差异有统计学意义（p=0.08）。", "pvalue_range")
        assert len(found2) == 1
        assert found2[0]["status"] == "flagged"
        found3 = _one("两组无显著差异（p=0.21）。", "pvalue_range")
        assert len(found3) == 1
        assert found3[0]["status"] == "passed"

    def test_p_less_than_005_is_valid(self):
        found = _one("The effect was reliable (p < 0.05).", "pvalue_range")
        assert len(found) == 1
        assert found[0]["status"] == "passed"


# ---------------------------------------------------------------------------
# 5. cross_table_text_mismatch
# ---------------------------------------------------------------------------


def _table_chunk(anchor, rows, kind="table"):
    return {
        "anchor_id": anchor,
        "kind": kind,
        "table": rows,
    }


class TestCrossTableTextMismatch:
    def test_text_vs_table_f1_conflict(self):
        chunks = [
            {
                "anchor_id": "TXT1",
                "kind": "text",
                "text": "The proposed model achieved F1 = 0.81 and Accuracy = 91.0% on the test set.",
            },
            _table_chunk("TAB1", [["Metric", "Value"], ["F1", "0.88"], ["Accuracy", "0.91"]]),
        ]
        found = _checks(chunks, rule="cross_table_text_mismatch")
        by_metric = {c["metric"]: c for c in found}
        assert by_metric["f1"]["status"] == "flagged"
        assert by_metric["f1"]["anchor_id"] == "TXT1"
        assert by_metric["f1"]["table_anchor_ids"] == ["TAB1"]
        assert by_metric["f1"]["text_values"] == ["0.81"]
        assert by_metric["f1"]["table_values"] == ["0.88"]
        assert by_metric["accuracy"]["status"] == "passed"

    def test_markdown_table_in_text_chunk(self):
        chunks = [
            {
                "anchor_id": "MD1",
                "text": "On the test set, F1 = 0.81 and Accuracy = 0.91.\n| Metric | Value |\n| F1 | 0.88 |\n| Accuracy | 0.91 |",
            }
        ]
        found = _checks(chunks, rule="cross_table_text_mismatch")
        flagged = [c for c in found if c["status"] == "flagged"]
        passed = [c for c in found if c["status"] == "passed"]
        assert len(flagged) == 1
        assert flagged[0]["metric"] == "f1"
        assert flagged[0]["anchor_id"] == "MD1"
        assert len(passed) == 1
        assert passed[0]["metric"] == "accuracy"

    def test_consistent_percent_vs_fraction_passes(self):
        chunks = [
            {"anchor_id": "TXT2", "text": "Accuracy = 91.0% and F1 = 0.88."},
            _table_chunk("TAB2", [["Metric", "Value"], ["Accuracy", "0.91"], ["F1", "0.88"]]),
        ]
        found = _checks(chunks, rule="cross_table_text_mismatch")
        assert len(found) == 2
        assert all(c["status"] == "passed" for c in found)

    def test_header_table_columns(self):
        chunks = [
            {"anchor_id": "TXT3", "text": "Our model reaches F1 = 0.81 on the test split."},
            _table_chunk("TAB3", [["Model", "F1", "Accuracy"], ["Ours", "0.88", "0.91"]]),
        ]
        found = _checks(chunks, rule="cross_table_text_mismatch")
        flagged = [c for c in found if c["status"] == "flagged"]
        assert len(flagged) == 1
        assert flagged[0]["metric"] == "f1"

    def test_chinese_metric_names(self):
        chunks = [
            {"anchor_id": "TXT4", "text": "所提方法准确率为 88.0%。"},
            _table_chunk("TAB4", [["指标", "数值"], ["准确率", "0.91"]]),
        ]
        found = _checks(chunks, rule="cross_table_text_mismatch")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"
        assert found[0]["metric"] == "accuracy"

    def test_text_only_or_table_only_emits_no_check(self):
        assert _checks([{"anchor_id": "X", "text": "F1 = 0.81."}], rule="cross_table_text_mismatch") == []
        assert (
            _checks(
                [_table_chunk("T", [["Metric", "Value"], ["F1", "0.88"]])],
                rule="cross_table_text_mismatch",
            )
            == []
        )

    def test_separate_table_chunk_in_pipe_text_form(self):
        chunks = [
            {"anchor_id": "TXT5", "text": "Recall = 0.72 on the test set."},
            {"anchor_id": "TAB5", "kind": "table", "text": "| Metric | Value |\n| Recall | 0.80 |"},
        ]
        found = _checks(chunks, rule="cross_table_text_mismatch")
        assert len(found) == 1
        assert found[0]["status"] == "flagged"
        assert found[0]["anchor_id"] == "TXT5"
        assert found[0]["table_anchor_ids"] == ["TAB5"]
