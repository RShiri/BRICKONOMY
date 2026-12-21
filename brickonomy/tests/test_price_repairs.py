"""Shekel eBay prices read as dollars, and partial sets averaged as whole ones."""
import pytest

from brickonomy import db as dbq
from brickonomy.cleanup import fix_ebay_currency, fix_partial_sales
from brickonomy.scrapers.ebay import EbaySource
from brickonomy.snapshots import drop_partial_sales, write_snapshots

# Used and new BrickLink sales of 76294, as scanned on 2026-08-12.
USED_76294 = [152.79, 436.03, 759.08, 876.46, 881.29]


def rows(prices):
    return [{"qty": 1, "price": p, "currency": "ILS", "status": "complete"}
            for p in prices]


def card(price, title="LEGO 76294 X-Mansion NEW SEALED"):
    return (f'<li class="s-item"><div class="s-item__title">{title}</div>'
            f'<span class="s-item__price">{price}</span></li>')


@pytest.fixture()
def conn(tmp_path):
    c = dbq.connect(db_path=str(tmp_path / "p.db"))
    yield c
    c.close()


class TestEbayCurrency:
    def parse(self, *prices):
        return EbaySource().parse({"active": "".join(map(card, prices))}, "76294")

    def test_shekel_page_is_shekels(self):
        res = self.parse("ILS 1,460.71", "ILS 1,258.72")
        assert res.currency == "ILS"
        assert [x["price"] for x in res.new["stock"]] == [1460.71, 1258.72]

    def test_dollar_page_is_still_dollars(self):
        assert self.parse("$469.95", "US $499.00").currency == "USD"

    def test_a_stray_currency_is_dropped_not_mixed_in(self):
        res = self.parse("ILS 1,460.71", "ILS 1,258.72", "$469.95", "C $600.00")
        assert res.currency == "ILS" and len(res.new["stock"]) == 2


class TestPartialSales:
    def test_the_box_or_bags_sale_goes(self):
        kept = [x["price"] for x in drop_partial_sales(rows(USED_76294))]
        assert kept == USED_76294[1:]

    def test_too_few_sales_to_judge(self):
        few = rows([100, 900, 950, 1000])
        assert drop_partial_sales(few) == few

    def test_a_figure_keeps_its_cheap_sales(self, conn):
        prices = [10, 30, 31, 32, 33]
        for item in ("sh0994", "76294"):
            data = {"meta": {}, "new": {"sold": [], "stock": []},
                    "used": {"sold": rows(prices), "stock": []}}
            write_snapshots(conn, item, "bricklink", "ILS", data)
        count = {i: dbq.latest_snapshot(conn, i, "bricklink", "used",
                                        kind="sold")["listing_count"]
                 for i in ("sh0994", "76294")}
        # The analyzer's own fence may trim the figure; this rule must not.
        assert count["sh0994"] >= count["76294"]


class TestStoredRows:
    def seed(self, conn, factor):
        for n in range(4):
            item = f"7629{n}"
            for source, ccy, price in (("bricklink", "ILS", 1000.0),
                                       ("ebay", "USD", 1000.0 * factor)):
                dbq.insert_snapshot(conn, item, source, "new", "market", ccy,
                                    market_price=price, confidence="HIGH",
                                    scraped_at="2026-08-12T10:00:00")
        conn.commit()

    def ccy(self, conn):
        return {r["currency"] for r in conn.execute(
            "SELECT currency FROM price_snapshots WHERE source='ebay'")}

    def test_shekels_are_relabelled_once(self, conn):
        self.seed(conn, 1.4)
        assert fix_ebay_currency(conn, log=lambda *_: None) == 4
        assert self.ccy(conn) == {"ILS"}
        assert fix_ebay_currency(conn, log=lambda *_: None) == 0

    def test_real_dollars_are_left_alone(self, conn):
        self.seed(conn, 0.45)
        assert fix_ebay_currency(conn, log=lambda *_: None) == 0
        assert self.ccy(conn) == {"USD"}

    def test_dry_run_writes_nothing(self, conn):
        self.seed(conn, 1.4)
        fix_ebay_currency(conn, dry_run=True, log=lambda *_: None)
        assert self.ccy(conn) == {"USD"}

    def test_the_headline_follows_the_average(self, conn):
        avg = sum(USED_76294) / 5
        dbq.insert_snapshot(conn, "76294", "bricklink", "used", "sold", "ILS",
                            price_avg=avg, listing_count=5, total_qty=5,
                            raw=rows(USED_76294))
        dbq.insert_snapshot(conn, "76294", "blended", "used", "market", "ILS",
                            market_price=round(avg, 2), confidence="MEDIUM")
        conn.commit()
        assert fix_partial_sales(conn, log=lambda *_: None) == 1
        got = conn.execute("SELECT market_price m FROM price_snapshots "
                           "WHERE source='blended'").fetchone()["m"]
        assert got == round(sum(USED_76294[1:]) / 4, 2)
