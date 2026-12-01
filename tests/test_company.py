from desk.fetch import company


def test_overview_maps_known_fields():
    def loader(ticker):
        return {
            "longName": "Example Corp",
            "sector": "Technology",
            "industry": "Software",
            "exchange": "NMS",
            "marketCap": 123456,
            "longBusinessSummary": "Makes example things.",
        }

    assert company.overview("EX", loader=loader) == {
        "name": "Example Corp",
        "sector": "Technology",
        "industry": "Software",
        "exchange": "NMS",
        "market_cap": 123456,
        "description": "Makes example things.",
    }


def test_overview_falls_back_to_short_name():
    assert company.overview("EX", loader=lambda t: {"shortName": "Ex Co"})["name"] == "Ex Co"


def test_overview_missing_fields_are_none_not_fabricated():
    out = company.overview("EX", loader=lambda t: {})
    assert out == {
        "name": None, "sector": None, "industry": None,
        "exchange": None, "market_cap": None, "description": None,
    }


def test_overview_loader_raises_returns_all_none():
    def loader(ticker):
        raise RuntimeError("yfinance broke")

    out = company.overview("EX", loader=loader)
    assert out == {
        "name": None, "sector": None, "industry": None,
        "exchange": None, "market_cap": None, "description": None,
    }


def test_overview_non_dict_response_returns_all_none():
    out = company.overview("EX", loader=lambda t: None)
    assert out["name"] is None
