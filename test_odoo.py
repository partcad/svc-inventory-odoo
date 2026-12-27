#
# svc-inventory-odoo, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests of the Odoo plugin against a stand-in for Odoo.

It keeps records and answers in the shapes Odoo does, over both of its APIs:
JSON-2, which Odoo 19 has, and the RPC API of Odoo 18 - which are the two the
plugin was run against by hand. Nothing here touches the network.
"""

import pytest

URL = "https://erp.example.com"
NEW = {"url": URL + "/odoo/inventory", "api_key": "k3y"}
OLD = dict(NEW, username="buyer", database="acme")


def _seller(id, vendor, product, code, least, price, unit, **more):
    row = {"id": id, "partner_id": vendor, "product_code": code, "min_qty": least, "price": price, "discount": 0}
    row.update(product_id=product, product_tmpl_id=[product[0] + 100, product[1]], sequence=id, currency_id=[1, "USD"])
    return dict(row, product_uom_id=unit, product_uom=unit, date_start=False, date_end=False, **more)


MCMASTER, DIGIKEY = [6, "McMaster-Carr"], [7, "DigiKey Electronics"]
UNIT, PACK = [1, "Units"], [31, "Pack of 100"]
SCREW, CHIP, SCALE = [1, "[SCR-M3-8] M3x8 SHCS"], [2, "[IC-LM358] LM358 op amp"], [3, "[SCALE] A scale"]


def _product(id, code, name, cost, tracking="none"):
    row = {"id": id, "default_code": code, "name": name, "standard_price": cost, "tracking": tracking}
    return dict(row, uom_id=UNIT, cost_currency_id=[1, "USD"], product_tmpl_id=[id + 100, name])


def _quant(id, product, place, quantity, reserved=0, **more):
    row = {"id": id, "product_id": product, "location_id": place, "quantity": quantity, "reserved_quantity": reserved}
    return dict({**row, "warehouse_id": [1, "Acme"], "owner_id": False}, **more)


STORES, SHELF, CUSTOMERS = [5, "WH/Stock"], [14, "WH/Stock/Garage/Shelf A"], [9, "Partners/Customers"]


class Odoo:
    """What Odoo answers, and what it keeps."""

    def __init__(self, legacy=False):
        self.legacy = legacy
        self.contexts = []
        self.quicker = False  # somebody else, at the shelf
        self.refuse = {}
        self.of = {
            "res.users": [{"id": 2, "name": "Buyer", "company_id": [1, "Acme"]}],
            "res.currency": [{"id": 1, "name": "USD", "decimal_places": 2}],
            "uom.uom": [
                {"id": 1, "name": "Units", "factor": 1.0, "factor_inv": 1.0},
                {"id": 31, "name": "Pack of 100", "factor": 100.0, "factor_inv": 100.0},
            ],
            "product.product": [
                _product(1, "SCR-M3-8", "M3x8 SHCS", 0.09),
                _product(2, "IC-LM358", "LM358 op amp", 0.0),
                _product(3, "SCALE", "A scale", 9.0, "serial"),
            ],
            "product.supplierinfo": [
                _seller(1, MCMASTER, SCREW, "91290A113", 1, 9.5, PACK),
                _seller(2, MCMASTER, SCREW, "91290A113", 5, 8.25, PACK),
                _seller(3, DIGIKEY, CHIP, "296-1014-1-ND", 1, 0.45, UNIT),
                _seller(4, DIGIKEY, CHIP, "296-1014-1-ND", 100, 0.21, UNIT),
                _seller(5, DIGIKEY, CHIP, "296-1014-1-ND", 100, 0.01, UNIT),
            ],
            "stock.location": [
                {"id": 5, "name": "Stock", "complete_name": "WH/Stock"},
                {"id": 13, "name": "Garage", "complete_name": "WH/Stock/Garage"},
                {"id": 14, "name": "Shelf A", "complete_name": "WH/Stock/Garage/Shelf A"},
            ],
            "stock.quant": [
                _quant(1, SCREW, SHELF, 40),
                _quant(2, SCREW, STORES, 35, 5),
                _quant(3, SCREW, CUSTOMERS, 99),
                _quant(4, SCREW, SHELF, 99, owner_id=[8, "Somebody else"]),
                _quant(5, CHIP, SHELF, 12),
                _quant(6, SCALE, SHELF, 1),
            ],
            "stock.warehouse": [{"id": 1, "out_type_id": [2, "Deliveries"], "lot_stock_id": STORES}],
            "stock.picking.type": [{"id": 2, "default_location_dest_id": CUSTOMERS}],
            "stock.picking": [],
            "purchase.order": [],
        }
        self.of["product.supplierinfo"][3]["discount"] = 10
        self.of["product.supplierinfo"][4]["date_end"] = "2020-01-01"  # a price of long ago

    # -- its two APIs --

    def __call__(self, method, url, query, body):
        assert url.startswith(URL + "/"), url
        path = url[len(URL) :]
        if path == "/web/version":
            return (404, b"<html>") if self.legacy else (200, {"version": "19.0"})
        if path == "/jsonrpc":
            said = body["params"]
            try:
                return 200, {"jsonrpc": "2.0", "id": None, "result": getattr(self, said["service"])(*said["args"])}
            except ValueError as e:
                kind, why = e.args
                return 200, {
                    "jsonrpc": "2.0",
                    "error": {"message": "Odoo Server Error", "data": {"name": kind, "message": why}},
                }
        assert not self.legacy
        _, _, _, model, name = path.split("/")
        body = dict(body)
        try:
            return 200, self.do(model, name, body.pop("ids", None), body)
        except ValueError as e:
            return 422, {"name": e.args[0], "message": e.args[1]}

    def common(self, database, username, key, more):
        return 2 if (database, username, key) == ("acme", "buyer", "k3y") else False

    def object(self, database, uid, key, model, name, positional, keywords):
        assert (database, uid, key) == ("acme", 2, "k3y")
        if name == "create":
            return self.do(model, name, None, dict(keywords, vals_list=positional[0]))
        return self.do(model, name, positional[0] if positional else None, dict(keywords))

    # -- its records --

    def do(self, model, name, ids, given):
        if name == "context_get":
            return {"lang": "en_US", "uid": 2}
        if model != "res.users":
            self.contexts.append(given.pop("context"))
        if (model, name) in self.refuse:
            raise ValueError("odoo.exceptions.UserError", self.refuse[model, name])
        if name == "search_read":
            found = [row for row in self.of[model] if self.matches(row, list(given["domain"]))]
            return [{key: row[key] for key in ["id"] + given["fields"]} for row in found]
        rows = [row for row in self.of.get(model, []) if row["id"] in (ids or [])]
        if name == "read":
            return [{key: row[key] for key in ["id"] + given["fields"]} for row in rows]
        return getattr(self, name)(model, rows, **given)

    def matches(self, row, domain):
        def one():
            said = domain.pop(0)
            if said == "|":
                a, b = one(), one()
                return a or b
            return self.is_so(row, *said)

        so = True
        while domain:
            so = one() and so
        return so

    def is_so(self, row, field, how, value):
        if field == "location_id.usage":
            return row["location_id"] != CUSTOMERS
        have = row[field]
        have = have[0] if isinstance(have, list) and not (how == "child_of") else have
        if how == "=ilike":
            return str(have or "").lower() == value.replace("\\", "").lower()
        if how == "like":
            return value in str(have or "")
        if how == "child_of":
            top = next(place for place in self.of["stock.location"] if place["id"] == value)
            return have[1].startswith(top["complete_name"])
        if how == "in":
            return have in value
        return {"=": have == value, "<=": str(have) <= str(value), ">=": str(have) >= str(value)}[how]

    def create(self, model, rows, vals_list):
        made = []
        for values in vals_list:
            kept = self.of[model]
            row = dict(values, id=len(kept) + 1, state="draft")
            if model == "purchase.order":
                lines = [line for _, _, line in values["order_line"]]
                unit = "product_uom" if self.legacy else "product_uom_id"
                assert all(line[unit] for line in lines)
                totals = [ln["price_unit"] * (100 - ln["discount"]) / 100 * ln["product_qty"] for ln in lines]
                row.update(name="P%05d" % row["id"], currency_id=[1, "USD"])
                row["amount_untaxed"] = sum(round(total + 1e-9, 2) for total in totals)
            else:
                row.update(name="WH/OUT/%05d" % row["id"])
                assert all(("name" in move) == self.legacy for _, _, move in values["move_ids"])
            kept.append(row)
            made.append(row["id"])
        return made

    def action_confirm(self, model, rows):
        for row in rows:
            row["state"] = "confirmed"
        return True

    def action_assign(self, model, rows):
        for row in rows:
            for _, _, move in row["move_ids"]:
                for quant in self.of["stock.quant"]:
                    if not quant["owner_id"] and (quant["product_id"][0], quant["location_id"][0]) == (
                        move["product_id"],
                        move["location_id"],
                    ):
                        quant["reserved_quantity"] += move["product_uom_qty"]
            row["state"] = "confirmed" if self.quicker else "assigned"
        return True

    def action_cancel(self, model, rows):
        for row in rows:
            row["state"] = "cancel"
        return True

    def button_confirm(self, model, rows):
        for row in rows:
            row["state"] = "to approve" if row["amount_untaxed"] > 1000 else "purchase"
        return True


@pytest.fixture(params=["19", "18"])
def version(request):
    return request.param


@pytest.fixture
def odoo(system, version):
    system.handle = Odoo(legacy=version == "18")
    return system.handle


@pytest.fixture
def stock(version):
    return dict(OLD if version == "18" else NEW, role="stock")


@pytest.fixture
def buy(version):
    return dict(OLD if version == "18" else NEW, role="purchasing")


def order(ask, parameters, quote):
    dry = ask("order", parameters, cartId=quote["cartId"], dryRun=True)
    return dry, ask("order", parameters, cartId=quote["cartId"], maxTotal=dry["total"], currency=dry["currency"])


@pytest.mark.parametrize(
    "vendor, sku, count, available",
    [
        ("mcmaster", "91290a113", 70, True),  # a vendor's code, whatever its case
        ("mcmaster", "91290A113", 71, False),  # 75 there, 5 reserved, and others' and customers' are not there
        ("digikey", "296-1014-1-ND", 12, True),
        ("mouser", "296-1014-1-ND", 1, False),  # of that vendor
        ("odoo", "SCR-M3-8", 1, True),  # Odoo's internal reference
        ("Odoo", "m3x8 shcs", 1, True),  # or name
        ("odoo", "91290A113", 1, False),
    ],
)
def test_avail(ask, odoo, stock, vendor, sku, count, available):
    said = ask("avail", stock, vendor=vendor, sku=sku, count=count)
    assert said["available"] is available, said


@pytest.mark.usefixtures("pieces")
@pytest.mark.parametrize(
    "vendor, sku, count, there",
    [
        ("mcmaster", "91290A113", 71, 70),  # 75 there, 5 of them reserved
        ("mcmaster", "91290A113", 70, 70),  # enough
        ("odoo", "91290A113", 1, 0),  # not Odoo's reference for it
        ("odoo", "SCALE", 1, 0),  # which one to take is for a person to say
    ],
)
def test_too_few_are_said_how_many_there_are(ask, odoo, stock, cart, vendor, sku, count, there):
    said = ask("avail", stock, vendor=vendor, sku=sku, count=count)
    assert (said["available"], said["pieces"]) == (count <= there, there), said
    if there:
        # And those can be had: the rest is the next supplier's.
        assert ask("quote", stock, cart=cart((vendor, sku, there, 1)))["price"] == 0


def test_a_location_holds_what_is_inside_it(ask, odoo, stock):
    here = dict(stock, location="Garage")
    assert ask("avail", here, vendor="odoo", sku="SCR-M3-8", count=40)["available"]
    assert not ask("avail", here, vendor="odoo", sku="SCR-M3-8", count=41)["available"]
    with pytest.raises(RuntimeError, match="Odoo has no location 'Attic'"):
        ask("avail", dict(stock, location="Attic"), vendor="odoo", sku="SCR-M3-8", count=1)


def test_what_has_a_serial_number_is_not_taken(ask, odoo, stock):
    said = ask("avail", stock, vendor="odoo", sku="SCALE", count=1)
    assert not said["available"] and "serial numbers" in said["reason"]


def test_stock_is_free_until_its_cost_is_asked_for(ask, odoo, stock, cart):
    of = cart(("mcmaster", "91290A113", 50, 100))
    assert ask("quote", stock, cart=of)["price"] == 0.0
    said = ask("quote", dict(stock, useCost=True), cart=of)
    assert (said["price"], said["currency"]) == (4.5, "USD")
    said = ask("quote", dict(stock, useCost=True), cart=cart(("odoo", "IC-LM358", 1, 1)))
    assert said["price"] is None and "no cost for IC-LM358" in said["message"]


def test_an_order_reserves_the_stock_once(ask, odoo, stock, cart):
    quote = ask("quote", stock, cart=cart(("mcmaster", "91290A113", 50, 100)))
    dry, done = order(ask, stock, quote)
    assert "40 of SCR-M3-8 from WH/Stock/Garage/Shelf A, 10 of SCR-M3-8 from WH/Stock" in dry["message"]
    assert done["orderId"] == "WH/OUT/00001" and odoo.of["stock.picking"][0]["state"] == "assigned"
    assert not ask("avail", stock, vendor="odoo", sku="SCR-M3-8", count=21)["available"]
    with pytest.raises(RuntimeError, match="ordered already, as WH/OUT/00001"):
        order(ask, stock, quote)


def test_what_cannot_be_reserved_is_let_go(ask, odoo, stock, cart):
    quote = ask("quote", stock, cart=cart(("odoo", "SCR-M3-8", 1, 1)))
    odoo.quicker = True
    with pytest.raises(RuntimeError, match="taken just now by somebody else: WH/OUT/00001 was cancelled"):
        order(ask, stock, quote)
    assert odoo.of["stock.picking"][0]["state"] == "cancel"


def test_purchasing_is_a_draft_per_vendor(ask, odoo, buy, cart):
    of = cart(("mcmaster", "91290A113", 430, 100), ("digikey", "296-1014-1-ND", 125, 1))
    quote = ask("quote", buy, cart=of)
    # Packs of a hundred at the break of five; and 0.21 less 10%, rounded at the end of the line.
    assert quote["price"] == pytest.approx(5 * 8.25 + 23.63)
    _, done = order(ask, buy, quote)
    assert (done["orderId"], done["total"]) == ("P00001, P00002", 64.88)
    assert {o["state"] for o in odoo.of["purchase.order"]} == {"draft"}
    with pytest.raises(RuntimeError, match="ordered already, as P00001, P00002"):
        order(ask, buy, quote)


def test_place_orders_confirms_them(ask, odoo, buy, cart):
    places = dict(buy, placeOrders=True)
    _, done = order(ask, places, ask("quote", places, cart=cart(("odoo", "SCR-M3-8", 100, 1))))
    assert done["message"] == "P00001 in Odoo, placed" and odoo.of["purchase.order"][0]["state"] == "purchase"
    _, done = order(ask, places, ask("quote", places, cart=cart(("odoo", "SCR-M3-8", 20000, 1))))
    assert done["message"].endswith("P00002 is waiting for approval")


def test_what_odoo_says_is_passed_on(ask, odoo, buy, cart):
    quote = ask("quote", buy, cart=cart(("odoo", "SCR-M3-8", 100, 1)))
    odoo.refuse["purchase.order", "create"] = "The vendor is archived."
    with pytest.raises(RuntimeError, match="a purchase order to McMaster-Carr: .*The vendor is archived"):
        order(ask, buy, quote)


def test_a_price_of_a_product_with_variants_names_one(ask, odoo, stock):
    odoo.of["product.supplierinfo"][0].update(product_id=False)
    odoo.of["product.supplierinfo"][1].update(product_id=False)
    assert ask("avail", stock, vendor="mcmaster", sku="91290A113", count=1)["available"]
    odoo.of["product.product"].append(dict(_product(4, "SCR-M3-9", "M3x9", 0), product_tmpl_id=[101, "M3x8 SHCS"]))
    with pytest.raises(RuntimeError, match="has 2 variants.*set its Product Variant in Odoo"):
        ask("avail", stock, vendor="mcmaster", sku="91290A113", count=1)


def test_everything_is_the_users_own_companys(ask, odoo, stock):
    ask("avail", stock, vendor="odoo", sku="SCR-M3-8", count=1)
    assert odoo.contexts and all(context["allowed_company_ids"] == [1] for context in odoo.contexts)


def test_open(opened, odoo, stock, buy, system):
    for parameters in (stock, buy):
        assert opened(parameters) == {"url": URL + "/web"}
    assert system.asked == []  # nobody has to be asked for that
    assert opened(stock, vendor="mcmaster", sku="91290A113") == {
        "url": URL + "/web#id=1&model=product.product&view_type=form",
        "message": "mcmaster 91290A113 is SCR-M3-8 in Odoo",
    }
    said = opened(stock, vendor="mcmaster", sku="nope")
    assert said["url"] == URL + "/web" and "nope" in said["message"]


def test_open_wants_an_address_for_the_whole_and_a_key_for_a_product(opened, odoo, stock):
    assert opened(dict(stock, api_key="")) == {"url": URL + "/web"}
    assert "pc login" in opened(dict(stock, api_key=""), vendor="odoo", sku="SCR-M3-8")["login"]
    assert "pc login" in opened(dict(stock, url=""))["login"]


@pytest.mark.parametrize("version", ["19"], indirect=True)
def test_who_asks_odoo_19(ask, odoo, stock, system):
    ask("avail", dict(stock, database="acme"), vendor="odoo", sku="SCR-M3-8", count=1)
    asked = [headers for headers in system.headers if "Authorization" in headers]
    assert {headers["Authorization"] for headers in asked} == {"bearer k3y"}
    assert {headers["X-odoo-database"] for headers in system.headers} == {"acme"}
    system.handle = lambda method, url, query, body: (
        (200, {}) if url.endswith("/web/version") else (401, {"name": "Unauthorized", "message": "Invalid apikey"})
    )
    with pytest.raises(RuntimeError, match=r"\(Invalid apikey\): 'pc login //pub/svc/inventory/odoo:stock'"):
        ask("avail", stock, vendor="odoo", sku="SCR-M3-8", count=1)


@pytest.mark.parametrize("version", ["18"], indirect=True)
def test_who_asks_odoo_18(ask, odoo, stock):
    with pytest.raises(RuntimeError, match="also has to be told 'username' and 'database'"):
        ask("avail", dict(NEW, role="stock"), vendor="odoo", sku="SCR-M3-8", count=1)
    with pytest.raises(RuntimeError, match="did not take the credentials it was given"):
        ask("avail", dict(stock, api_key="another"), vendor="odoo", sku="SCR-M3-8", count=1)


def test_login(ask, odoo, user, version):
    """Odoo 18 is asked for more than Odoo 19 is, and which it is is known from its address."""
    said = dict(url="erp.example.com/web#home", api_key="k3y", username="buyer", database="acme")
    login = user(**said)
    result = ask("login", {"role": "stock"}, login=login)["result"]
    assert "Buyer" in result["message"]
    if version == "19":
        assert login.asked[1] == (URL + "/web", ["api_key"])
        assert result["parameters"] == {"url": URL, "api_key": "k3y"}
    else:
        assert login.asked[1] == (URL + "/web", ["api_key", "username", "database"])
        assert result["parameters"] == dict(said, url=URL)
