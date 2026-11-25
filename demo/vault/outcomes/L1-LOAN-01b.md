---
type: outcome
id: L1-LOAN-01b
level: 1
pathway: null
unit: '[[L1-LOAN-01]]'
statement: Learn how to compute the APR, the actuarial rate, and the effective rate on alternative loans.
year: 2020
sources: [msu]
status: draft
aliases: []
provenance: ['loan-16-1-d8b31c52:0002', 'loan-16-1-d8b31c52:0003', 'loan-16-1-d8b31c52:0004', 'loan-16-1-d8b31c52:0005']
compiled: 64d3f0a9344462565841a1fd1aaa589c99738f7da2a98ea87e78023b31a44cbd
---

## In plain words

A loan can wear three different interest-rate labels, and they can all describe the same loan. The one that actually touches the money is the **actuarial rate**: the rate charged on the outstanding principal in each compounding period. Charge 1% a month on $1,000 and the first month's interest is $10; the second month's interest is charged on $1,010, so it is $10.10. The **APR** is just that periodic rate stretched onto an annual label — multiply the actuarial rate by the number of compounding periods in the year, so 1% monthly is quoted as a 12% APR. The APR is a naming convention, not a measurement: it quietly ignores that the interest charged in month one earns or costs interest for the remaining eleven months. The **effective rate** repairs that by compounding the actuarial rate through a full year, so it reports what a year of the loan really costs.

This matters whenever you compare offers. Two institutions quoting the same 12% APR are not offering the same deal if one compounds monthly and the other annually — the saver prefers monthly compounding, because interest starts earning interest within the same year. The only honest comparison across different compounding frequencies is between effective rates. When the compounding period is a full year, all three rates coincide; the more frequently interest is computed, the wider the gap between the APR and the effective rate grows.

Loan arithmetic is present-value arithmetic in different clothing: the loan amount stands in for the investment, the payments for the cash flows, and the loan rate for the opportunity cost. That is why the same discounting tools answer questions about loan terms, refinancing break-even points, and interest rates disguised inside fees.

## Key points

- The actuarial rate (also called the compound, true, or periodic rate) is the interest rate per compounding period, and it is the rate actually applied to the principal in each successive period.
- The APR (also called the annual or nominal rate) is the actuarial rate annualised by multiplying by $m$, the number of compounding periods per year, so the actuarial rate equals $r^f/m$.
- The effective rate (also called the effective annual rate) is the actual interest measured on an annual basis, obtained by compounding the actuarial rate for one full year.
- When $m = 1$ <!-- unverified --> the actuarial rate, the APR, and the effective rate are all equal.
- As $m$ rises, the gap between the APR and the effective rate widens, so APRs with different compounding frequencies must be converted to effective rates before they can be compared.
- Two offers at the same APR are not equivalent: the one compounding more frequently is better for a saver and worse for a borrower.
- In the limit, as $m$ approaches infinity, compounding becomes continuous and the effective rate is found with Euler's number rather than a power.
- A 12% APR gives an effective rate of 12.55% compounded quarterly, 12.68% compounded monthly, and 12.75% compounded continuously.

## Formulas

$$ r^e = \Big[ \Big(1+\dfrac{r^f}{m}\big)^m-1\Big ] $$
Here $r^e$ is the effective rate, $r^f$ is the APR, $m$ is the number of compounding periods per year, and $r^f/m$ is the actuarial rate.

$$ \Big[\Big(1 + \dfrac {.12}{12}\Big)^{12}-1\Big] $$
The same expression with a 12% APR and monthly compounding substituted in ($r^f = .12$ <!-- unverified -->, $m = 12$ <!-- unverified -->).

$$ \lim_{m\to\infty} \left(1 + \dfrac {r^f}{m}\right)^m $$
The compounding factor as the number of periods per year is allowed to grow without limit.

$$ r^e = \lim_{m\to\infty} \left(1 + \dfrac {r^f}{m}\right)^m -1 = e^{r^f} -1 $$
The continuous-compounding effective rate, where $e$ is Euler's number; in Excel it is `EXP(1)`, so the whole expression is `EXP(.12) – 1`.

## Worked example

Take a 12% APR and ask what it really costs under different compounding frequencies.

Compounded quarterly, set $r^f = .12$ <!-- unverified --> and $m = 4$ <!-- unverified -->. The actuarial rate is $.12/4 = 3\%$ <!-- unverified --> per quarter, and the effective rate is $(1 + .03)^4 - 1 = 12.55\%$ <!-- unverified -->. In Excel this is the single function `=((1 + (B1 / B2))^B2) – 1`.

Compounded monthly, change $m$ to 12. The actuarial rate falls to 1% per month, but there are twelve of them, and the effective rate rises to 12.68%.

Compounded continuously, the power gives way to the exponential: `=EXP(.12) – 1 = 12.75%`.

