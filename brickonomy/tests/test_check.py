"""Price check: delivered cost by seller country, the offers endpoint, and
the page being exported."""
import pytest
from starlette.testclient import TestClient

from brickonomy import db as dbq
from brickonomy.analytics.listings import (all_offers, believable_offers,
                                           cheapest_stock, is_import, landed_cost)


@pytest.fixture()
def path(tmp_path, monkeypatch):
    from brickonomy.config import get_config
    from brickonomy.currency import reset_rate_cache
    reset_rate_cache()
    monkeypatch.setattr(get_config(), "auto_scan_on_view_days", 0)
    p = str(tmp_path / "check.db")
    c = dbq.connect(db_path=p)
    for q, r in (("ILS", 4.0), ("EUR", 0.9), ("GBP", 0.8)):
        dbq.upsert_rate(c, "USD", q, r)
    dbq.upsert_item(c, "76178", name="Daily Bugle", item_type="S", year=2021)
    dbq.upsert_item(c, "10000", name="Never scanned", item_type="S")
    dbq.insert_snapshot(c, "76178", "blended", "new", "market", "ILS",
                        market_price=1000.0, confidence="HIGH")
    dbq.insert_snapshot(c, "76178", "bricklink", "new", "offers", "ILS", raw=[
        {"price": 800.0, "complete": True, "country": "PL", "description": "sealed"},
        {"price": 850.0, "complete": True, "country": "IL", "description": "local"},
        {"price": 300.0, "complete": False, "country": "US", "description": "no figs"},
        {"price": 5.0, "complete": True, "country": "US", "description": "a brick"}])
    dbq.insert_snapshot(c, "76178", "ebay", "new", "stock", "USD",
                        raw=[{"price": 190.0, "description": "sealed set"}])
    c.commit()
    c.close()
    return p


@pytest.fixture()
def conn(path):
    c = dbq.connect(db_path=path)
    yield c
    c.close()


@pytest.fixture()
def client(path, monkeypatch):
    from brickonomy.web import app as app_mod
    monkeypatch.setattr(app_mod, "get_conn", lambda: dbq.connect(db_path=path))
    return TestClient(app_mod.app)


class TestWhereItShipsFrom:
    def test_shekels_on_bricklink_do_not_mean_israel(self):
        """BrickLink shows every seller's price in the visitor's currency."""
        assert is_import("bricklink", "ILS", "PL")
        assert is_import("bricklink", "ILS")
        assert is_import("brickowl", "ILS")

    def test_an_israeli_seller_is_domestic(self):
        assert not is_import("bricklink", "ILS", "IL")
        assert not is_import("ebay", "ILS")

    def test_a_dearer_local_seller_wins_once_delivered(self, conn):
        best = cheapest_stock(conn, "76178", value_ils=1000.0)["bricklink"]
        assert best["price"] == 850.0 and best["country"] == "IL"
        assert best["landed_ils"] == pytest.approx(850.0)


class TestMarketplacesClosedToIsrael:
    def test_bricklink_is_shown_but_never_recommended(self, conn):
        from brickonomy.web.app import deal_for
        assert cheapest_stock(conn, "76178")["bricklink"]["orderable"] is False
        assert list(believable_offers(conn, "76178", 1000.0)) == ["ebay"]
        assert deal_for(conn, "76178", "ILS")["source"] == "ebay"

    def test_the_setting_opens_it_again(self, conn, monkeypatch):
        from brickonomy.config import get_config
        monkeypatch.setattr(get_config(), "cannot_order_from", [])
        assert "bricklink" in believable_offers(conn, "76178", 1000.0)

    def test_a_junk_row_does_not_hide_the_real_listing(self, conn):
        """The ₪5 row used to be picked, then rejected, taking the source's
        genuine offers with it."""
        assert cheapest_stock(conn, "76178", value_ils=1000.0)["bricklink"]["price"] == 850.0


class TestPartsThatShareASetNumber:
    @pytest.mark.parametrize("price,text,kept", [
        (300.0, "Lego 76178 widget", False),            # under the floor
        (500.0, "Lego Spider-Man minifigure 76178", False),
        (500.0, "Lego 76178 Daily Bugle, 100% complete with instructions", True),
        (500.0, "Lego 76178 Daily Bugle sealed", True),
        (900.0, "Lego 76178 with all minifigures", True),
    ])
    def test_only_the_set_survives(self, conn, price, text, kept):
        dbq.insert_snapshot(conn, "76178", "brickowl", "new", "stock", "ILS",
                            raw=[{"price": price, "description": text}])
        conn.commit()
        assert ("brickowl" in believable_offers(conn, "76178", 1000.0)) is kept


