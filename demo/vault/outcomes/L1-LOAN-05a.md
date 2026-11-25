---
type: outcome
id: L1-LOAN-05a
level: 1
pathway: null
unit: '[[L1-LOAN-05]]'
statement: Learn how to find break-even points for refinancing loans.
year: 2020
sources: [msu]
status: draft
aliases: []
provenance: ['loan-16-5-ab1d96c2:0001', 'loan-16-5-ab1d96c2:0002']
compiled: 5c694a341ff2deeefc2efcdb79a977d76690bf7c3523d2decc318d8681ded379
---

## In plain words

When market interest rates fall, a borrower holding an old loan at a higher rate would obviously rather be paying the new, lower rate. What stops the decision from being obvious is the closing cost: lenders charge points, a fee set as a percentage of the new loan and paid up front. So the real question is not "is the new rate lower?" but "how large a fee can I pay and still be no worse off?" The size of fee that leaves the borrower exactly indifferent is the break-even points, written $p$.

The wiki treats this as an ordinary net present value comparison between a defender and a challenger. The defender is the loan the borrower already holds; the challenger is the new loan, carrying the lower rate but also the points. Whatever the borrowed money earns in the business is irrelevant here, because those earnings are the same under either loan — only the financing differs. Break-even therefore means the present value of payments on the new loan, plus the points charged to close it, equals the present value of payments on the old loan. Equate the two payment formulas, solve for $p$, and the earning rate drops out: $p$ depends only on the two interest rates and the term.

The result is a ratio of two uniform series present value factors. With an 8% old rate, a 6% new rate and 180 monthly payments, break-even points come to 13% — the borrower could hand over 13% of the loan at closing and be exactly as well off as staying put. The same relation runs backwards: if the lender's points are known, rearrange to find the break-even APR on the new loan, the highest new rate still worth refinancing at. Note the direction of the trade-off: paying more in points demands a lower new rate, not a higher one, because the fee must be bought back out of smaller payments.

## Key points

- Refinancing is analyzed as an NPV problem in which the defender is the existing loan and the challenger is the new loan with its lower rate and its points.
- What the borrowed funds earn in the business is excluded from the comparison, since those earnings are unaffected by which loan finances them.
- Break-even points $p$ are the closing fee, expressed as a percentage of the new loan, that makes the present value of the new loan's payments plus the fee equal to the present value of the old loan's payments.
- Break-even $p$ is found by equating the payment on the new loan (including points) to the payment on the old loan and solving, which leaves $p$ as a ratio of uniform series present value factors minus one.
- Because the lower rate raises the present value factor, $US_0(r^N/m, mn) > US_0(r^O/m, mn)$ <!-- unverified --> whenever the new rate is lower, so $p$ comes out positive.
- With $r^O = 8\%$ <!-- unverified -->, $r^N = 6\%$ <!-- unverified --> and $mn = 180$ <!-- unverified -->, the factors are \$105.15 and \$118.50, giving break-even points of 13%.
- The same relation inverted gives the break-even new rate when points are known: set $US_0(r^N/m, mn) = (1+p)US_0(r^O/m, mn)$ and solve for the rate with Excel's `RATE`.
- Points of 10% imply a break-even new rate of 6.38% APR, and points of 15% imply 5.69% APR, so higher closing costs require a lower new rate to stay indifferent.
- A general version of the break-even points formula handles a new loan that differs from the old one in term and in amount borrowed as well as in rate, and it collapses to the simple formula when the extra amount borrowed is zero and the terms match.
- Refinancing is not always about rates: a borrower squeezed on liquidity may renegotiate simply to stretch the term, as when extending a \$5,000 loan from 60 to 72 payments at an actuarial rate of 1% cuts the payment from \$111.22 to \$97.75.

## Formulas

$$ A = \dfrac{L_0 +pL_0}{US_0\Big(\dfrac{r^N}{m}, mn\Big)} $$
The payment on the new loan: $L_0$ is the amount refinanced, $p$ the points charged as a fraction of the loan, $r^N$ the APR on the new loan, $m$ payments a year and $mn$ the total number of payments.

$$ A = \dfrac{L_0}{US_0\Big(\dfrac{r^O}{m}, mn\Big)} $$
The payment on the old loan, where $r^O$ is the APR on the old (original) loan and no points are charged.

$$ p = \dfrac{US_0\Big(\dfrac{r^N}{mv}, mn\Big)}{US_0\Big(\dfrac{r^O}{m}, mn\Big)} -1 $$
Break-even points: the ratio of the new loan's uniform series present value factor to the old loan's, less one. The source prints $mv$ in the first denominator, which is a typographical slip for $m$ — every worked number uses $r^N/m$.

$$ US_0\Big(\dfrac{r^N}{m}, mn\Big) = (1+p)US_0\Big(\dfrac{r^O}{m}, mn\Big) $$
The same condition read backwards to find the break-even new rate: compute the right side from known points $p$, then solve for the $r^N$ whose factor equals it.

