# site_staff.sql

What central tells each site beside rights and cards: who may sign in to the site's own admin pages, what doors and cards are called, and which visitor cards the site may hand out while it is offline. It also takes in those visits afterwards, for review.

| | |
|---|---|
| Runs in | The central database, after [site_offline](site_offline.md) |
| Other side | [site_admin](site_admin.md) and [site_visitors](site_visitors.md) in each site's own database |
| The same rules in the demo | `web/sisal_web/sites.py` (`site_admin_data`) and `web/sisal_web/site_visits.py` |

## Who may sign in at a site

`site_staff(site)` gives the people who already may do the work in central, and nobody else:

| Role there | Who |
|---|---|
| `admin` | May change access at the whole site |
| `issuer` | May stop cards at the whole site |

A right to only a part of the site gives nothing there, and neither does an emergency account. When an admin right or an account ends, two triggers (`trg_queue_staff`) queue a sync of the most urgent kind. A site that is offline goes by the end date it already has.

## Visitor cards

| Object | Purpose |
|---|---|
| `site_visitor_card` | Blank cards, locked in at a site. At most 50 in use for each |
| `add_visitor_card(location, card_no, qr_ref)`, `retire_visitor_card(card)` | For admins of the whole site, not issuers |
| `site_visitor_data(site)` | What the site gets: the cards, the doors that every guest may open, and the settings for guests |
| `site_visit` | What a site did by itself. Names are encrypted |
| `save_site_visit(...)` | Takes in one visit, for `app_sync`. **The application must check the signature first, and encrypt the names.** Only the end of a visit can be added later |
| `review_site_visit(visit, in_order, note)` | For an admin of the site who neither made nor approved the visit. A note is needed when something was not in order |
| `delete_old_site_visits()` | For the nightly job: 30 days after the visit. The log says if nobody had reviewed it |
| `need_site_admin(location)` | The check that they share |

The security log has every card added and retired, every visit and every review, without names.

A visit is **the site's word**. Central could not check anything at the time, not even whether the visitor is blocked, which is why each one is reviewed.

## What it replaces

`fetch_package()` is renamed `fetch_rights()` and wrapped. The package gets one more key, `site_admin`, made by `site_admin_data(site)`:

```json
{"staff":    [{"ref": "…", "person": "…", "username": "adm-maja", "role": "admin", "to": 1789000000}],
 "doors":    [{"ref": "…", "name": "B1 reception", "place": "Building B1"}],
 "cards":    [{"ref": "…", "card_no": "7K4M-92QX", "qr_ref": "…"}],
 "visitors": {"issuers": true, "second": true, "cards": [{"ref": "…", "card_no": "V-S01", "qr_ref": "…"}], "doors": [{"ref": "…", "offline": 86400}]}}
```

It is the whole list every time, so what is gone here is gone there too. It has usernames but no names of people.
