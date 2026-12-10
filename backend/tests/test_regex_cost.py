"""A caller's regular expression is counted from its text before Postgres compiles it.

The count stands for the automaton Postgres would build, whose size the statement time limit
does not bound. A pattern a version or attribute filter needs is far under the limit; one whose
automaton would take tens or hundreds of megabytes is over it; and the counting itself is quick
however the pattern is written, because it happens on the event loop.
"""

import time

import pytest

from app.core.regex_cost import REGEX_COST_LIMIT, RegexSyntaxNotCounted, regex_cost

ORDINARY = [
    r"^15\.6",
    r"^1[34]\.",
    r"^15\.[0-6](\.\d+)?$",
    r"\d{1,3}",
    r"^(14|15)\.",
    r"^(\d+\.){2}\d+( \(\w+\))?$",
    r"^(\d{3,}.*|[2-9]\d.*|1[3-9].*|12\.[4-9].*)$",
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    r"^[a-f0-9]{128}$",
    r"^Mac(Book(Pro|Air)?|mini|Pro|Studio)\d+,\d+$",
    r"\y(pilot|secondary|production)\y",
    r"(^|,)\s*finance\s*($|,)",
    r"^(?!.*\ybeta\y)(?!.*\yrc\d*\y).*$",
    r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$",
    r".{0,255}",
    "|".join(f"building-{number:02d}" for number in range(21)),
]
# What each asked of one Postgres 17 backend when it was compiled, before any of them was refused.
COSTLY = [
    "((.?){35}){35}",  # 95 MB, and still compiling at the five-second limit
    "((.?){40}){40}",  # 145 MB
    "^((.?){30}){30}$",  # 65 MB, then 10 MB kept by the connection
    "(((.?){255}){255}){255}",
    "(.?){200}x",
    r"\ya?" * 17,  # 146 MB in 145 ms with no counted repeat: word boundaries that can meet
    r"(\ya?)*" * 12,  # 189 MB
    r"(^|$)a?" * 16,  # 30 MB, then an allocation Postgres refuses with an internal error
    r"(\m|\M)a?" * 16,  # 73 MB
    "(a?)" + "".join(rf"(\{group}\{group})" for group in range(1, 13)),  # 230 MB: each group repeats the one before
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" + r"\w?" * 64,  # 2 MB kept by each connection
    r"((([\w]{255}){2,5}){255}){0}",  # 40 MB: Postgres builds the group before `{0}` drops it
    r"(((?:[\w]{255}|[\d]{255}){2,5}){255}){0,0}",  # 125 MB in 50 ms
]


@pytest.mark.parametrize("pattern", ORDINARY)
def test_a_pattern_a_version_or_attribute_filter_needs_is_within_the_limit(pattern):
    assert regex_cost(pattern) <= REGEX_COST_LIMIT / 4
    assert regex_cost(pattern, fold_case=True) <= REGEX_COST_LIMIT / 4


@pytest.mark.parametrize("pattern", COSTLY)
def test_a_pattern_whose_automaton_would_be_large_is_over_the_limit(pattern):
    assert regex_cost(pattern) > REGEX_COST_LIMIT
    assert regex_cost(pattern, fold_case=True) > REGEX_COST_LIMIT


def test_optional_parts_in_a_row_cost_their_square_and_a_bounded_repeat_does_not():
    # Any of forty optional parts can follow any earlier one; `.{0,40}` is written out by
    # Postgres as a chain in which each can only follow the one before.
    assert regex_cost("(.?){40}") > 10 * regex_cost(".{0,40}")
    assert regex_cost("(a?){80}") > 3.5 * regex_cost("(a?){40}")
    assert regex_cost("a{80}") < 2.5 * regex_cost("a{40}")


