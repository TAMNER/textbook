---
type: outcome
id: L1-LOAN-03a
level: 1
pathway: null
unit: '[[L1-LOAN-03]]'
statement: Learn how to find the elasticity relationship between interest rates, loan payments, and the term of the constant payment loan.
year: 2020
sources: [msu]
status: draft
aliases: []
provenance: ['loan-16-3-2160bf33:0001', 'loan-16-3-2160bf33:0002']
compiled: 3ab118399c08b2e6ae06375f6ae451433b632f18248c0f2028b88d0838f59b2d
---

## In plain words

Two loans of the same size can cost wildly different amounts, and the lever that moves the cost is the payment. Pay more each month and the loan dies sooner; pay less and it drags on, with interest accruing on the balance for every extra period. This Learning objective is about measuring that trade-off rather than just asserting it, and the measuring tool is an elasticity: the percentage by which the term shortens when the payment is raised by one percent.

Start with the cost itself. Because every payment is the same, the total interest paid over the life of a constant payment loan is just all the money handed over, $A$ times $mn$ payments, less the amount borrowed. On a \$30,000 loan at a 15% APR repaid monthly over 30 years the payment is \$379.33, so the borrower pays \$136,560 in all and \$106,560 of that is interest — more than three times the sum borrowed. Raise that payment by a mere 10%, to \$417.27, and the term collapses by 48% to about 15.36 years and the interest bill falls by 56% to \$46,961. A small change in the payment produces a very large change in the term, which is exactly what it means to say the term is highly elastic with respect to the payment.

How elastic depends on the interest rate, and strongly. The same \$30,000 over 30 years at an 8% APR takes a payment of \$220.13; adding 10% to that payment cuts the term by only 27%, from 30 years to 21.93 years, and the interest by 32%, from \$49,247 to \$33,722. The reason is visible in the two ends of the range. Stretch the term out and the payment falls towards the interest charged on the outstanding balance — the smallest payment that exists, the interest-only payment, because anything less never touches principal. Squeeze the term and the shortest it can be is a single period. A high rate makes the interest-only floor high and sits the 30-year payment close to it, so almost all of any extra dollar goes to principal and the term moves a long way; a low rate leaves more slack. The point elasticity $E_{n,A}$ puts a number on this for any combination of rate and term, it is always negative because payment and term move in opposite directions, and Table 16.7 tabulates it so a candidate can read the trade-off off the page instead of recomputing it.

One caution about reading that number. A point elasticity is built from a vanishingly small change in the payment — think of a hundredth of a percent — so it describes the slope at one spot. An arc elasticity compares two genuinely different loans, here the loan before and after a 10% payment rise. The two need not agree: at 15% over 30 years the point measure says 19.78% of term lost per 1% of extra payment, while the actual 10% increase loses 48% of the term, an arc elasticity of 4.8 percentage points of term per percentage point of payment. Use the tabled point elasticities for small changes and compute the new term directly for large ones.

## Key points

- Total interest paid on a constant payment loan is the constant payment multiplied by the number of payments, less the amount borrowed: $TI = (A)(mn) - L_0$.
- A \$30,000 loan at a 15% APR over 30 monthly-paid years has a payment of \$379.33 and total interest of \$106,560.
- Raising that payment by 10% to \$417.27 shortens the term by 48% to just over 15.36 years and cuts total interest by 56% to \$46,961.
- The size of the term reduction depends on the interest rate: the same loan at an 8% APR pays \$220.13, and a 10% payment increase shortens the term by only 27% to 21.93 years and cuts interest by 32%, from \$49,247 to \$33,722.
- As the number of payments $mn$ grows large the payment $A$ approaches the interest charged on the outstanding balance, so the interest-only payment is the smallest payment possible and the term that minimises the payment is the one that repays interest only.
- The shortest possible repayment period is one period, so the borrower always faces a trade-off between payment size and loan length.
- The point elasticity of term with respect to payment, $E_{n,A}$, is the percentage change in the term $n$ in response to a 1% change in the payment $A$, and it is always negative.
- At a 15% APR over 30 years the point elasticity of term is −19.78%, meaning a 1% larger payment shortens the term by roughly 19.78%.
- An arc elasticity measures the response over a discrete change — here a 10% payment increase, which shortens the term by 48% — and will not match the point elasticity, which is computed from infinitesimally small payment changes.
- Table 16.7 gives point elasticities for alternative terms and rates, and the magnitudes grow sharply as either the term or the rate rises.
- Elasticities read off the table are reliable for small payment increases and should not be trusted for large ones such as 10%.

