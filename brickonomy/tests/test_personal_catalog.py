"""The personal catalog: loose minifigures beside sets — offline."""
import re
import pytest
from starlette.testclient import TestClient

from brickonomy import db as dbq
from brickonomy.importer import item_type_for


@pytest.fixture()
def site(tmp_path, monkeypatch):
    from brickonomy.config import get_config
    from brickonomy.currency import reset_rate_cache
    from brickonomy.web import app as app_mod
    reset_rate_cache()
    monkeypatch.setattr(get_config(), "auto_scan_on_view_days", 0)
    path = str(tmp_path / "c.db")
    c = dbq.connect(db_path=path)
    for q, r in (("ILS", 4.0), ("EUR", 0.9), ("GBP", 0.8)):
        dbq.upsert_rate(c, "USD", q, r)
    dbq.upsert_item(c, "76031", name="Hulk Buster", theme="Marvel", item_type="S")
    dbq.upsert_item(c, "sh0173", name="Iron Man - Mark 43 Armor", item_type="M")
    dbq.upsert_item(c, "sh0167", name="Hulk", item_type="M")
    dbq.upsert_item(c, "fig-000009", name="Iron Man, Mark 43", item_type="M")
    dbq.upsert_set_minifigs(c, "76031", [
        {"id": "sh0173", "name": "Iron Man", "qty": 1},
        {"id": "sh0167", "name": "Hulk", "qty": 2}])
    for iid, value in (("76031", 300.0), ("sh0173", 40.0)):
        dbq.insert_snapshot(c, iid, "blended", "used", "market", "ILS",
                            market_price=value)
    c.commit()
    c.close()
    monkeypatch.setattr(app_mod, "get_conn", lambda: dbq.connect(db_path=path))
    return TestClient(app_mod.app), path


def row(path, item_id):
    c = dbq.connect(db_path=path)
    try:
        r = dbq.get_holding(c, item_id)
        return dict(r) if r else None
    finally:
        c.close()


def add(client, **data):
    return client.post("/portfolio/add", data={"condition": "used", **data},
                       follow_redirects=False)


class TestAddingAMinifigure:
    def test_every_detail_is_kept(self, site):
        client, path = site
        add(client, item_id="sh0173", qty=2, paid="25", paid_ccy="ILS",
            purchase_date="2026-05-01", notes="drawer 3")
        r = row(path, "sh0173")
        assert (r["owned"], r["purchase_price"], r["purchase_currency"],
                r["purchase_date"], r["condition"], r["notes"]) == \
            (2, 25.0, "ILS", "2026-05-01", "used", "drawer 3")
        assert "drawer 3" in client.get("/portfolio").text

    def test_a_number_typed_in_capitals_finds_the_figure(self, site):
        client, path = site
        add(client, item_id="SH0173")
        assert row(path, "sh0173")["owned"] == 1

    def test_a_figure_the_catalog_lacks_is_created_as_a_figure(self, site):
        client, path = site
        add(client, item_id="colhp01")
        c = dbq.connect(db_path=path)
        item = dbq.get_item(c, "colhp01")
        c.close()
        assert item["item_type"] == "M" and item["name"] == "Minifigure colhp01"

    def test_a_name_is_not_saved_as_an_item(self, site):
        client, path = site
        r = add(client, item_id="iron man")
        assert "unknown=iron" in r.headers["location"]
        assert row(path, "iron man") is None
        assert "iron man" in client.get(r.headers["location"]).text

    def test_a_backslash_cannot_leave_the_site(self, site):
        client, _ = site
        r = add(client, item_id="sh0173", back="/\\evil.example")
        assert r.headers["location"].startswith("/portfolio?")

    @pytest.mark.parametrize("item_id,kind", [
        ("sh0173", "M"), ("fig-000009", "M"), ("colhp01", "M"),
        ("75192", "S"), ("90398pb007", "P")])
    def test_ids_are_typed_correctly(self, item_id, kind):
        assert item_type_for(item_id) == kind


