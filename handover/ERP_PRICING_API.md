# NJT's ERP pricing API (for the purchase agent)

For NJT's ERP team, and for whoever looks after the agent. Updated 3 Dec 2026.

The agent prices a trader's offer with NJT's own ERP. It does that through a small read-only API that lives inside the ERP. The API takes an offer's attributes (item group, model, processor, RAM, storage) and returns the ERP's buy price for them, worked out by the Item Wizard's own calculation. It works whether or not an Item exists for that exact configuration. How the agent turns the answer into a target price, and what happens when the ERP can't price an offer, is in `pricing_logic.md`.

## 1. Where it is, and its status

| | |
|---|---|
| Repository | NJT's `NJ-P1-Features` (the Frappe app `nj_p1_features`), branch `nj-p4-v2` |
| The API | `nj_p1_features/nj_p1_features/api/agent_pricing.py` |
| The shared calculation | `nj_p1_features/nj_p1_features/doctype/item_wizards/shopify_price_core.py`: the Item Wizard's sum, moved out of `item_wizards.py` into one function so the website and the API use the same code. The website's prices are unchanged by the move (checked item by item before it was committed). |
| Commits | `635db74` (the API, As Is), `67a7563` (the Grade A price beside it) |
| Status on 3 Dec 2026 | committed to `nj-p4-v2`, **not yet deployed**. The agent is already set to use it (`erp_pricing.source: erp`) and prices with its own engine until the API answers. |

## 2. Deploying it

The change adds Python only: no new DocType and no new field. Deploy the branch as NJT deploys its ERP app (update the app's code, then restart the bench). No migration is needed.

The Grade A price reads `grade_a_factor_k` and `grade_a_factor_c` from NJ Settings' ROCE item group table (NJ Settings Item Group Table), the fields NJT added on 30 Nov. If they are missing or empty, the API still returns the As Is price, with `grade_a_cost` empty.

After the deploy, the agent picks the API up by itself within the hour (`erp_pricing.refresh_minutes`), with no restart. The Control tab's "ERP: … our engine prices meanwhile" warning then clears, and the Offers Log's `price_source` starts showing `ERP`.

## 3. The key

Both methods check a key in the `X-Purchase-Agent-Key` header:
- `purchase_agent_api_key` in the site config, when NJT sets one;
- otherwise the internal MCP's key (MCP Settings, `api_key`, the same key the internal MCP endpoint checks).

The header is not `Authorization: Bearer`, which Frappe would take as its own OAuth token. The methods are open to guests in Frappe's sense, so no ERP login is needed, but without the right key they answer 401.

The agent keeps the key in its `.env` as `ERP_MCP_API_KEY` (`DEPLOYMENT.md` §8a shows how to add it without it ever showing on screen). To change the key, change it in the ERP (the site config key, or MCP Settings, which also changes the internal MCP's key), put the new one in the agent's `.env`, then restart the agent.

## 4. The two methods

Both live under `https://erp.newjaisa.com/api/method/nj_p1_features.nj_p1_features.api.agent_pricing.`, and both answer in Frappe's usual `{"message": …}`.

### `price_offers` (POST)

One offer, or a whole stock list in one call, at most 500 offers. The form field `offers` holds a JSON list of offers (a single offer object is accepted too):

```json
[{
  "ref": "any id of yours, echoed back",
  "item_group": "Laptops",
  "model": "Latitude 5490",
  "attributes": [
    {"attribute": "Processor Type1", "attribute_value": "Intel Core i5 8th Gen"},
    {"attribute": "RAM Capacity", "attribute_value": "8 GB DDR4"},
    {"attribute": "Storage Capacity", "attribute_value": "256 GB SSD"}
  ]
}]
```

The example's values are illustrative. Values and models must be named exactly as the ERP holds them; `pricing_values` lists them.

- `item_group` is one of `Laptops`, `Chromebooks`, `MacBooks`, `Desktops`, `Full Set Desktops`, `Chromeboxes` or `AIO`.
- The processor, RAM and storage are required, and so is the model. The API accepts several attribute names for each (for example `Processor`, `Processor Type` or `Processor Type1`).
- A processor of 5th gen or later with RAM that isn't a DDR4 row is priced on the `<size> DDR4` row, as the Item Wizard does, so that row must carry a value too.

The answer is `{"message": {"count": <offers sent>, "results": [one result per offer, in order]}}`. Each result:

| Field | Meaning |
|---|---|
| `ref` | as sent |
| `status`, `complete` | `success` and true when priced; `validation_failed` and false when not |
| `base_cost` | **the As Is buy price, GST included**: the Item Wizard's sum of the model, processor, RAM and storage values in the item group's column (`price_field`: laptop or desktop) |
| `selling_price` | the ERP's selling price for that cost (the As Is K and C) |
| `grade_a_cost` | the Grade A buy price, GST included: Grade A K × `selling_price` − Grade A C, from NJ Settings' ROCE item group table (the group's own row, else the Laptops row for laptop-column groups, else Desktops). Empty when no Grade A pair is set. |
| `components`, `model`, `ddr4_adjustment` | each value looked up, with its price and any issue |
| `price_breakup`, `pricing` | the sum's parts, and the K and C used |
| `warnings` | issues with attributes that aren't required (they don't stop a price) |
| `errors` | why it isn't priced: each names what is `required` (`processor`, `ram`, `storage`, `model`, `ram_ddr4_adjustment`) and the `issue` (`price_row_missing`: the value isn't in the ERP; `price_missing_or_zero`, `model_price_missing_or_zero`: it is there with no value or 0; `required_attribute_missing_from_offer`, `required_model_missing_from_offer`, `unsupported_item_group`, `calculated_base_cost_is_zero`, `calculated_selling_price_is_zero`) |

