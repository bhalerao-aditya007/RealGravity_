import threading

from report_writer import append_report, read_reports, write_reports


def test_write_initial_report():
    write_reports([{"name": "a"}])
    data = read_reports()
    assert len(data) == 1
    assert data[0]["name"] == "a"


def test_append_report_entry():
    append_report({"name": "b"})
    data = read_reports()
    assert len(data) == 2


def test_overwrite_empty():
    write_reports([])
    assert read_reports() == []


def test_concurrent_appends():
    write_reports([])

    def worker(wid: int) -> None:
        for i in range(10):
            append_report({"worker": wid, "i": i})

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    data = read_reports()
    assert len(data) == 60