## Formulas

$$ TI = (A)(mn)- L_0 = (\$379.33)(360)-\$30,000= \$106,560 $$

Total interest: $TI$ is the total interest paid over the life of the loan, $A$ the constant payment, $m$ the payments per year, $n$ the number of years (so $mn$ is the total number of payments, 360 for 30 years of monthly payments), and $L_0$ the original loan amount.

$$ E_{n,A}= \dfrac{1-e^{rm}}{rn} < 0 $$

The point elasticity of term with respect to the loan payment: $E_{n,A}$ is the percentage change in the term for a 1% change in the payment, $r$ is the APR and $n$ the term in years. Note how the chapter evaluates it below — the exponent and the denominator are both filled with the same product of the rate and the term in years, so read $e^{rm}$ as the exponential of that same product. The expression is negative for every positive rate and term, since $e^{rn} > 1$ <!-- unverified --> makes the numerator negative.

$$ E_{n,A}= \dfrac{1-e^{(.15)(30)}}{(.15)(30)}= -19.78\% < 0 $$

The same elasticity evaluated for a 30-year loan at a 15% APR: $r = .15$ <!-- unverified --> and $n = 30$ <!-- unverified --> give a product of 4.5, and the result, −19.78%, is the percentage by which the term falls per 1% increase in the payment. This is the cell in the bottom row of the 15% column of Table 16.7.

## Worked example

**The trade-off priced out.** Take the \$30,000 loan at a 15% APR with monthly payments over 30 years. The payment is \$379.33, so $mn = (12)(30) = 360$ <!-- unverified --> payments are made and

$$ TI = (A)(mn)- L_0 = (\$379.33)(360)-\$30,000= \$106,560 $$

Now add 10% to the payment, giving \$417.27, and solve the loan equality equation for the term instead: the loan is retired in just over 15.36 years, 48% sooner, and total interest falls 56% to \$46,961. Ten percent more cash each month buys back nearly \$60,000 of interest. (The chapter prints this payment once as \$379.22; \$379.33 is the figure the arithmetic uses.)

**Example 16.4, term and loan payment trade-offs.** Lucy Landlord needs \$28,000 to renovate a property and is offered 20 years at 15%, with annual payments of \$4,473.32. She raises the payment by 1%, to \$4,518.05, and the term drops from 20 years to 19 — a 5% reduction. The point elasticity table predicts 6.36, the cell where the row for a 20-year term meets the 15% column, so the prediction and the outcome are close but not identical: the term had to land on a whole year, which coarsens a 6.36% reduction into a one-year step. The lesson is the one to carry into the exam. Tabled point elasticities approximate well for a change as small as 1%; for a change of 10% the actual percentage change in the term is far larger than the table suggests, because the table is built from minute changes in the payment.

## Exhibits

| n / r % | 1% | 5% | 7.5% | 10% | 15% | 20% |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 1.01 | 1.03 | 1.04 | 1.05 | 1.08 | 1.11 |
| 5 | 1.08 | 1.14 | 1.21 | 1.30 | 1.49 | 1.72 |
| 10 | 1.17 | 1.30 | 1.49 | 1.72 | 2.32 | 3.19 |
| 15 | 1.26 | 1.49 | 1.85 | 2.32 | 3.77 | 6.36 |
| 20 | 1.37 | 1.72 | 2.32 | 3.19 | 6.36 | 13.40 |
| 25 | 1.49 | 1.99 | 2.94 | 4.47 | 11.07 | 29.48 |
| 30 | 1.49 | 2.32 | 3.77 | 6.36 | 19.78 | 67.07 |
| 60 | 2.99 | 6.36 | 19.78 | 67.07 | 900.23 | 13,563.00 |