def test_a_class_costs_more_the_more_colours_the_pattern_makes():
    plain = regex_cost(r"(\w?){20}")
    assert regex_cost("abcdefghijklmnop" + r"(\w?){20}") > 4 * plain
    assert regex_cost(r"[a-c][b-d][c-e][d-f]" + r"(\w?){20}") > 4 * plain
    # Folding case makes each letter two characters.
    assert regex_cost("(a?b?c?){20}", fold_case=True) > 1.9 * regex_cost("(a?b?c?){20}")
    assert regex_cost("(?i)(a?b?c?){20}") == regex_cost("(a?b?c?){20}", fold_case=True)


def test_assertions_multiply_only_where_they_can_meet_with_nothing_matched_between():
    # A character between two word boundaries keeps them apart, and so do the anchors at the ends.
    assert regex_cost(r"\ya" * 60) <= REGEX_COST_LIMIT
    assert regex_cost("^" + "a?" * 40 + "$") < 1.2 * regex_cost("a?" * 40)
    assert regex_cost(r"\ya?" * 12) > 30 * regex_cost(r"\ya?" * 6)
    assert regex_cost(r"((^|$)a?){8}") > 30 * regex_cost(r"(^a?$){8}")


def test_a_back_reference_costs_the_group_it_repeats():
    assert regex_cost(r"((a?){40})\1\1") > 2.5 * regex_cost("((a?){40})")
    # The widest group so far stands for whichever group the number names.
    assert regex_cost(r"(a)((b?){40})\1") == regex_cost(r"(a)((b?){40})\2")


@pytest.mark.parametrize("zero", ["\u0660", "\u06f0", "\u0966", "\uff10", "\U0001d7ce"])
@pytest.mark.parametrize("bound", ["{%s}", "{%s,%s}", "{0,%s}"])
def test_a_repeat_count_is_read_only_in_the_digits_postgres_reads(zero, bound):
    # Postgres takes a zero of another script between braces as three characters of text, and
    # compiles the group before it in full (66 MB).
    written = "((.?){30}){30}" + bound.replace("%s", zero)
    assert regex_cost(written) > REGEX_COST_LIMIT
    assert regex_cost(written, fold_case=True) > REGEX_COST_LIMIT


def test_a_count_in_another_script_is_text_and_what_stands_before_a_zero_is_counted_as_built():
    # U+0662 U+0665 U+0665 is 255 in Arabic-Indic digits: six characters to Postgres, not `a{255}`.
    assert regex_cost("a{\u0662\u0665\u0665}") == 6
    assert regex_cost("a{255}") == 255
    assert regex_cost("(a{200}){0}") >= 200
    assert regex_cost("(a{200}){0,0}") >= 200
    assert regex_cost("^15(\\.6){0}$") <= REGEX_COST_LIMIT / 4


@pytest.mark.parametrize("pattern", ["***=15.6", "***:^15", "(?x) 15 \\. 6", "(?q)15.6", "(?b)15\\{1,2\\}", "(?ie)15"])
def test_a_pattern_that_changes_its_own_syntax_is_not_counted(pattern):
    with pytest.raises(RegexSyntaxNotCounted):
        regex_cost(pattern)


@pytest.mark.parametrize(
    "pattern", [r"^15\.(6", "a{2,1}", "[z-a", "(?P<major>15)", "*", r"\9", "a{999999999}", "(" * 255, ")" * 255, "\\"]
)
def test_an_invalid_pattern_is_counted_and_left_for_postgres_to_refuse(pattern):
    assert regex_cost(pattern) <= REGEX_COST_LIMIT


def test_counting_is_quick_however_the_pattern_is_written():
    hostile = [
        "(((.?){255}){255}){255}",
        "a{1,255}" * 31,
        "(a?){255}" * 28,
        r"(((\y){255}){255}){255}",
        "(" * 36 + "a?" + "){255}" * 36,
        r"(\y|^|$)?" * 28,
        "(a?)" + "".join(rf"(\{group}\{group}){{255}}" for group in range(1, 21)),
    ]
    started = time.perf_counter()
    for pattern in hostile:
        assert len(pattern) <= 255
        regex_cost(pattern)
    assert time.perf_counter() - started < 0.5