class TestSecondCopy:
    def test_cost_is_averaged_and_never_blanked(self, site):
        client, path = site
        add(client, item_id="sh0173", paid="20")
        add(client, item_id="sh0173", paid="10", paid_ccy="USD")   # 40 ILS
        assert row(path, "sh0173")["purchase_price"] == pytest.approx(30.0)
        add(client, item_id="sh0173")
        r = row(path, "sh0173")
        assert r["owned"] == 3 and r["purchase_price"] == pytest.approx(30.0)

    def test_a_zero_cost_is_real_and_an_empty_one_is_unknown(self, site):
        client, path = site
        add(client, item_id="sh0173", paid="0")
        add(client, item_id="sh0173", paid="30")
        assert row(path, "sh0173")["purchase_price"] == 15.0
        add(client, item_id="76031")
        add(client, item_id="76031", paid="30")
        assert row(path, "76031")["purchase_price"] == 30.0

    def test_wanting_one_keeps_cost_and_condition(self, site):
        client, path = site
        add(client, item_id="sh0173", paid="20", notes="n")
        add(client, item_id="sh0173", want="true", condition="new")
        r = row(path, "sh0173")
        assert (r["owned"], r["wanted"], r["purchase_price"], r["condition"],
                r["notes"]) == (1, 1, 20.0, "used", "n")

    def test_mixed_conditions_are_valued_as_used_and_said_so(self, site):
        client, path = site
        add(client, item_id="sh0173", condition="new")
        r = add(client, item_id="sh0173", condition="used")
        assert row(path, "sh0173")["condition"] == "used"
        assert "both conditions" in client.get(r.headers["location"]).text


class TestEditing:
    def test_editing_or_removing_keeps_the_wishlist_entry(self, site):
        client, path = site
        add(client, item_id="sh0173")
        add(client, item_id="sh0173", want="true")
        client.post("/portfolio/sh0173", data={"qty": 4, "notes": "box"})
        assert (row(path, "sh0173")["owned"], row(path, "sh0173")["wanted"]) == (4, 1)
        client.post("/portfolio/sh0173/delete")
        assert (row(path, "sh0173")["owned"], row(path, "sh0173")["wanted"]) == (0, 1)

    def test_wishlist_got_and_remove(self, site):
        client, path = site
        add(client, item_id="sh0173", want="true")
        client.post("/portfolio/sh0173/wish", data={"action": "got"})
        assert (row(path, "sh0173")["owned"], row(path, "sh0173")["wanted"]) == (1, 0)
        add(client, item_id="sh0167", want="true")
        client.post("/portfolio/sh0167/wish", data={"action": "remove"})
        assert row(path, "sh0167") is None

    def test_the_figure_edit_form_opens(self, site):
        client, _ = site
        add(client, item_id="sh0173")
        assert 'action="/portfolio/sh0173"' in client.get("/portfolio?edit=sh0173").text


class TestFiguresOfASet:
    def test_only_the_chosen_ones_in_the_sets_own_numbers(self, site):
        client, path = site
        client.post("/portfolio/add-figs",
                    data={"set_id": "76031", "fig": ["sh0167", "sw9999"]})
        assert row(path, "sh0167")["owned"] == 2
        assert row(path, "sh0173") is None and row(path, "sw9999") is None

    def test_figures_inside_an_owned_set_are_not_counted_twice(self, site):
        client, path = site
        add(client, item_id="76031")
        html = client.get("/portfolio").text
        assert "3 inside my sets" in html
        from brickonomy.web import app as app_mod
        c = dbq.connect(db_path=path)
        assert [r["item_id"] for r in dbq.get_portfolio(c)] == ["76031"]
        c.close()
        assert app_mod._holdings_sum([{"value": 300.0, "paid": None, "qty": 1}]) == {
            "count": 1, "qty": 1, "value": 300.0, "paid": 0, "gain": None,
            "gain_rows": 0, "cost": 0, "worth": 0, "unpriced": 0}


class TestSearch:
    def ids(self, client, **params):
        return [i["id"] for i in client.get("/api/collection/search",
                                            params=params).json()["items"]]

    def test_words_match_in_any_order_and_bricklink_ids_lead(self, site):
        assert self.ids(site[0], q="43 iron") == ["sh0173", "fig-000009"]

    def test_kind_narrows(self, site):
        assert self.ids(site[0], q="hulk", kind="S") == ["76031"]
        assert self.ids(site[0], q="hulk", kind="M") == ["sh0167"]

    def test_a_percent_sign_is_not_a_wildcard(self, site):
        assert self.ids(site[0], q="%%") == []


