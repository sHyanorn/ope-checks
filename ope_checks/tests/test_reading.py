from ope_checks import reading


def test_adequate_needs_a_share_of_the_data_sets_whose_wilson_interval_fits_the_band():
    adequate = [k for k in range(301) if reading.label(reading.wilson(k, 300)) == "adequate"]
    assert adequate == [287] and reading.can_be_adequate(300)
    assert not reading.can_be_adequate(200) and not reading.can_be_adequate(250)