The APR label never moved — it was 12% in all three cases — while the true annual cost climbed from 12% (annual compounding) to 12.75%. That spread is the whole reason the effective rate exists.

## Exhibits

| B4 | Function : |  | =(1+B2/B3)^B3 -1 |
| --- | --- | --- | --- |
|  | A | B | C |
| 1 | Finding an effective interest rate |  |  |
| 2 | APR | 0.12 |  |
| 3 | m | 4 |  |
| 4 | effective rate | 12.55% | “=(1 + APR/m)^m – 1 |

Table 16.1 lays the quarterly calculation out as a spreadsheet: the APR and $m$ are inputs in cells B2 and B3, and the effective rate in B4 is the one formula applied to them. A candidate should recognise that only one cell changes between this exhibit and the next, which is the fastest way to see that compounding frequency alone drives the answer.

| B4 | Function : |  | =(1+B2/B3)^B3 -1 |
| --- | --- | --- | --- |
|  | A | B | C |
| 1 | Finding an effective interest rate |  |  |
| 2 | APR | 0.12 |  |
| 3 | m | 12 |  |
| 4 | effective rate | 12.68% | “=(1 + APR/m)^m – 1 |

Table 16.2 repeats the layout with $m = 12$ <!-- unverified -->, and the effective rate moves from 12.55% to 12.68% on the same 12% APR. Recognising this pair in an exam tells you immediately that the question is about the APR-versus-effective-rate gap rather than about any change in the quoted rate.

| B4 | Function : |  | =EXP(B2) – 1 |
| --- | --- | --- | --- |
|  | A | B | C |
| 1 | Finding an effective interest rate |  |  |
| 2 | APR | 0.12 |  |
| 3 | m | Infinite |  |
| 4 | effective rate | 12.75% | “=EXP(APR) – 1 |

Table 16.3 is the limiting case: $m$ is recorded as "Infinite" and the power formula is replaced by `EXP(APR) – 1`, returning 12.75%. This is the ceiling on the effective rate for a 12% APR — no compounding frequency, however fine, can push it higher — and candidates should be able to produce it without a period count.

## Links

- [[Compounding Frequency]] — prerequisite-for: the quantity $m$ is what separates the actuarial rate from the APR and the effective rate.
- [[Continuous Compounding]] — extends: the limiting case of this calculation as the number of periods per year grows without bound.
- [[Present Value Models]] — see-also: loan rates, amounts, and payments map onto opportunity costs, investments, and cash flows, so PV tools carry over to loans.

## Cards

```card
type: basic
id: L1-LOAN-01b-01
Q: What are the three closely related interest rates a loan can be quoted at, and which one is actually applied to the principal each period?
A: The actuarial rate (compound, true, or periodic rate), the APR (annual or nominal rate), and the effective rate (effective annual rate). The actuarial rate is the one charged on the outstanding principal in each conversion period.
```
```card
type: cloze
id: L1-LOAN-01b-02
Text: The APR is found by multiplying the actuarial rate by {{c1::m, the number of compounding periods per year}}, and the effective rate is found by {{c2::compounding the actuarial rate for a full year}}.
```
```card
type: cloze
id: L1-LOAN-01b-03
Text: When m = 1, the actuarial rate, the APR, and the effective rate are {{c1::all equal}}, and as m increases the gap between the APR and the effective rate {{c2::widens}}.
```
```card
type: explain
id: L1-LOAN-01b-04
Q: Two savings institutions advertise the same APR, but one compounds monthly and the other annually. Which should a saver prefer, and why is the APR not enough to decide?
A: The saver should prefer monthly compounding, because interest credited during the year goes on to earn interest within that same year, while annual compounding earns interest only on the principal and on interest from previous years. The APR is a label that annualises the periodic rate by simple multiplication, so it hides this within-year effect. Only the effective rate, which compounds the actuarial rate through a full year, makes the two offers comparable.
```
```card
type: calc
id: L1-LOAN-01b-05
Q: An APR of 12% is compounded quarterly. Find the actuarial rate and the effective annual rate.
A: The actuarial rate is .12/4 = 3% per quarter. The effective rate is (1 + .03)^4 − 1 = 12.55%. (Compounded monthly the same APR gives 12.68%, and continuously e^.12 − 1 = 12.75%.)
```

## Navigation

<!-- generated by `textbook index`; do not edit -->
- ← Previous: [[L1-LOAN-01a|L1-LOAN-01a · Learn the differences between the following interest…]]
- ↑ Section: [[L1-LOAN-01|L1-LOAN-01 · Comparing the Actuarial Rate, Annual Percentage Rate…]]
- → Next: [[L1-LOAN-02a|L1-LOAN-02a · Learn how to use the loan equality equation to find a…]]

Cards: `tag:L1-LOAN-01b`

Status: `INPUT[inlineSelect(option(draft), option(reviewed)):status]`
