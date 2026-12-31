"""Tests for AcmClassIsValid."""

import pytest

from qa.checks.base import MissingDataError
from qa.checks.models import QaDataRegistry, Result, Disposition
from qa.checks import generic
from qa.checks.metadata.acm_class import AcmClassIsValid


def sub_result(result: Result, name: str) -> Result:
    assert result.results is not None
    return next(r for r in result.results if r.check_config["name"] == name)


class TestAcmClassIsValid:
    def test_pass_normal(self):
        assert AcmClassIsValid.check("F.2.2").passed

    def test_none_is_ignored(self):
        result = AcmClassIsValid.check(None)
        assert not result.passed
        assert result.disposition == Disposition.OK
        assert result.message == ""
        assert result.results is not None
        assert len(result.results) == 1
        assert result.results[0].check_config["name"] == "field_is_not_empty"

    def test_empty_is_ignored(self):
        result = AcmClassIsValid.check("")
        assert not result.passed
        assert result.disposition == Disposition.OK
        assert result.message == ""
        assert result.results is not None
        assert len(result.results) == 1
        assert result.results[0].check_config["name"] == "field_is_not_empty"

    def test_pass_semicolon_separated_list(self):
        assert AcmClassIsValid.check("F.2.2; I.2.7").passed

    def test_fail_comma_separated_list(self):
        """check() takes the value as given; cleanup() is what turns commas into semicolons."""
        result = AcmClassIsValid.check("F.2.2, I.2.7")
        assert not result.passed
        assert not sub_result(result, "does_not_contain_comma").passed

    def test_warn_too_long(self):
        result = AcmClassIsValid.check("x" * 161)
        assert not result.passed
        assert not sub_result(result, "not_too_long").passed

    def test_pass_at_max_length(self):
        assert sub_result(AcmClassIsValid.check("x" * 160), "not_too_long").passed

    def test_reject_over_255(self):
        result = AcmClassIsValid.check("x" * 256)
        assert result.disposition == Disposition.REJECT
        assert result._messages(Disposition.REJECT) == "Too long: must be 255 characters or fewer."

    def test_only_warn_at_255(self):
        assert AcmClassIsValid.check("x" * 255).disposition == Disposition.WARN

    def test_fail_contains_url(self):
        result = AcmClassIsValid.check("https://example.com/F.2.2")
        assert not result.passed
        assert not sub_result(result, "does_not_contain_url").passed

    def test_fail_contains_doi(self):
        result = AcmClassIsValid.check("doi:10.1103/F.2.2")
        assert not result.passed
        assert not sub_result(result, "does_not_contain_doi").passed

    def test_warn_space_separated_invalid_format(self):
        result = AcmClassIsValid.check("abc def")
        assert not result.passed
        assert sub_result(result, "does_not_contain_comma").passed
        assert not sub_result(result, "acm_class_has_valid_format").passed

    def test_pass_valid_format_with_subclass(self):
        assert AcmClassIsValid.check("I.2.7").passed

    def test_pass_valid_format_no_subclass(self):
        assert AcmClassIsValid.check("F.2").passed

    def test_pass_valid_format_m_general(self):
        assert AcmClassIsValid.check("D.m").passed

    def test_pass_valid_format_lowercase_subsubclass(self):
        assert AcmClassIsValid.check("I.2.7.a").passed

    def test_warn_invalid_letter(self):
        result = AcmClassIsValid.check("Z.2.2")
        assert not result.passed
        assert not sub_result(result, "acm_class_has_valid_format").passed

    def test_warn_missing_period(self):
        result = AcmClassIsValid.check("F22")
        assert not result.passed
        assert not sub_result(result, "acm_class_has_valid_format").passed

    def test_warn_one_invalid_entry_in_list(self):
        result = AcmClassIsValid.check("F.2.2; not-a-class")
        assert not result.passed
        assert not sub_result(result, "acm_class_has_valid_format").passed

    @pytest.mark.parametrize(
        "value, named",
        [("F.2.2; I.2.7; Q.1", "'Q.1'"), ("Q.1; F.2.2; xyz", "'Q.1', 'xyz'")],
    )
    def test_the_format_message_names_each_bad_class(self, value, named):
        message = sub_result(AcmClassIsValid.check(value), "acm_class_has_valid_format").message
        assert (
            message
            == f"Contains an ACM class that doesn't match the expected format (e.g. 'F.2.2' or 'I.2.7'): {named}."
        )

    def test_the_format_message_names_no_class_for_an_empty_one(self):
        message = sub_result(AcmClassIsValid.check("F.2.2;;I.2.7"), "acm_class_has_valid_format").message
        assert message == generic.AcmClassHasValidFormat.failure_message

    @pytest.mark.parametrize("value", ["F.2.\u0662", "F.\u0662", "F.2.2.\u0661"])
    def test_warn_non_ascii_digit(self, value):
        """Submit 1.5 refused any character outside ASCII (arXiv::Form::Base::check_non_ascii)."""
        assert not sub_result(AcmClassIsValid.check(value), "acm_class_has_valid_format").passed

    def test_all_sub_checks_run_on_valid(self):
        result = AcmClassIsValid.check("F.2.2")
        assert result.results is not None
        assert len(result.results) == len(AcmClassIsValid._checks)

    def test_missing_metadata_raises(self):
        with pytest.raises(MissingDataError):
            AcmClassIsValid().run(QaDataRegistry())

    def test_result_has_check_metadata(self):
        result = AcmClassIsValid.check("F.2.2")
        assert result.check_config["name"] == "acm_class_is_valid"
        assert result.check_config["id"] == 900
        assert result.check_config["version"] == "1.0.0"


