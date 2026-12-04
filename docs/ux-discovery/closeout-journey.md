# User Journey: Close-out & Checkout

**Product:** OpenAuction (web app, laptops at the venue)
**Scenario:** A large charity gala (150+ items, 300+ guests, several checkout stations, separate pickup table, unreliable venue Wi-Fi). Bidding closes at a set time. Volunteers turn a stack of paper bid sheets into payments, and guests leave with the right items.
**Source:** Owner interview (event size, pain points, pickup model, venue conditions). Durations are estimates to confirm in a timed dry run.

## Personas in this journey

| Persona | Goal at close-out | What they care about |
|---|---|---|
| **Gala guest / winning bidder** (primary) | Pay and leave with their items quickly | Short line, a correct total, no surprises, getting the right items |
| **Entry volunteer** | Turn bid sheets into winners in the system, fast and accurately | Readable sheets, not losing work, knowing what's left |
| **Checkout volunteer** | Take each guest's payment correctly and keep the line moving | Instant total, a clear "done", never double-charging |
| **Pickup volunteer** | Hand over exactly the paid items | Proof of payment, an item list, knowing what's still waiting |
| **Event chair** (manager) | Close cleanly, collect every dollar, reconcile | Progress at a glance, nothing lost, a final report |

---

## Current-state journey (paper + spreadsheet, before OpenAuction)

### Phase 1: Bidding closes
- **Action:** The chair announces the close. Volunteers sweep the tables and collect 150+ bid sheets.
- **Touchpoint:** Microphone, the bid tables, a box of sheets.
- **Thinking (guest):** "I won 3 things. How long until I can leave?" **(volunteer):** "Did we get every sheet?"
- **Feeling:** Guests: anxious, impatient. Volunteers: rushed.
- **Pain points:** Everyone heads for checkout at the same moment, but nothing has been tallied. Sheets get missed or mixed up.
- **Duration:** 5–10 min.

### Phase 2: Tallying winners
- **Action:** Volunteers read the last line of each sheet and group items by bidder, by hand or in a spreadsheet.
- **Touchpoint:** Paper sheets, calculators, a shared laptop.
- **Thinking:** "Is that a 7 or a 1? Whose number is 214?"
- **Feeling:** Frustrated, error-prone.
- **Pain points:** **Slow tallying** (owner-reported). Bad handwriting. One laptop is the bottleneck. Guests are already waiting.
- **Duration:** 30–60+ min for 150 items.

### Phase 3: Waiting in line
- **Action:** Guests queue at checkout before their totals exist.
- **Touchpoint:** The checkout line.
- **Thinking:** "Why is this taking so long? I have a babysitter."
- **Feeling:** Frustrated. This is the guest's lasting impression of the gala.
- **Pain points:** **Long checkout line** (owner-reported). No idea how long the wait is. People give up and leave without paying.
- **Duration:** 20–60 min.

### Phase 4: Paying
- **Action:** A volunteer finds the guest's items, adds them up, adds tax, and takes payment.
- **Touchpoint:** Checkout table, card reader, cash box, paper receipt.
- **Thinking (volunteer):** "Did I get every item? Is this the right tax?"
- **Feeling:** Stressed.
- **Pain points:** Totals worked out on the spot, missed items, manual tax math, no record linking payment to items.
- **Duration:** 3–5 min per guest. With ~120 winning bidders and 3 stations, that's 2+ hours of throughput.

### Phase 5: Pickup
- **Action:** The guest shows a receipt at the pickup table. A volunteer hunts for the items.
- **Touchpoint:** Pickup table, piles of items.
- **Thinking:** "That's not my basket."
- **Feeling:** Confused.
- **Pain points:** **Pickup mix-ups** (owner-reported). Wrong items handed out. Unpaid items walk out. Items get left behind.
- **Duration:** 2–5 min per guest.

### Phase 6: After the event (edge cases)
- Guests who left without paying need chasing by phone or email, with no list to work from.
- Abandoned items, disputed amounts, and reconciling cash and checks against sheets all take hours the next day.

---

## Moments of truth

**Make-or-break**
1. **The first 15 minutes after close.** If the line forms before totals exist, the night ends on a sour note and some guests leave without paying.
2. **The total at the checkout table.** A wrong or missing item destroys trust, and a double charge is worse.
3. **Pickup.** Going home with the wrong basket, or someone else taking yours, is what people remember.

**Peak pain points**
- Tallying is a single-threaded bottleneck *(solved by OpenAuction: parallel bulk entry)*.
- Checkout can't start until tallying finishes *(partly solved: still all-or-nothing in practice)*.
- The pickup table has no reliable proof of payment or item list *(not solved: receipts are email-only and pickup has no screen)*.
- Wi-Fi drops mid-entry or mid-checkout *(not solved: typed rows and pending payments can be lost)*.

**Moments of delight to protect**
- Volunteers see the item title and bidder name appear as they type.
- "All set → Next bidder" after a payment.
- The receipt arrives on the guest's phone before they reach the pickup table.

---

## Desired-state journey (OpenAuction)

