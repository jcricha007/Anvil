"""Manufactured force-displacement data for the joint comparison."""
import pytest

from anvil.fitted_coupon import COLUMNS, validate, describe

GROUPS = [dict(label="A|B", kind="adhesive", stiffness_n_m=1.e6)]


def coupon(tmp_path, *, check="B", last=".3", source="Test 2", f=302, unit="force_n"):
    p = tmp_path/"trace.csv"
    header = ",".join(COLUMNS).replace("force_n", unit)
    p.write_text(header+"\nA|B,Test 1,A,fit,0,0\nA|B,Test 1,A,fit,.1,100\n"
                 "A|B,Test 1,A,fit,.2,200\nA|B,Test 1,A,fit,.3,300\n"
                 f"A|B,{source},{check},check,.1,100\nA|B,{source},{check},check,.2,200\n"
                 f"A|B,{source},{check},check,{last},{f}\n", encoding="utf8")
    return p


def test_fitting_and_checking_are_separate(tmp_path):
    p = coupon(tmp_path)
    result = validate(p, GROUPS, 1.)
    assert result["within_limit"] and result["fitted_n_m"] == pytest.approx(1.e6)
    assert len(result["data_sha256"]) == 64
    assert result["checks"][0]["configured_percent"] == pytest.approx(200./302)
    assert "Test 2" in describe(result)
    other = validate(coupon(tmp_path, f=360), GROUPS, 1.)
    assert not other["within_limit"]
    assert other["fitted_n_m"] == result["fitted_n_m"]
    assert other["data_sha256"] != result["data_sha256"]
    assert GROUPS[0]["stiffness_n_m"] == 1.e6


@pytest.mark.parametrize("options", [dict(check="a"), dict(source=""), dict(f=300),
                                    dict(last=".4"), dict(unit="force_lbf"), dict(last=".1"),
                                    dict(f="NaN"), dict(f=-100), dict(f=100)])
def test_bad_traces_are_rejected(tmp_path, options):
    with pytest.raises(ValueError):
        validate(coupon(tmp_path, **options), GROUPS, 5.)


def test_no_guessing_joint_or_limit(tmp_path):
    p = coupon(tmp_path)
    for groups, limit in [([], 1.), (GROUPS*2, 1.), (GROUPS, 0.), (GROUPS, 100.)]:
        with pytest.raises(ValueError):
            validate(p, groups, limit)