*Table 16.7. Point elasticity measures for loans of alternative terms and interest rates.* Rows are the term in years and columns the interest rate; each cell is the percentage by which the term shortens when the payment rises by 1%, printed without its minus sign even though the elasticity is negative. Recognise the shape rather than memorising the numbers: the magnitudes are near one for short, cheap loans — a one-year loan barely responds — and explode as the term and the rate rise together, reaching 19.78 for the 30-year loan at 15% that the chapter works through and absurd magnitudes in the bottom-right corner. The practical reading is that borrowers with long, expensive loans gain enormously from paying a little extra, while a borrower near the end of a cheap loan gains almost nothing.

## Links

- [[Point and Arc Elasticity]] — prerequisite-for: the whole outcome is an elasticity calculation, and the point-versus-arc distinction is what stops a candidate misreading the table.
- [[Total Interest Paid]] — example-of: equation 16.13 is the total-interest measure applied to the constant payment case, where equal payments make it a single multiplication.
- [[Constant Payment Loan]] — prerequisite-for: the total interest shortcut and the elasticity formula both depend on every payment being the same size.
- [[L1-LOAN-02a]] — extends: the new term after a payment increase is found by solving the loan equality equation for $n$, so this outcome puts that solved form to work.
- [[Continuous Compounding]] — see-also: the exponential $e^{rn}$ in the elasticity formula treats the loan in continuous time, which is why the measure is a smooth slope rather than a whole number of payments.

## Cards

```card
type: basic
id: L1-LOAN-03a-01
Q: How is total interest paid on a constant payment loan calculated, and what does the point elasticity of term with respect to the payment measure?
A: Total interest is the constant payment times the number of payments, less the original loan amount: $TI = (A)(mn) - L_0$. The point elasticity of term, $E_{n,A}$, measures the percentage change in the term $n$ in response to a 1% change in the payment $A$, and it is always negative because a larger payment shortens the loan.
```

```card
type: cloze
id: L1-LOAN-03a-02
Text: As the number of payments $mn$ becomes large, the payment $A$ approaches the {{c1::interest charged on the outstanding loan balance}}, which is therefore the {{c2::smallest}} payment possible; the shortest repayment period, at the other extreme, is {{c3::one}} period.
```

```card
type: cloze
id: L1-LOAN-03a-03
Text: For a 30-year loan at a 15% APR the point elasticity of term is {{c1::−19.78%}}, so a 1% increase in the payment shortens the term by about that much, whereas an actual {{c2::10%}} increase in the payment shortens the term by 48%.
```

```card
type: explain
id: L1-LOAN-03a-04
Q: Explain why a 10% increase in the payment shortens the term of a 30-year, 15% APR loan by 48% but shortens the term of an otherwise identical 8% APR loan by only 27%.
A: At a high rate most of each payment on a long loan is going to interest, so the payment sits close to the interest-only floor and almost all of any additional dollar is applied to principal, retiring the balance much faster. At a lower rate the original payment already contains a large principal component, so extra cash adds proportionally less to principal repayment and buys less term. The elasticity of term therefore rises steeply with both the interest rate and the length of the loan, which is the pattern tabulated in Table 16.7.
```

```card
type: calc
id: L1-LOAN-03a-05
Q: A \$30,000 loan at a 15% APR is repaid in monthly payments of \$379.33 over 30 years. What is the total interest paid, and what happens to the term and the interest if the payment is raised 10% to \$417.27?
A: $TI = (A)(mn) - L_0 = (\$379.33)(360) - \$30{,}000 = \$106{,}560$. Raising the payment by 10% cuts the term by 48%, from 30 years to just over 15.36 years, and cuts total interest by 56%, to \$46,961.
```

## Navigation

<!-- generated by `textbook index`; do not edit -->
- ← Previous: [[L1-LOAN-02a|L1-LOAN-02a · Learn how to use the loan equality equation to find a…]]
- ↑ Section: [[L1-LOAN-03|L1-LOAN-03 · Comparing Interest Paid, Loan Term, and Payment Amounts…]]
- → Next: [[L1-LOAN-04a|L1-LOAN-04a · Learn how to create an amortization table for constant…]]

Cards: `tag:L1-LOAN-03a`

Status: `INPUT[inlineSelect(option(draft), option(reviewed)):status]`
