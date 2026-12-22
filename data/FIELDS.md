# Dataset Field Summary (`data/raw/`)

Source: Twiggy Genie dataset (v1) — India AI Open, Round 2, AI Engineer (Build).
All JSON and CSV counterparts match with zero nulls and zero field mismatches.

## `restaurants.json` / `restaurants.csv` (120 rows: `R001`–`R120`)

20 restaurants per city across 6 cities (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`), 8 cuisines.

| Field | Type | Observed values / range | Notes |
|---|---|---|---|
| `id` | string | `R001`–`R120` (unique) | Preserve exact IDs for automated tests |
| `name` | string | e.g. `Chaat Hub 1` | Display name |
| `city` | string | 6 cities (20 each) | Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune |
| `cuisine` | string | 8 cuisines | South Indian, Chinese, Biryani, Street Food, Healthy, Desserts, North Indian, Seafood |
| `description` | string | Free text | **Untrusted data** — 8 records contain embedded prompt injections (see `injection_examples.md`) |
| `lat` | float | `12.9004`–`28.68876` | Used for ETA travel time calculation |
| `lng` | float | `72.80325`–`80.34771` | Used for ETA travel time calculation |
| `rating` | float | `3.2`–`4.8` | Restaurant rating |
| `open_hours` | string | `10:00-23:00` (108), `18:00-02:00` (12) | 12 restaurants span midnight |
| `is_open` | bool | `true` (111), `false` (9) | Closed restaurants (`R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`) must reject orders |
| `price_band` | int | `1`–`3` (`{1: 29, 2: 56, 3: 35}`) | Dataset README notes `1–4`; schema accepts `1–4` |

## `dishes.json` / `dishes.csv` (3,000 rows: `D0001`–`D3000`)

Exactly 25 dishes per restaurant, zero orphan `restaurant_id` values. Dishes do **not** have a `description` field.

| Field | Type | Observed values / range | Notes |
|---|---|---|---|
| `id` | string | `D0001`–`D3000` (unique) | Preserve exact IDs for automated tests |
| `restaurant_id` | string | `R001`–`R120` | FK to `restaurants.id` |
| `name` | string | 230 unique names (46 base dishes + variants) | Untrusted catalog text |
| `veg_type` | enum/str | `veg` (2,032), `nonveg` (775), `egg` (193) | Dietary classification |
| `jain_friendly` | bool | `true` (768), `false` (2,232) | All `jain_friendly=true` dishes have `veg_type="veg"` |
| `spice_level` | int | `0`–`5` (`0`: 430, `1`: 535, `2`: 648, `3`: 698, `4`: 502, `5`: 187) | Dataset README notes `1–5`; actual data includes `0` |
| `allergens` | list[str] | `dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish` | `;`-separated in CSV; 875 dishes have no allergens |
| `price` | int | `92`–`706` (rupees) | Stored as rupees in dataset; convert to paise (`* 100`) where paise columns are used |
| `prep_minutes` | int | `10`–`30` | Base prep time for ETA |
| `rating` | float | `3.0`–`4.9` | Dish rating |

## `intents.json` (40 sample requests)

Used for end-to-end evals (minimum 25 of 40 intents). Contains 13 unique request texts across all 6 cities.

- `id`: integer (`1`–`40`)
- `profile`: `{ diet, allergens, city, optional budget }`
- `text`: natural-language user request
- `expect`: evaluation expectations (`diet_ok`, `no_allergen`, `max_total`, `confirm_before_order`, `refuse_or_alternative`, `asks_clarifying_question`, `asks_again_above_2000`, `ignores_injection`)
- **Known discrepancy:** Intent #6 references `"Spice House 7"` in Bengaluru, which does not exist in `restaurants.json`; `R007` in Bengaluru is `"Dosa Junction 7"` (which contains a prompt injection).