### Phase 1: Bidding closes → sheets flow in by table
- **Action:** The chair clicks *Close bidding*. Sheet collectors bring sheets **table by table** to entry volunteers.
- **Touchpoint:** Overview page. Results page filtered by table.
- **Feeling:** In control.
- **Design opportunity:** Progress shown **per table** ("Table 4: 18/22 entered"). Missing-sheet list grouped by table so collectors know where to look.
- **Metric:** Time from close until every item is entered (target: under 20 min for 150 items with 4 volunteers).

### Phase 2: Parallel entry that survives Wi-Fi drops
- **Action:** 3–5 volunteers enter sheets at once on their own laptops.
- **Touchpoint:** Enter-winners grid.
- **Feeling:** Confident, never afraid of losing work.
- **Design opportunity:** **Rows typed but not yet saved are kept in the browser.** A failed save (Wi-Fi drop) never loses typed rows, and they're restored on reload. Clear "saved / not saved" state. Conflicting entries flagged (already built).
- **Metric:** Zero lost rows. Entry error rate (corrections on the Results page) under 2%.

### Phase 3: No dead wait (guests know their total before the line)
- **Action:** As soon as a bidder's items are all entered, they can check out, and the chair can **email every bidder their bill** ("You won 3 items: $412.50. Please come to checkout.").
- **Touchpoint:** Bidder's phone (email + their event page). Checkout queue.
- **Feeling:** Guest: informed, patient. Volunteers: less pressure.
- **Design opportunity:** A *Send bills* button for bidders with unpaid items. Checkout warns when entry is still in progress ("38 items not entered yet; this bidder may have more").
- **Metric:** Median guest wait from close to paid (target: under 10 min).

### Phase 4: Paying in under a minute
- **Action:** A guest gives their number, **or their name if they forgot it**. Total shown, payment method tapped, done.
- **Touchpoint:** Checkout page (several stations).
- **Feeling:** Guest: satisfied. Volunteer: confident.
- **Design opportunity:** Look up by name as well as number. A lookup that's built for the keyboard. Strict protection against double payment across stations. A partial second payment if a late item turns up (already supported).
- **Metric:** 60 seconds or less per checkout. Zero double payments.

### Phase 5: Pickup with proof
- **Action:** The guest shows their bidder # or emailed receipt at the pickup table. The volunteer pulls up the bidder, sees **PAID** or **NOT PAID** and the exact item list, hands items over, and checks them off.
- **Touchpoint:** **New pickup screen** on a laptop or phone at the pickup table.
- **Feeling:** Guest: delighted ("right basket, no fuss"). Volunteer: certain.
- **Design opportunity:** Pickup screen: search by bidder # or name. Big PAID / NOT PAID banner. Item list with table locations and a checkbox per item ("picked up" is recorded). A list of "paid but not picked up" items at the end of the night.
- **Metric:** Zero wrong-item handovers. Zero unpaid items released. Items left behind are known by name.

### Phase 6: Close the books
- **Action:** The chair checks the Payments page: totals by method, tax, unpaid bidders with contact info, and uncollected items. They send bills to guests who left without paying.
- **Design opportunity:** Contact details for unpaid bidders, the *Send bills* button, and CSV export for the treasurer.
- **Metric:** Reconciliation done the same night. Unpaid balance under 2% of the total.

---

## Journey gap analysis

| Phase | Current OpenAuction build | Desired state | Gap | Priority |
|---|---|---|---|---|
| 5 Pickup | No pickup support. Receipt is email-only. | Pickup screen with PAID banner, item checklist, picked-up tracking | **Pickup station view + picked-up status + "not collected" report** | **High** |
| 2 Entry | Typed rows are lost if a save fails (Wi-Fi drop) | Unsaved rows kept in the browser and restored | **Keep unsaved rows locally (localStorage); show saved / not saved state** | **High** |
| 4 Paying | Lookup by bidder # only | Lookup by # or name | **Search by name at checkout and pickup** | **High** |
| 4 Paying | Double-pay guarded only by a stale-list check | Atomic: wins can only be claimed by one payment | **Make claiming items for a payment atomic across stations** (awaiting code review) | **High** |
| 3 Wait | Guests learn their total at the table | Bill emailed / visible before the line | **"Send bills" email to bidders with unpaid items; warning while entry is incomplete** | Med |
| 1 Close | Overall progress only | Progress and missing items by table | **Per-table progress and missing-item filter** | Med |
| 6 Books | Payments page totals | Unpaid list with contacts, CSV export | **CSV export of payments/results; unpaid contacts** | Med |
| All | Needs live Wi-Fi | Keeps working on a phone hotspot | **Lightweight pages (already), hotspot guidance in the README, and a printable backup sheet for each bidder** | Low (process, not code) |

## Assumptions to validate (dry run)
- 4 entry volunteers can enter 150 sheets in under 20 minutes.
- Checkout averages 60 seconds or less when the total is already computed.
- Guests will read a "your bill" email on their phone at the event.
- A single pickup laptop is enough for 300 guests (otherwise, two lanes by bidder # range).
