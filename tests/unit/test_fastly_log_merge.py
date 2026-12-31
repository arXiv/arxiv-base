import tracemalloc

from arxiv.ops.fastly_gs_logs_to_cit import k_way_merge


def _line(second: int, name: str) -> str:
    return f"1.2.3.4 - | [31/Dec/2026:08:{second // 60:02d}:{second % 60:02d} +0000] {name} {'x' * 400}\n"


def test_k_way_merge(tmp_path):
    """All lines come out in time order, without holding the input in memory."""
    files = []
    for i in range(5):
        files.append(tmp_path / f"{i}.log")
        files[-1].write_text("no date\n" + "".join(_line(s, f"{i}-{s}") for s in range(i, 3600, 2)))
    out = tmp_path / "out"

    tracemalloc.start()
    k_way_merge(files, out)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    expected = [_line(s, f"{i}-{s}") for s in range(3600) for i in range(5) if s >= i and (s - i) % 2 == 0]
    assert out.read_text() == "".join(expected)
    assert peak < sum(f.stat().st_size for f in files) / 5
