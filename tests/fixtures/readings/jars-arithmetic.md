# The Arithmetic of Two Jars

A second invented reading for the smoke module, written to carry formulas
and exhibits. Nothing in it is drawn from any curriculum.

## 1. Weights

The weight of a jar is its value divided by the value of both jars together.
When one jar grows and the other does not, the weights move even though
nothing was moved.

### 1.1 The weight formula

For jar $i$ with value $V_{i}$, the weight is

$$ w_{i} = \frac{V_{i}}{\sum\limits_{j}V_{j}} $$

and the two weights always add to one.

### 1.2 Drift after growth

If the growth jar rises by a return $r$ while the rainy-day jar stays put,
the new growth weight is

$$ w_{g}' = \frac{w_{g}(1 + r)}{1 + w_{g} r} $$

so a 70 percent growth jar earning 20 percent becomes about 74 percent.

![Exhibit 1: drift of the growth jar's weight over ten years of 20 percent returns](jars-drift.png)

Exhibit 1 shows the growth jar's weight creeping up year by year when it
earns 20 percent and nothing is rebalanced. The curve flattens as the jar
approaches all of the money, because there is less left to take share from.

## 2. Rebalancing cost

### 2.1 A cost per move

Every rebalance costs a fee, a fixed fraction $c$ of the amount moved. Over
$n$ moves of size $m$ the total fee is $F = n c m$, and the trade-off is
between paying fees often and carrying drift for long.

Table: Exhibit 2: fees for two rules over ten years, invented numbers
| Rule | Moves | Amount moved | Fee at 0.5 percent |
|---|---|---|---|
| Calendar | 10 | 4,200 | 21 |
| Threshold | 3 | 3,900 | 19.5 |

Exhibit 2 puts invented numbers on the trade-off: the calendar rule moves
money ten times and the threshold rule three, and the fee follows the amount
moved rather than the number of moves.

## Summary

Weights are values over the total; growth moves them without a trade; and
rebalancing them back costs a fee that scales with the amount moved.
