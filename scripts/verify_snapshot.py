"""Reference calculation shown in ВКР/Эверест-КТ2, slide 12."""
from app import analytics


def verify():
    e = next(e for e in analytics.search("СПОРТМАСТЕР") if e["kind"] == "advertiser")
    report = analytics.report(e, 202501, 202512)
    block = next(b for b in report["blocks"] if b["kind"] == "classic")
    expected = {"НТВ": 2201.33, "РОССИЯ 1": 1994.93, "ТНТ": 1633.44}
    actual = {r["channel"]: r["sales_tvr"] for r in block["by_channel"]}
    for channel, reference in expected.items():
        assert abs(actual[channel] - reference) < 0.005, (channel, actual[channel], reference)
    assert block["amount"] is None
    print("Контрольный срез КТ2 совпал: НТВ 2201,33; Россия 1 1994,93; ТНТ 1633,44.")
    print("Показатель: Sales TVR, эквивалент 20 секунд, 2025 год; не рубли и не уникальный охват.")


if __name__ == "__main__":
    verify()