class TestPaidBesideTodaysValue:
    def test_the_gain_is_shown_in_money_and_percent(self, site):
        client, _ = site
        add(client, item_id="76031", paid="200")
        add(client, item_id="sh0173")
        text = " ".join(re.sub(r"<[^>]+>", " ", client.get("/portfolio").text).split())
        # The figure has no cost: its 40 stays out of the comparison.
        assert "Paid ₪200, now ₪300: +₪100 ▲ 50.0% for the 1 of 2 with a purchase price" in text
        assert "No purchase price" in text

    def test_a_loss_and_a_set_without_a_price(self, site):
        client, _ = site
        add(client, item_id="76031")
        assert "not recorded" in client.get("/portfolio").text
        add(client, item_id="sh0173", paid="50")
        assert "−₪10" in client.get("/portfolio").text


class TestAGift:
    """Ram: what is written as 0 is 0. Only an empty price is unknown."""

    def test_it_counts_as_gain_without_a_percent(self, site):
        client, path = site
        add(client, item_id="76031", paid="0")
        add(client, item_id="sh0173")
        text = " ".join(re.sub(r"<[^>]+>", " ", client.get("/portfolio").text).split())
        assert re.search(r"Paid ₪0(\.00)?, now ₪300: \+₪300 for the 1 of 2", text)
        assert "not recorded" not in text
        assert 'name="paid" value="0.00"' in client.get("/portfolio?edit=76031").text
        assert client.get("/").status_code == 200

    def test_the_locked_page_data_tells_zero_from_unknown(self, site):
        from brickonomy import share
        client, path = site
        add(client, item_id="76031", paid="0")
        add(client, item_id="sh0173")
        c = dbq.connect(db_path=path)
        full, shared = share.payloads(c)
        c.close()
        assert {i["id"]: i["paid"] for i in full["items"]} == {"76031": 0, "sh0173": None}
        assert not any("paid" in i for i in shared["items"])

    def test_an_import_keeps_zero_and_leaves_empty_unknown(self, site, tmp_path):
        from brickonomy.importer import import_csv
        _, path = site
        f = tmp_path / "sets.csv"
        f.write_text("Number,Theme,Subtheme,Year,SetName,Retail,Paid,Value,Condition,Date,Notes\n"
                     "11111,A,,2020,Gift,0,0,5,New,,\n"
                     "22222,A,,2020,Blank,0,,5,New,,\n", encoding="utf-8")
        c = dbq.connect(db_path=path)
        import_csv(c, str(f), log=lambda *a: None)
        c.commit()
        c.close()
        assert row(path, "11111")["purchase_price"] == 0
        assert row(path, "22222")["purchase_price"] is None


class TestBackup:
    def test_the_csv_restores_the_whole_collection(self, site):
        client, path = site
        add(client, item_id="sh0173", qty=2, paid="25", notes="drawer 3",
            purchase_date="2026-05-01")
        add(client, item_id="sh0167", want="true")
        add(client, item_id="76031", paid="50", paid_ccy="USD")
        before = {i: row(path, i) for i in ("sh0173", "sh0167", "76031")}
        data = client.get("/portfolio/export.csv").content
        c = dbq.connect(db_path=path)
        c.execute("DELETE FROM portfolio")
        c.commit()
        c.close()
        page = client.post("/portfolio/import",
                           files={"file": ("my.csv", data)}).text
        import html
        import re
        payload = html.unescape(re.search(
            r"name=\"payload\" value='([^']*)'", page).group(1))
        client.post("/portfolio/import/confirm", data={"payload": payload})
        for iid, was in before.items():
            now = row(path, iid)
            was.pop("added_at"), now.pop("added_at")
            if was["purchase_price"] is None:
                was.pop("purchase_currency"), now.pop("purchase_currency")
            assert now == was


class TestNothingLeaksIntoTheExport:
    def test_item_pages_do_not_say_what_is_owned(self, site, monkeypatch):
        from brickonomy.web import app as app_mod
        client, _ = site
        add(client, item_id="sh0173")
        add(client, item_id="76031")
        assert "owned ×1" in client.get("/sets/sh0173").text
        assert "1 more in your sets" in client.get("/sets/sh0173").text
        monkeypatch.setattr(app_mod, "STATIC_MODE", True)
        for page in ("/sets/sh0173", "/sets/76031"):
            text = client.get(page).text
            for word in ("owned ×", "in your sets", "You own", "/portfolio/add"):
                assert word not in text
