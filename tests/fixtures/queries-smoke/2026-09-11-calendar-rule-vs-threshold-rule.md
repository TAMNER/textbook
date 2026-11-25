---
type: query
asked: 2026-09-11
question: What is the difference between a calendar rebalancing rule and a threshold rule, and would either have fired after the uneven growth described in the reading?
outcomes: ["[[L3-SM-01c]]", "[[L3-SM-01d]]"]
concepts: ["[[Rebalancing]]"]
provenance: ["allocating-jars-86c4534e:0009", "allocating-jars-86c4534e:0010", "allocating-jars-86c4534e:0012", "allocating-jars-86c4534e:0013"]
aliases: []
---

**The difference.** A calendar rule rebalances on a fixed date, once a
year, "whatever the jars look like" — simple and cheap to remember, but
blind: "a large drift in March waits until December"
(`allocating-jars-86c4534e:0009`, lines 55-60). A threshold rule instead
rebalances whenever a jar's share moves more than a set distance from its
target, say five percentage points — it reacts to what happened rather
than to the date, so a large move is corrected at once and a quiet year is
left alone, at the cost of needing someone to keep watching
(`allocating-jars-86c4534e:0010`, lines 61-72). See
`outcomes/L3-SM-01c.md`, Key points.

**Would either have fired?** No, neither would have. After the uneven
growth, the total grew from 10,000 to 11,400 with the rainy-day jar's
3,000 untouched; its weight drifted from a 30% target to about 26%, and
the growth jar's from 70% to about 74% — a four-point move
(`allocating-jars-86c4534e:0012`, lines 79-87). The reading states the
outcome directly: "Under a five-point threshold rule this drift does not
yet trigger a rebalance; under a calendar rule it waits for the date
regardless" (`allocating-jars-86c4534e:0013`, lines 88-94). The four-point
drift falls short of the threshold rule's five-point trigger, and the
calendar rule does not respond to drift at all — it only fires on its
scheduled date, which this drift has not reached. See
`outcomes/L3-SM-01d.md`, Key points.

## Links
