from arxiv.ops import fastly_gs_logs_to_cit as logs


def _line(second: int, name: str) -> str:
    return f"1.2.3.4 - | [31/Dec/2026:08:{second // 60:02d}:{second % 60:02d} +0000] {name}\n"


def test_k_way_merge(tmp_path, monkeypatch):
    """All lines come out in time order, holding only one line of each file in memory."""
    files = []
    for i in range(5):
        files.append(tmp_path / f"{i}.log")
        files[-1].write_text("no date\n" + "".join(_line(s, f"{i}-{s}") for s in range(i, 3600, 2)))
    out = tmp_path / "out"

    held = max_held = 0
    keyed, invert_keyed = logs._keyed, logs._invert_keyed

    def count_read(line):
        nonlocal held, max_held
        data = keyed(line)
        held += data is not None
        max_held = max(max_held, held)
        return data

    def count_written(data):
        nonlocal held
        held -= 1
        return invert_keyed(data)

    monkeypatch.setattr(logs, "_keyed", count_read)
    monkeypatch.setattr(logs, "_invert_keyed", count_written)
    logs.k_way_merge(files, out)

    expected = [_line(s, f"{i}-{s}") for s in range(3600) for i in range(5) if s >= i and (s - i) % 2 == 0]
    assert out.read_text() == "".join(expected)
    assert max_held <= len(files)
