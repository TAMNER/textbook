# Allocating a Made-Up Portfolio

An invented reading for the smoke module. Every claim here is made up for
testing the pipeline and none of it is drawn from any curriculum.

## 1. Two jars

Imagine an investor who keeps her savings in two jars. The rainy-day jar
holds money she may need soon: it sits in cash or something very close to
it, earns little, and never falls in value. The growth jar holds money she
will not need for years: it is invested in things that go up and down, and
on average go up.

### 1.1 How the split is made

The split is a decision, not an accident. She asks two questions. How much
could I need in the next couple of years? That amount goes in the rainy-day
jar. What is left over? That goes in the growth jar. The answer to the first
question sets the size of the second, because the growth jar is simply the
remainder.

### 1.2 Why two jars and not one

One jar would force a single answer to two different questions. Money that
might be needed next spring cannot afford to be down twenty percent next
spring; money that will not be touched for a decade can. Splitting the
savings lets each jar be run by the rule that suits its purpose.

## 2. The size of the rainy-day jar

The rainy-day jar is sized by time, not by temperament. The nearer the
money is needed, the larger the jar must be, because there is less time for
the growth jar to recover from a fall before the money is called on.

### 2.1 Horizon

If the investor knows she will buy a boat in two years, the boat money
belongs in the rainy-day jar. If the boat is ten years away, most of the
boat money can sit in the growth jar for now and move across as the date
approaches. The horizon of each need decides which jar it lives in.

### 2.2 Uncertainty about the horizon

When she does not know when the money will be needed, she treats the
uncertainty as nearness: a need that might arrive at any time is a near
need. The rainy-day jar therefore grows with uncertainty as well as with
proximity.

## 3. Calendar rules and threshold rules

The growth jar drifts. After a good year it is larger than planned; after a
bad one, smaller. Rebalancing is the act of moving money between the jars to
restore the planned split, and there are two common rules for when to do it.

### 3.1 The calendar rule

Rebalance on a fixed date, once a year, whatever the jars look like. It is
simple, cheap to remember, and blind: a large drift in March waits until
December.

### 3.2 The threshold rule

Rebalance whenever a jar's share moves more than a set distance from its
target, say five percentage points. It reacts to what happened rather than
to the date, so a large move is corrected at once and a quiet year is left
alone. It costs more attention, because someone has to keep looking.

| Rule | Trigger | Cost | Blind spot |
|---|---|---|---|
| Calendar | A date | Low | Drift between dates |
| Threshold | A distance | Attention | None, if watched |

## 4. Weights after uneven growth

Suppose the split is 30 percent rainy-day and 70 percent growth, on 10,000
in total: 3,000 and 7,000. Over a year the growth jar rises by 20 percent to
8,400 and the rainy-day jar stays at 3,000.

### 4.1 The arithmetic

The total is now 11,400. The rainy-day jar's weight is 3,000 divided by
11,400, about 26 percent; the growth jar's weight is 8,400 divided by
11,400, about 74 percent. Nothing was moved, yet the split has drifted four
points from the plan.

$$ w_{i} = \frac{V_{i}}{\sum_{j} V_{j}} $$

### 4.2 What the drift means

Under a five-point threshold rule this drift does not yet trigger a
rebalance; under a calendar rule it waits for the date regardless. The
investor is now carrying more risk than she chose, and the question is only
whether that is corrected now or later.

## Summary

Two jars separate near money from far money; the rainy-day jar is sized by
how soon and how surely the money is needed; a calendar rule rebalances by
date and a threshold rule by distance; and uneven growth shifts the weights
even when nothing is moved.