$$ p = \left[ \dfrac{\gamma}{1+\gamma} + \dfrac{1}{1+\gamma} \dfrac{US_0\left(\dfrac{r}{m}, mn^O\right)}{US_0\left(\dfrac{r^O}{m}, mn^O\right)}\right] \left[ \dfrac{US_0\left(\dfrac{r^N}{m}, mn^O\right)}{US_0\left(\dfrac{r}{m}, mn^O\right)}\right] - 1 $$
The general break-even points when rate, term and size all change: $\gamma$ is the additional amount borrowed $\Delta L_0$ measured against the loan refinanced, $r$ is the borrower's IRR and reinvestment rate, and $mn^O$ and $mn^N$ are the old and new terms. Setting $\gamma = 0$ with equal terms returns the simple formula above.

## Worked example

Take an old loan at $r^O = 8\%$ <!-- unverified --> APR, a new loan offered at $r^N = 6\%$ <!-- unverified -->, and 180 monthly payments on each.

Find the two present value factors with Excel's `PV` function on a \$1 payment. For the old loan, `PV(.66,180,1,,0)` gives $US_0(8\%/12, 180) = \$105.15$; for the new loan, `PV` at an actuarial rate of 0.50% gives $US_0(6\%/12, 180) = \$118.50$.

Then $p = 118.50 / 105.15 - 1 = 13\%$ <!-- unverified -->. The borrower can pay 13% of the loan as a closing fee and be exactly as well off as keeping the old loan; anything less than 13% makes refinancing worthwhile.

Now run it backwards with points known to be 10%. The indifference condition gives $(1.1)(105.15) = \$115.67$, so the new loan's factor must equal \$115.67. Keying `RATE(180,1,-115.67,,0)` returns an actuarial rate of 0.53% per month, which times 12 is a break-even APR of 6.38%. At 15% points the target factor is $(1.15)(105.15) = \$120.92$, the actuarial rate is 0.47%, and the break-even APR falls to 5.69%.

## Links

- [[Defender and Challenger]] — prerequisite-for: naming the old loan as defender and the new loan as challenger is what turns refinancing into a solvable NPV comparison.
- [[Uniform Series Present Value Factor]] — prerequisite-for: break-even points are nothing but a ratio of two of these factors.
- [[Constant Payment Loan]] — prerequisite-for: the break-even derivation assumes both the old and the new loan are repaid in equal installments.
- [[Present Value Models]] — see-also: the refinance test is one more application of the same discounting machinery.

## Cards

```card
type: basic
id: L1-LOAN-05a-01
Q: In a refinancing decision, what do "break-even points" measure?
A: The closing fee, expressed as a percentage p of the new loan, at which the present value of the new loan's payments plus the fee equals the present value of the old loan's payments — so the borrower is exactly indifferent between refinancing and keeping the old loan.
```

```card
type: cloze
id: L1-LOAN-05a-02
Text: In the refinance comparison the defender is {{c1::the loan the borrower now holds}} and the challenger is {{c2::the new loan with its lower interest rate and points charged to close}}.
```

```card
type: cloze
id: L1-LOAN-05a-03
Text: What the borrowed funds earn in the business is {{c1::irrelevant}} to the refinance decision, because those earnings are the same whichever loan finances them.
```

```card
type: explain
id: L1-LOAN-05a-04
Q: Why does paying higher points at closing require a lower rate on the new loan to break even, and what formula captures this?
A: The up-front fee has to be recovered out of reduced payments, so a larger fee demands a deeper rate cut. The indifference condition $US_0(r^N/m, mn) = (1+p)US_0(r^O/m, mn)$ shows it directly: raising p raises the required present value factor on the new loan, and a higher factor corresponds to a lower interest rate. With an 8% old loan over 180 months, points of 10% break even at 6.38% APR while points of 15% break even at only 5.69%.
```

```card
type: calc
id: L1-LOAN-05a-05
Q: An old loan carries an 8% APR and a new one 6%, both with 180 monthly payments, so that US(8%/12,180) = $105.15 and US(6%/12,180) = $118.50. What are the break-even points?
A: p = 118.50 / 105.15 − 1 = 0.13, or 13% of the loan payable as a closing fee.
```

## Navigation

<!-- generated by `textbook index`; do not edit -->
- ← Previous: [[L1-LOAN-04a|L1-LOAN-04a · Learn how to create an amortization table for constant…]]
- ↑ Section: [[L1-LOAN-05|L1-LOAN-05 · PVs of Special Loans]]
- → Next: [[L1-LOAN-06a|L1-LOAN-06a · Learn how to find the effective rate for several…]]

Cards: `tag:L1-LOAN-05a`

Status: `INPUT[inlineSelect(option(draft), option(reviewed)):status]`