No price is returned when any required value is missing or zero: the same strict checks as the ERP's own `api/pricing.get_item_price`.

### `pricing_values` (GET or POST)

What the ERP can price by, never the prices themselves:
- `attributes`: for `Processor Type1`, `RAM Capacity`, `Storage Capacity` and `MODEL`, each value with `[laptop column has a value, desktop column has a value]`;
- `models`: each model with its item group, whether it has a price, its brand (from the Items that carry it) and how many Items use it;
- `version`: a hash that changes whenever any of that changes.

## 5. How the agent uses it

- **Names.** The agent reads `pricing_values` every hour and keeps a copy on disk for a restart. It names each offer the ERP's way (`njt/erp_map.py`), and asks the trader only what the ERP prices by (the model, processor, RAM and storage, with the deal terms). It doesn't ask the brand when the ERP holds the model under one brand.
- **Prices.** Offers go to `price_offers`, a stock list in one call (in parts of 500). The cash targets are:
  - As Is: `base_cost` ÷ 1.09 (`pricing.cash_gst_factor`: NJT counts a cash price at × 1.09 against its GST-inclusive price);
  - Grade A: `grade_a_cost` ÷ 1.18 (`erp_pricing.grade_a_cash_factor`, as NJT confirmed on 2 Dec).
- **When the ERP can't price an offer, the agent's own engine does** (the one that reproduces NJT's quotation sheets, `pricing_logic.md`):
  - a barebone (no RAM or no disk): always the engine, nothing for NJT to add;
  - no model named: the trader is asked once ("Which model is it, sir?"), and if it stays unnamed, the engine prices it;
  - a value or model the ERP lacks, or holds at 0: the engine prices it, and the Escalations tab gets one row per missing value ("ERP value missing", counting the offers that waited on it, and saying when it was added), so NJT adds it;
  - Grade A while `grade_a_cost` is empty: the engine's Grade A target (flagged `grade_a_from_engine`);
  - the ERP not answering within 8 s, answering an error, or answering something that isn't this API: the engine prices everything (flagged `erp_unavailable`), the Control tab says why, no Escalations rows are made, and the ERP is tried again within the hour.
- **The sheet** says whose target each offer has: the Offers Log's `price_source` (`ERP`, or the engine and why), and a Price Source column on each line of a lot's quotation.
- **Settings** (`config/njt.yaml`, `erp_pricing`):

| Setting | Now | What it does |
|---|---|---|
| `source` | `erp` | `erp`: the ERP's price first; `engine`: the agent's engine only |
| `base_url` | `https://erp.newjaisa.com` | the ERP's address |
| `timeout_seconds`, `refresh_minutes`, `max_offers` | 8, 60, 500 | how long to wait, how often to re-read `pricing_values`, offers per call |
| `grade_a`, `grade_a_cash_factor` | on, 1.18 | use the ERP's Grade A price when it comes back; its cash divisor |
| `ask_only_what_it_prices`, `also_ask` | on, none | ask only what the ERP prices by; anything else to ask (for example the graphics card, once the ERP prices it) |

Counters still wait for a buyer's approval while `pricing.rules_confirmed` is off, so no ERP price reaches a trader before NJT has checked the ERP's prices.

## 6. Checking it after the deploy

On any machine, with the key typed in (never shown, never in the shell's history):

```
read -rsp 'Key: ' K; echo
curl -s -o /dev/null -w '%{http_code}\n' -X POST -H "X-Purchase-Agent-Key: $K" \
  https://erp.newjaisa.com/api/method/nj_p1_features.nj_p1_features.api.agent_pricing.pricing_values
unset K
```

- **200:** deployed, and the key is right.
- **401:** deployed, but the key is wrong.
- **Any other code:** the method isn't there yet (before the deploy, the ERP answered 417).

Then compare a price: send `price_offers` the attributes of an existing Item, and check that `base_cost` equals what the Item Wizard gives that Item.

## 7. Keeping it right

What the API returns is only as good as the ERP's values:
- each processor, RAM and storage value on Item Attribute Value, in the laptop and desktop columns;
- each model's `model_price` on Models;
- the As Is and Grade A K and C on NJ Settings' ROCE item group table.

When an offer needs a value the ERP lacks, the agent's Escalations row names it. Add it in the ERP, and the agent picks it up at its next hourly read. Changing `shopify_price_core.py` changes the website's prices and the agent's together, because both use it.
