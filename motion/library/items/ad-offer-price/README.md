# Offer Price

An offer card. The price is the hero (the largest words): it rises in a mask with a short settle (scale 1.07 to 1).
When an old price is given it rises first and a strike line draws across it (never shown already struck) before the
new price comes. The date sits in a pill tag that slides in after the price, and a small legal note can follow; then
everything holds still. An optional product stands beside the words (above them in a frame taller than wide).

- **Slots:** `plate` (the film's shot, full bleed; default: a plain studio ground in `ground`), `product` (optional
  cut-out picture; empty = the words stand centred alone).
- **Variables:** `offer`, `price`, `was`, `until`, `note` (each empty hides it, except `price`), `font` (Montserrat,
  Inter, Space Grotesk, Archivo Black, Fraunces, Playfair Display; Inter follows in the stack so ₹ always shows),
  `ink`, `accent` (the tag and the strike line; the tag's words pick white or near-black for contrast), `ground`
  (default plate and the scrim behind the words), `at`.
- **Timing:** with an old price IN = `at` + 2.45 s (old price +0.3, strike +0.8, price +1.15, tag +1.7, note +1.95);
  without it IN = `at` + 1.75 s (price +0.45). Then a still hold. 3 to 8 s.
- **Shapes:** 16:9 and 1:1 (product beside), 9:16 (product above). The price is 22 cqmin, smaller for long prices so
  it never leaves the frame ("₹1,49,999" fits); old price 6, tag 4.2, offer 4.4, note 3 cqmin.
- **Use:** `motion_use {"item": "ad-offer-price", "slots": {"product": "pack.png"}, "values": {"price": "₹1,299",
  "was": "₹1,799", "until": "Till 15 August"}, "duration": 4}`.