class TestCleanup:
    def test_strips_and_uppercases(self):
        assert AcmClassIsValid.cleanup("  f.2.2  ") == "F.2.2"

    def test_uppercases_only_the_leading_letter_of_each_class(self):
        assert AcmClassIsValid.cleanup("i.2.7; f.2.2.a") == "I.2.7; F.2.2.a"

    def test_keeps_the_case_of_free_text_starting_a_segment(self):
        assert AcmClassIsValid.cleanup("F.2.2; see also") == "F.2.2; see also"
        assert AcmClassIsValid.cleanup("F.2.2; amortized analysis") == "F.2.2; amortized analysis"

    def test_keeps_lowercase_subsubclass_valid(self):
        assert AcmClassIsValid.cleanup("F.2.2.a") == "F.2.2.a"
        assert AcmClassIsValid.check(AcmClassIsValid.cleanup("F.2.2.a")).passed

    def test_drops_trailing_semicolons(self):
        # As Submit 1.5's Perl split, which drops trailing empty fields.
        assert AcmClassIsValid.cleanup("F.2.2; I.2.7;") == "F.2.2; I.2.7"
        assert AcmClassIsValid.check(AcmClassIsValid.cleanup("F.2.2; I.2.7; ")).passed

    def test_keeps_an_empty_class_between_semicolons_invalid(self):
        assert not AcmClassIsValid.check(AcmClassIsValid.cleanup("F.2.2;;I.2.7")).passed

    @pytest.mark.parametrize(
        "value, repaired",
        [("h5.1", "H.5.1"), ("k1", "K.1"), ("d.m", "D.m"), ("F.2.2..; I.2.7", "F.2.2; I.2.7")],
    )
    def test_repairs_classes_submit_1_5_refused(self, value, repaired):
        # Submit 1.5 refused these (Metadata.pm:164-166); each repair is a valid class.
        assert AcmClassIsValid.cleanup(value) == repaired
        assert AcmClassIsValid.check(repaired).passed

    def test_strips_acm_class_prefix(self):
        assert AcmClassIsValid.cleanup("ACM-class: F.2.2") == "F.2.2"

    @pytest.mark.parametrize("value", ["F.2.2, I.2.7", "F.2.2,I.2.7", "F.2.2, I.2.7,"])
    def test_converts_commas_to_semicolons(self, value):
        # As Submit 1.5 (arXiv::Form::Submit::Metadata::validate_acm_class).
        assert AcmClassIsValid.cleanup(value) == "F.2.2; I.2.7"
        assert AcmClassIsValid.check(AcmClassIsValid.cleanup(value)).passed

    @pytest.mark.parametrize("value", ["f\u0662.2", "F\u0662.2"])
    def test_leaves_a_non_ascii_digit_after_the_class_letter_as_typed(self, value):
        assert AcmClassIsValid.cleanup(value) == value

    def test_removes_trailing_period(self):
        assert AcmClassIsValid.cleanup("F.2.2.") == "F.2.2"

    def test_inserts_missing_period(self):
        assert AcmClassIsValid.cleanup("F2.2") == "F.2.2"

    def test_removes_control_chars(self):
        assert AcmClassIsValid.cleanup("F.2.2\x00I.2.7") == "F.2.2 I.2.7"

    def test_removes_unnecessary_space_in_parens(self):
        assert AcmClassIsValid.cleanup("F.2.2 ( see also )") == "F.2.2 (see also)"
