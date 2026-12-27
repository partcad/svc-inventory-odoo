# Odoo for PartCAD

[Odoo](https://www.odoo.com/app/inventory) as two suppliers of what your [PartCAD](https://partcad.org) designs are made of,
made for `//pub/svc/inventory/odoo` in the public index:

* **`:stock`** is what is on your shelves already. What is reserved for something else is not
  there. When there are too few for what you need, those are taken and only the rest is bought.
  It is free of charge, or, with `useCost`, at the cost Odoo has for it;
* **`:purchasing`** is the vendors Odoo knows, at the prices it has for them. An order is a
  purchase order in Odoo, left for you to review and send.

Both are one script, `odoo.py`, over [Odoo's API](https://www.odoo.com/documentation/19.0/developer/reference/external_api.html). They need PartCAD 0.10.149 or
newer.

## Setting it up

Import this package into yours and list both among its suppliers. What is on the shelf is free,
so it is taken from there before anything is bought:

```yaml
dependencies:
  odoo:
    type: git
    url: https://github.com/partcad/svc-inventory-odoo

suppliers:
  "odoo:stock":
  "odoo:purchasing":
```

Make an API key in Odoo: your **Preferences > Account Security > New API Key**. The user needs
to be a user of Inventory, to take from stock, and of Purchase, to order. Then:

```shell
pc login odoo:stock
```

which asks for Odoo's address and the key, checks them, and saves them for both providers. Odoo
17 and 18 also have to be told the user's login name and the database, and are asked about
when that is what is found at the address. `ODOO_URL`, `ODOO_API_KEY`, `ODOO_USERNAME` and
`ODOO_DATABASE` do as well.

**On odoo.com the external API takes a Custom plan**; an Odoo of your own has no such limit.

## Using it

```shell
pc supply find :my-robot#1
pc supply quote :my-robot#1
pc supply order --provider odoo:stock <the cart id it printed>
```

A part is looked up by the `vendor` and `sku` it declares:

| the part's `vendor` | its `sku` is |
| --- | --- |
| a vendor in Odoo | the Vendor Product Code in the product's Purchase tab |
| `odoo` | the product's Internal Reference, or its name |

Odoo has no manufacturers. A part that names its manufacturer is found by listing the
manufacturer as a vendor, or by its Internal Reference with `odoo` as the vendor.

| `pc supply order` of | does in Odoo |
| --- | --- |
| `:stock` | **reserves the stock** with a delivery order per warehouse, to be picked and validated in Odoo; a `PartCAD-...` marker is its source document |
| `:purchasing` | makes a **request for quotation** per vendor, or a confirmed purchase order with `placeOrders` |

`pc supply order` says what it is about to do and what it comes to, and asks first. A quote is
ordered once: what it made is looked for by its marker, and a second order of the same quote is
refused.

```shell
pc supply open -p odoo:stock :my-robot
```

opens the product in Odoo, in the browser `pc login` uses. **Find in...** on a part in PartCAD's
editor extension does the same. Without a part, or with one Odoo does not have, Odoo's first page
opens. This needs a PartCAD that has `pc supply open`.

## Settings

Enrich a provider in your package, and list that one among its suppliers:

```yaml
providers:
  shelves:
    type: enrich
    source: "odoo:stock"
    with:
      useCost: true
      location: Garage
```

or set them for yourself in `~/.partcad/config.yaml`, under `parameters:` and the full name of
the provider, the one `pc login` said.

| | | |
| --- | --- | --- |
| `:stock` | `useCost` | Count what is taken at the cost Odoo has for it, and not as free (0.00). What has no cost there has no price then |
| `:stock` | `location` | Take from this place alone, and what is inside it |
| `:stock` | `currency` | What to say 0.00 in. Yours unless said |
| `:purchasing` | `placeOrders` | Place the purchase orders, rather than leaving them as drafts |

## Good to know

* Stock counts less what is reserved, in internal locations, and not when it is somebody
  else's. What is tracked by serial number is left for a person to pick.
* `useCost` counts the product's Cost. 0 is what it is until somebody enters another, and is
  not taken for one.
* A price is the vendor's line in the product's Purchase tab: the one that holds today for the
  quantity, in the unit it is sold in, less its discount.
* Everything is of the company the user is logged in to.
* An order over what a user may approve is made, and waits for approval in Odoo.
* When there are fewer than you need, `pc supply` takes those from here and asks your next
  supplier for the rest: with four of ten screws free, six are bought. That takes PartCAD
  0.10.155 or newer; an older one takes all of a part from one supplier.
* An order is of all that was quoted: when some of it is no longer there, nothing is taken.
* A quote is before tax and shipping, and in one currency.

## What it was checked against

Run by hand against Odoo 19 Community, over its JSON-2 API, and Odoo 18 Community, over the RPC
API before it, for everything in this README but `pc supply open`. Not run against
Odoo 17, which has the API of 18, nor against odoo.com.

## Tests

```shell
pip install partcad pytest
pytest
```
