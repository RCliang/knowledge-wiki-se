import pytest

from kwiki import storage


@pytest.mark.parametrize("code", [5, 32])
def test_status_writes_survive_a_short_windows_reader_lock(tmp_path, monkeypatch, code):
    path = tmp_path / "job.json"
    storage.write_json(path, {"status": "running"})
    replace = storage.os.replace
    attempts = []

    def locked_once(src, dest):
        assert storage.read_json(path) == {"status": "running"}
        attempts.append(src)
        if len(attempts) == 1:
            error = PermissionError()
            error.winerror = code
            raise error
        replace(src, dest)

    monkeypatch.setattr(storage.os, "replace", locked_once)
    storage.write_json(path, {"status": "completed"})
    assert attempts == [attempts[0]] * 2
    assert storage.read_json(path) == {"status": "completed"}


def test_a_permanent_denial_preserves_the_previous_file(tmp_path, monkeypatch):
    path = tmp_path / "job.json"
    storage.write_text(path, "previous")

    def deny(src, dest):
        raise PermissionError("read only")

    monkeypatch.setattr(storage.os, "replace", deny)
    with pytest.raises(PermissionError, match="read only"):
        storage.write_text(path, "next")
    assert path.read_text() == "previous"
    assert list(tmp_path.iterdir()) == [path]
