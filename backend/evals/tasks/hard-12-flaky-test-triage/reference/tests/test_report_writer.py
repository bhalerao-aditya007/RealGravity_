import threading
from pathlib import Path

from report_writer import append_report, read_reports, write_reports


def test_write_initial_report(tmp_path: Path):
    report = tmp_path / "report.json"
    write_reports([{"name": "a"}], path=report)
    data = read_reports(path=report)
    assert len(data) == 1
    assert data[0]["name"] == "a"


def test_append_report_entry(tmp_path: Path):
    report = tmp_path / "report.json"
    write_reports([{"name": "a"}], path=report)
    append_report({"name": "b"}, path=report)
    data = read_reports(path=report)
    assert len(data) == 2


def test_overwrite_empty(tmp_path: Path):
    report = tmp_path / "report.json"
    write_reports([{"name": "stale"}], path=report)
    write_reports([], path=report)
    assert read_reports(path=report) == []


def test_concurrent_appends(tmp_path: Path):
    report = tmp_path / "report.json"
    write_reports([], path=report)

    def worker(wid: int) -> None:
        for i in range(10):
            append_report({"worker": wid, "i": i}, path=report)

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    data = read_reports(path=report)
    assert len(data) == 60
