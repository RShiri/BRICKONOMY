"""Parts lists built from Rebrickable's downloads — tiny CSVs, offline."""
import gzip
import json

import pytest

from brickonomy import inventories

CSVS = {
    "inventories": "id,version,set_num\n1,1,6080-1\n2,2,6080-1\n3,1,6080-2\n4,1,fig-000007\n",
    "inventory_parts": (
        "inventory_id,part_num,color_id,quantity,is_spare,img_url\n"
        "1,old,0,9,False,\n"                       # superseded by version 2
        "2,3001,4,2,False,https://cdn.rebrickable.com/media/parts/elements/300121.jpg\n"
        "2,3003,4,5,False,https://cdn.rebrickable.com/media/parts/ldraw/4/3003.png\n"
        "2,3001,4,1,True,\n"
        "3,3001,4,7,False,\n"                      # another set under the number
        "4,3626,14,1,False,\n"),                   # a figure's own parts
    "inventory_minifigs": "inventory_id,fig_num,quantity\n2,fig-000007,3\n",
    "parts": "part_num,name,part_cat_id,part_material\n3001,Brick 2 x 4,11,Plastic\n3003,Brick 2 x 2,11,Plastic\n",
    "colors": "id,name,rgb,is_trans\n4,Red,C91A09,False\n",
    "minifigs": "fig_num,name,num_parts,img_url\nfig-000007,Knight,4,\nfig-000008,Nobody,4,\n",
}


@pytest.fixture()
def built(tmp_path, monkeypatch):
    src = tmp_path / "csv"
    src.mkdir()
    for name, text in CSVS.items():
        with gzip.open(src / f"{name}.csv.gz", "wt", encoding="utf-8", newline="") as fh:
            fh.write(text)
    out = tmp_path / "inventories"
    inventories.build(src, out, log=lambda *a: None)
    monkeypatch.setattr(inventories, "CACHE", out)
    return out


def read(root, kind, n):
    return json.loads((root / kind / f"{n}.json").read_text(encoding="utf-8"))


def test_set_lists_the_latest_version_with_spares_marked(built):
    data = read(built, "sets", inventories.set_shard("6080"))
    assert data["sets"]["6080"] == {
        "parts": [["3003", 4, 5, "ldraw/4/3003.png"], ["3001", 4, 2, 300121],
                  ["3001", 4, 1, "", 1]],
        "figs": [["fig-000007", "Knight", 3]]}
    assert data["names"] == {"3001": "Brick 2 x 4", "3003": "Brick 2 x 2"}
    assert data["colors"] == {"4": ["Red", "C91A09"]}


def test_figure_lists_its_sets(built):
    data = read(built, "figs", inventories.fig_shard("fig-000007"))
    assert data["fig-000007"]["sets"] == [["6080", 3]]


def test_has(built):
    assert inventories.has("6080") and inventories.has("6080-1")
    assert inventories.has("fig-000007")
    assert not inventories.has("fig-000008")       # known, but in no set
    assert not inventories.has("6580") and not inventories.has("sh0001")


def test_app_serves_the_files_and_nothing_else(built):
    from starlette.testclient import TestClient

    from brickonomy.web import app as webapp

    client = TestClient(webapp.app)
    assert "6080" in client.get("/api/inventory/sets/80").json()["sets"]
    assert client.get("/api/inventory/sets/9999").status_code == 404
    assert client.get("/api/inventory/other/80").status_code == 404
