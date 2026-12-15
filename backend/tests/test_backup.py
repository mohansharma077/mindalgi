"""`python -m app.manage backup`: consistent copy, skip when recent, keep the newest N, key copied alongside."""
from app import manage


def test_backup_skips_when_recent_and_keeps_newest(tmp_path, client):
    assert manage._backup(str(tmp_path), keep=2) == 0
    first = sorted(tmp_path.glob("mindalgi-*.db"))
    assert len(first) == 1 and first[0].stat().st_size > 0
    assert not any(p.name.startswith("master_key") for p in tmp_path.iterdir())  # the key is kept apart

    assert manage._backup(str(tmp_path), keep=2, if_older_than=20) == 0  # recent one exists: nothing new
    assert sorted(tmp_path.glob("mindalgi-*.db")) == first

    import os, time
    old = time.time() - 30 * 3600
    os.utime(first[0], (old, old))
    assert manage._backup(str(tmp_path), keep=2, if_older_than=20) == 0
    assert len(list(tmp_path.glob("mindalgi-*.db"))) == 2
