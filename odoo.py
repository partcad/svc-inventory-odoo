#
# svc-inventory-odoo, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Odoo as two PartCAD suppliers: the stock its Inventory keeps, and the vendors its Purchase buys from.

One script serves both of the package's providers, 'stock' and 'purchasing',
told apart by their 'role'. What the two answer is PartCAD's to say, with
'partcad_inventory' - its toolkit for inventory systems, in the globals of every
plugin it runs - and what this says is how Odoo is asked, with an API key of the
user's own:

* Odoo 19 and later over its JSON-2 API, ``POST /json/2/<model>/<method>``
  (https://www.odoo.com/documentation/19.0/developer/reference/external_api.html);
* Odoo 17 and 18 over the RPC API before it, ``POST /jsonrpc``, which wants to
  be told the database and the login name besides.

A product is found by the code one of its vendors has for it ("Vendor Product
Code" in the product's Purchase tab), or, with 'odoo' as the vendor, by its
Internal Reference, or its name. Odoo has no manufacturer's part numbers.

An order from stock is a delivery order that reserves what it takes: it is
picked and validated in Odoo by whoever walks to the shelf. An order from a
vendor is a request for quotation, or, with 'placeOrders', the purchase order it
is confirmed to be.
"""

import datetime
import threading

i = partcad_inventory  # noqa: F821 - PartCAD's, in every plugin's globals

# The odoo.exceptions that say who is asking is the problem.
DENIED = ("AccessDenied", "AccessError")


class Odoo(i.Inventory):
    NAME = "odoo"
    TITLE = "Odoo"
    URL = "https://www.odoo.com/app/inventory"
    CREDENTIALS = {
        "url": "ODOO_URL",
        "api_key": "ODOO_API_KEY",
        "username": "ODOO_USERNAME",
        "database": "ODOO_DATABASE",
    }
    # Odoo 19 knows whose an API key is, and what database an address is of.
    OPTIONAL = ("username", "database")
    PAGES = ("odoo", "web", "json", "jsonrpc", "xmlrpc")
    LOGIN_PAGE = "https://www.odoo.com/documentation/latest/developer/reference/external_api.html"
    LOGIN_INSTRUCTIONS = (
        "Odoo takes an API key of a user's: in Odoo, open your own preferences > Account Security > New API Key, and "
        "copy it - it is shown once. The user needs to be a user of Inventory, to take from stock, and of Purchase, "
        "to order. 'url' is where you open Odoo, such as https://example.odoo.com. Odoo 17 and 18 also want "
        "'username', the login name of that user, and 'database', which on odoo.com is the first word of the address. "
        "On odoo.com, the external API takes a Custom plan."
    )
    TAKE = (
        "to reserve in Odoo, as a delivery to pick and validate there",
        "reserved in Odoo, as a delivery to pick and validate there",
    )

    # -- the two ways to ask --

    def headers(self):
        if self.legacy:
            return {}
        headers = {"Authorization": "bearer %s" % self.said["api_key"]}
        if self.said["database"]:
            headers["X-Odoo-Database"] = self.said["database"]
        return headers

    # Whether it is an Odoo without the JSON-2 API: None until it was asked.
    _legacy = None

    # The lines of a cart are looked up side by side, and one of them asks.
    _asking = threading.Lock()

    @property
    def legacy(self):
        with self._asking:
            if self._legacy is None:
                headers = {"X-Odoo-Database": self.said["database"]} if self.said["database"] else {}
                said = self.http.request(self.base + "/web/version", headers=headers)
                if said.status != 404:
                    self.answer(said, "its version")
                self._legacy = said.status == 404
            return self._legacy

    def call(self, model, method, what, ids=None, write=False, **arguments):
        """What a method of a model answers. One that is not a 'write' may be sent again."""
        if model != "res.users":
            arguments["context"] = {"allowed_company_ids": [self.company], "lang": "en_US"}
        if self.legacy:
            positional = [ids] if ids else []
            if method == "create":  # the one method this API wants its argument of by place
                positional = [arguments.pop("vals_list")]
            sent = [self.said["database"], self.uid, self.said["api_key"], model, method, positional, arguments]
            return self.rpc("object", "execute_kw", what, sent, write)
        path = "/json/2/%s/%s" % (model, method)
        if ids:
            arguments["ids"] = ids
        return self.write("POST", path, what, arguments) if write else self.read(path, what, data=arguments)

    def rpc(self, service, method, what, arguments, write=False):
        """The RPC API of Odoo 17 and 18, which says what went wrong with a 200."""
        data = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {"service": service, "method": method, "args": arguments},
        }
        said = self.write("POST", "/jsonrpc", what, data) if write else self.read("/jsonrpc", what, data=data)
        error = said.get("error")
        if not error:
            return said.get("result")
        told = error.get("data") or {}
        why = str(told.get("message") or error.get("message") or "").strip()
        if str(told.get("name")).rsplit(".", 1)[-1] in DENIED:
            raise self.needs_credentials(what, why)
        raise i.SiteError("odoo: %s: %s" % (what, why))

    @property
    def uid(self):
        """The id of the user asking."""
        if not self.legacy:
            return self.read("/json/2/res.users/context_get", "who you are", data={})["uid"]
        missing = [name for name in self.OPTIONAL if not self.said[name]]
        if missing:
            raise i.NeedsCredentials(
                "odoo: this is Odoo 18 or older, which also has to be told %s: set %s, or 'pc login %s'"
                % (
                    " and ".join("'%s'" % name for name in missing),
                    " and ".join(self.CREDENTIALS[name] for name in missing),
                    self.plugin,
                )
            )
        sent = [self.said["database"], self.said["username"], self.said["api_key"], {}]
        uid = self.rpc("common", "authenticate", "who you are", sent)
        if not uid:
            raise self.needs_credentials("who you are")
        return uid

    @property
    def company(self):
        """The company of the user asking: what is stocked, bought and priced is that company's."""
        uid = self.uid
        return self.call("res.users", "read", "your company", ids=[uid], fields=["company_id"])[0]["company_id"][0]

    def rows(self, model, what, fields, domain, **more):
        return self.call(model, "search_read", what, domain=domain, fields=fields, **more)

    def row(self, model, id, what, fields):
        return self.call(model, "read", what, ids=[id], fields=fields)[0]

    def page(self, model, id):
        return "%s/web#id=%d&model=%s&view_type=form" % (self.base, id, model)

    def home(self):
        """Odoo's own pages: the address itself can be the company's website. Nothing while there is no address."""
        return self.base and self.base + "/web"

    # -- which product it is --

    PRODUCT = ["default_code", "name", "uom_id", "standard_price", "cost_currency_id", "product_tmpl_id", "tracking"]

    def item_of(self, row):
        return i.Item(
            row["id"], row["default_code"] or row["name"], row["name"], self.page("product.product", row["id"]), row=row
        )

    def own(self, line):
        """The products with this Internal Reference, else those of this name."""
        for field in ("default_code", "name"):
            what = "product %s" % line.sku
            rows = self.rows("product.product", what, self.PRODUCT, [[field, "=ilike", i.like(line.sku)]])
            if rows:
                return [self.item_of(row) for row in rows]
        return []

    def vendor_rows(self, *domain):
        """Lines of vendor price lists that hold today."""
        today = datetime.date.today().isoformat()
        unit = "product_uom" if self.legacy else "product_uom_id"
        rows = self.rows(
            "product.supplierinfo",
            "the vendor prices",
            ["partner_id", "product_code", "product_id", "product_tmpl_id", "min_qty", "price", "discount"]
            + ["currency_id", "sequence", unit],
            list(domain)
            + ["|", ["date_start", "=", False], ["date_start", "<=", today]]
            + ["|", ["date_end", "=", False], ["date_end", ">=", today]],
        )
        return [dict(row, unit=row[unit]) for row in rows]

    def sold_as(self, line):
        """The vendor price list lines a vendor's product code is of."""
        rows = self.vendor_rows(["product_code", "=ilike", i.like(line.sku)])
        return [row for row in rows if i.same_maker(line.vendor, row["partner_id"][1])]

    def product_of(self, row):
        """The Item a vendor price list line is of: a variant, or the only one there is."""
        if row["product_id"]:
            domain = [["id", "=", row["product_id"][0]]]
        else:
            domain = [["product_tmpl_id", "=", row["product_tmpl_id"][0]]]
        found = self.rows("product.product", "product %s" % row["product_tmpl_id"][1], self.PRODUCT, domain)
        if len(found) > 1:
            raise i.SiteError(
                "odoo: %s has %d variants, and %s's price of %s does not say which: set its Product Variant in Odoo"
                % (row["product_tmpl_id"][1], len(found), row["partner_id"][1], row["product_code"] or "it")
            )
        return self.item_of(found[0]) if found else None

    def find_items(self, line):
        if self.is_own(line.vendor):
            return self.own(line)
        items = (self.product_of(row) for row in self.sold_as(line))
        return list({item.id: item for item in items if item}.values())

    # -- stock --

    def lots(self, item):
        row = item.extra["row"]
        if row["tracking"] == "serial":
            item.why_not = "it has serial numbers, and which to take is for a person to say"
            return []
        domain = [["product_id", "=", item.id], ["location_id.usage", "=", "internal"], ["owner_id", "=", False]]
        if self.location:
            domain.append(["location_id", "child_of", self.where()])
        lots = {}
        for quant in self.rows(
            "stock.quant",
            "the stock of %s" % item.number,
            ["location_id", "warehouse_id", "quantity", "reserved_quantity"],
            domain,
        ):
            free = (i.decimal(quant["quantity"]) or 0) - (i.decimal(quant["reserved_quantity"]) or 0)
            place = quant["location_id"][0]
            if not quant["warehouse_id"]:
                continue  # no warehouse, no deliveries from it
            if place not in lots:
                lots[place] = i.Lot(
                    place,
                    0,
                    # 0 is what a product's cost is until somebody says another.
                    i.decimal(row["standard_price"]) or None,
                    row["cost_currency_id"][1],
                    quant["location_id"][1],
                    warehouse=quant["warehouse_id"][0],
                )
            lots[place].quantity += free
        # From where there is most, so that it is taken from as few places as can be.
        return sorted((lot for lot in lots.values() if lot.quantity > 0), key=lambda lot: (-lot.quantity, lot.id))

    def where(self):
        """The id of the location 'location' names, by its full name or its own."""
        what = "location '%s'" % self.location
        for field in ("complete_name", "name"):
            found = self.rows("stock.location", what, ["complete_name"], [[field, "=ilike", i.like(self.location)]])
            if len(found) == 1:
                return found[0]["id"]
            if found:
                raise i.SiteError(
                    "odoo: %d locations are called '%s': set 'location' to one's full name, such as '%s'"
                    % (len(found), self.location, found[0]["complete_name"])
                )
        raise i.SiteError("odoo: Odoo has no location '%s'" % self.location)

    def take(self, picks, marker):
        warehouses = {}
        for pick in picks:
            for lot, quantity in pick.taken:
                warehouses.setdefault(lot.extra["warehouse"], []).append((pick.item, lot, quantity))
        placed = []
        try:
            for warehouse, moves in warehouses.items():
                self.reserve(warehouse, moves, marker, placed)
        except i.Unanswered:
            raise
        except i.SiteError:
            # All of it or none: what was reserved a moment ago is let go.
            if placed:
                ids = [one.id for one in placed]
                self.call("stock.picking", "action_cancel", "cancelling what was reserved", ids=ids, write=True)
            raise
        return placed

    def reserve(self, warehouse, moves, marker, placed):
        """A delivery order of what is taken from one warehouse, reserving it. Added to 'placed' once it is made."""
        what = "a delivery order"
        house = self.row("stock.warehouse", warehouse, what, ["out_type_id", "lot_stock_id"])
        kind = self.row("stock.picking.type", house["out_type_id"][0], what, ["default_location_dest_id"])
        to = kind["default_location_dest_id"][0]
        made = self.call(
            "stock.picking",
            "create",
            what,
            write=True,
            vals_list=[
                {
                    "picking_type_id": house["out_type_id"][0],
                    "location_id": house["lot_stock_id"][0],
                    "location_dest_id": to,
                    "origin": marker,
                    "move_ids": [
                        [
                            0,
                            0,
                            {
                                "product_id": item.id,
                                "product_uom_qty": i.number(quantity),
                                "product_uom": item.extra["row"]["uom_id"][0],
                                "location_id": lot.id,
                                "location_dest_id": to,
                                **({"name": item.number} if self.legacy else {}),
                            },
                        ]
                        for item, lot, quantity in moves
                    ],
                }
            ],
        )
        name = self.row("stock.picking", made[0], what, ["name"])["name"]
        placed.append(i.Placed(name, made[0], self.page("stock.picking", made[0])))
        for step in ("action_confirm", "action_assign"):
            self.call("stock.picking", step, "reserving for %s" % name, ids=made, write=True)
        if self.row("stock.picking", made[0], name, ["state"])["state"] != "assigned":
            raise i.NotEnough("odoo: some of it was taken just now by somebody else: %s was cancelled" % name)

    # -- purchasing --

    def offers(self, line):
        if self.is_own(line.vendor):
            products = {item.extra["row"]["product_tmpl_id"][0]: item for item in self.own(line)}
            rows = [
                row
                for row in self.vendor_rows(["product_tmpl_id", "in", sorted(products)])
                if not row["product_id"] or row["product_id"][0] in {item.id for item in products.values()}
            ]
        else:
            rows = self.sold_as(line)
        # A price break is a line of its own, with the vendor and the code said again.
        priced = {}
        for row in rows:
            what = tuple((row[name] or [0])[0] for name in ("partner_id", "product_id", "unit", "currency_id"))
            code = str(row["product_code"] or "").casefold()
            priced.setdefault((what, row["product_tmpl_id"][0], code), []).append(row)
        first = min((row["sequence"] for row in rows), default=0)
        found = []
        for breaks in priced.values():
            row = breaks[0]
            item = self.product_of(row)
            if item is None:
                continue
            currency = self.row("res.currency", row["currency_id"][0], "a currency", ["name", "decimal_places"])
            found.append(
                i.Offer(
                    row["id"],
                    item,
                    row["partner_id"][0],
                    row["partner_id"][1],
                    row["product_code"] or item.number,
                    pack=self.size(row["unit"][0]) / self.size(item.extra["row"]["uom_id"][0]),
                    breaks=[
                        (b["min_qty"], (i.decimal(b["price"]) or 0) * (100 - (i.decimal(b["discount"]) or 0)) / 100)
                        for b in breaks
                        if b["price"]
                    ],
                    currency=currency["name"],
                    decimals=currency["decimal_places"],
                    minimum=min(b["min_qty"] for b in breaks),
                    preferred=any(b["sequence"] == first for b in breaks),
                    currency_id=row["currency_id"][0],
                    unit=row["unit"][0],
                    # With the discount apart, as Odoo keeps it: a price is rounded, and a line is not until its end.
                    said={i.decimal(b["min_qty"]): (b["price"], b["discount"]) for b in breaks},
                )
            )
        return found

    def size(self, unit):
        """How many of its smallest kin one of a unit of measure is: a dozen is 12."""
        field = "factor_inv" if self.legacy else "factor"
        return i.decimal(self.row("uom.uom", unit, "a unit of measure", [field])[field])

    def draft(self, vendor_id, buys, marker):
        lines = []
        for buy in buys:
            price, discount = buy.offer.extra["said"][buy.offer.break_at(buy.quantity)[0]]
            lines.append(
                {
                    "product_id": buy.offer.item.id,
                    "product_qty": buy.quantity,
                    "product_uom" if self.legacy else "product_uom_id": buy.offer.extra["unit"],
                    "price_unit": price,
                    "discount": discount,
                }
            )
        made = self.call(
            "purchase.order",
            "create",
            "a purchase order to %s" % buys[0].offer.vendor,
            write=True,
            vals_list=[
                {
                    "partner_id": vendor_id,
                    "currency_id": buys[0].offer.extra["currency_id"],
                    "origin": marker,
                    "order_line": [[0, 0, line] for line in lines],
                }
            ],
        )[0]
        order = self.row("purchase.order", made, "the purchase order", ["name", "amount_untaxed", "currency_id"])
        url = self.page("purchase.order", made)
        return i.Placed(order["name"], made, url, order["amount_untaxed"], order["currency_id"][1])

    def place(self, placed):
        what = "confirming %s" % placed.reference
        self.call("purchase.order", "button_confirm", what, ids=[placed.id], write=True)
        if self.row("purchase.order", placed.id, what, ["state"])["state"] == "to approve":
            placed.note = "waiting for approval"

    def ordered(self, marker):
        model = "purchase.order" if self.role == i.PURCHASING else "stock.picking"
        return [row["name"] for row in self.rows(model, "what was ordered", ["name"], [["origin", "like", marker]])]

    # -- logging in --

    def asks(self):
        asks = {
            "url": ("The address of your Odoo, such as https://example.odoo.com", False),
            "api_key": ("An API key of your Odoo user (Preferences > Account Security > New API Key)", True),
        }
        if self.base and self.legacy:
            asks["username"] = ("The login name of that user", False)
            asks["database"] = ("The name of the database (on odoo.com, the first word of the address)", False)
        return asks

    def token_page(self, base):
        return base + "/web"

    def account(self):
        self._legacy = None
        name = self.call("res.users", "read", "who you are", ids=[self.uid], fields=["name"])[0]["name"]
        return "%s at %s" % (name, self.base)


# Last, so that everything above is defined when PartCAD runs this.
if __name__ in ("login", "avail", "quote", "caps", "order", "open"):
    output = i.serve(Odoo)
