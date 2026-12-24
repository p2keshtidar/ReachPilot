from reachpilot.power import on_battery


def supply(folder, name, **files):
    (folder / name).mkdir()
    for key, value in files.items():
        (folder / name / key).write_text(f"{value}\n")


def test_only_the_battery_of_the_laptop_counts(tmp_path):
    assert not on_battery(tmp_path / "missing")
    supply(tmp_path, "AC", type="Mains", online=0)
    supply(tmp_path, "mouse", type="Battery", scope="Device", status="Discharging")
    assert not on_battery(tmp_path)
    supply(tmp_path, "BAT0", type="Battery", status="Discharging")
    assert on_battery(tmp_path)