class TestVatExemption:
    def test_goods_under_the_limit_pay_shipping_only(self, conn):
        cost, _ = landed_cost(conn, 75.0, "USD")
        assert cost == pytest.approx((75 + 25) * 4)

    def test_over_the_limit_vat_is_on_the_full_value(self, conn):
        cost, _ = landed_cost(conn, 100.0, "USD")
        assert cost == pytest.approx((100 * 1.18 + 25) * 4)

    def test_a_minifig_ships_for_less_than_a_set(self, conn):
        cost, _ = landed_cost(conn, 10.0, "USD", item_type="M")
        assert cost == pytest.approx((10 + 8) * 4)


class TestAllOffers:
    def test_ordered_by_delivered_cost_across_marketplaces(self, conn):
        offers, counts = all_offers(conn, "76178", "new", 1000.0)
        assert [(o["source"], o["price"]) for o in offers] == [
            ("bricklink", 850.0), ("ebay", 190.0), ("bricklink", 800.0)]
        assert counts == {"bricklink": 2, "ebay": 1}

    def test_the_cut_never_hides_a_local_seller(self, conn):
        offers, _ = all_offers(conn, "76178", "new", 1000.0, per_source=1)
        assert any(o["country"] == "IL" for o in offers)


class TestOffersApi:
    def test_vat_and_price_are_apart_from_shipping(self, client):
        d = client.get("/api/sets/76178/offers").json()
        ebay = next(o for o in d["conditions"]["new"]["offers"]
                    if o["source"] == "ebay")
        assert ebay["price"] == pytest.approx(760.0)
        assert ebay["vat"] == pytest.approx(136.8)
        assert d["rates"]["USD"] == pytest.approx(4.0)
        assert d["conditions"]["new"]["value_vat"] == pytest.approx(180.0)
        assert d["import"]["shipping_usd"] == 25.0

    def test_a_set_lists_its_figures_and_a_figure_its_sets(self, client, conn):
        dbq.upsert_item(conn, "sh0684", name="Spider-Man", item_type="M")
        dbq.insert_snapshot(conn, "sh0684", "blended", "used", "market", "ILS",
                            market_price=40.0)
        conn.execute("INSERT INTO set_minifigs (set_id, fig_id, fig_name, qty) "
                     "VALUES ('76178', 'sh0684', 'Spider-Man', 2)")
        conn.commit()
        (fig,) = client.get("/api/sets/76178/offers").json()["figs"]
        assert (fig["id"], fig["qty"], fig["used"]) == ("sh0684", 2, 40.0)
        assert fig["new"] is None, "no price is not a price of zero"
        d = client.get("/api/sets/sh0684/offers").json()
        assert d["in_sets"][0]["id"] == "76178" and d["in_sets"][0]["new"] == 1000.0
        assert d["figs"] == []

    def test_a_set_links_to_its_israeli_shop_prices(self, client):
        url = "https://fliplop.co.il/products/76178"
        assert client.get("/api/sets/76178/offers").json()["links"]["fliplop"] == url
        assert url in client.get("/sets/76178").text

    def test_shop_prices_are_offered_for_sets_only(self, client, conn):
        dbq.upsert_item(conn, "sh0684", name="Spider-Man", item_type="M")
        conn.commit()
        assert 'data-shop-id="76178"' in client.get("/sets/76178").text
        assert "data-shop-id" not in client.get("/sets/sh0684").text

    def test_an_unscanned_item_is_empty_not_an_error(self, client):
        d = client.get("/api/sets/10000/offers").json()
        assert d["conditions"]["new"]["value"] is None
        assert d["conditions"]["new"]["offers"] == []

    def test_an_unknown_item_is_a_404(self, client):
        assert client.get("/api/sets/nope-xyz/offers").status_code == 404

    def test_the_set_page_links_to_the_check(self, client):
        html = client.get("/sets/76178").text
        assert "/check?id=76178" in html
        assert client.get("/check").status_code == 200


def test_compare_picks_the_cheapest_in_one_currency(client, conn, monkeypatch):
    """$190 is a smaller number than ₪850 but costs more delivered."""
    from brickonomy.config import get_config
    monkeypatch.setattr(get_config(), "cannot_order_from", [])
    f = client.get("/api/sets/76178/facts").json()
    assert f["cheapest"] == {"source": "bricklink", "price": pytest.approx(850.0)}


def test_the_export_writes_the_page_and_the_offers(path, tmp_path, monkeypatch):
    from brickonomy.config import get_config
    from brickonomy.export import export
    monkeypatch.setattr(get_config(), "db_path", path)
    out = tmp_path / "site"
    export(str(out), "ILS", quiet=True)
    assert (out / "check.html").exists()
    assert (out / "static" / "check.js").exists()
    assert (out / "api" / "sets" / "76178" / "offers.json").exists()
    assert "../check.html?id=76178" in (out / "sets" / "76178.html").read_text(encoding="utf-8")
