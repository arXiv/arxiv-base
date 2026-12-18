"""Demographic's account group ids and their taxonomy group ids."""
from arxiv.db.models import Demographic
from arxiv.taxonomy.definitions import GROUPS


def _registered(*columns: str) -> Demographic:
    flags = {column: 0 for _, column in Demographic.GROUP_FLAGS}
    return Demographic(**{**flags, **{column: 1 for column in columns}})


def test_every_group_flag_has_a_taxonomy_group():
    """Each flag in GROUP_FLAGS gives a key of the taxonomy's GROUPS."""
    everyone = _registered(*[column for _, column in Demographic.GROUP_FLAGS])
    assert [group for group in everyone.taxonomy_groups if group not in GROUPS] == []
    assert len(everyone.taxonomy_groups) == len(Demographic.GROUP_FLAGS)


def test_stat_and_econ_registrant():
    """The account ids stay as they are; the taxonomy ids are grp_stat and grp_econ."""
    demographic = _registered("flag_group_stat", "flag_group_econ")
    assert demographic.groups == ["grp_q-stat", "grp_q-econ"]
    assert demographic.taxonomy_groups == ["grp_stat", "grp_econ"]


def test_other_groups_have_the_same_id_in_both():
    demographic = _registered("flag_group_physics", "flag_group_q_bio", "flag_group_eess")
    assert demographic.taxonomy_groups == demographic.groups == [
        "grp_physics", "grp_q-bio", "grp_eess"]
