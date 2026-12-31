from suite_backend.live.transfer import DEFAULT_MODEL, MOTOR7_MODEL, AlignedPopulationDecoder, model_for


def test_research_cap_gets_seven_channel_model():
    cap = ["Fp1", "C5", "C3", "C1", "Cz", "C2", "C4", "C6", "O1"]
    assert model_for(cap) == MOTOR7_MODEL
    d = AlignedPopulationDecoder(160.0, model_path=model_for(cap))
    assert d.channels == ["C5", "C3", "C1", "Cz", "C2", "C4", "C6"]


def test_three_channel_devices_keep_the_three_channel_model():
    assert model_for(["C3", "Cz", "C4"]) == DEFAULT_MODEL
    assert model_for(["c3", "cz", "c4", "C5"]) == DEFAULT_MODEL   # missing C1, C2, C6
