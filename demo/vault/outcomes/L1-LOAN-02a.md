---
type: outcome
id: L1-LOAN-02a
level: 1
pathway: null
unit: '[[L1-LOAN-02]]'
statement: Learn how to use the loan equality equation to find a loan's effective interest rate, its constant payment, its term, and its original loan amount.
year: 2020
sources: [msu]
status: draft
aliases: []
provenance: ['loan-16-2-f033b834:0001', 'loan-16-2-f033b834:0002', 'loan-16-2-f033b834:0003', 'loan-16-2-f033b834:0004']
compiled: 1eccc6df862c0da91a45ee3008b2ce769124d168f25353dae02fb3eb5a521da9
---

## In plain words

A constant payment loan is the ordinary loan most borrowers meet: you receive a sum now and repay it with a series of equal payments $A$ at equal intervals — $m$ payments a year for $n$ years, so $mn$ payments in all. Everything in this section rests on a single idea, the loan equality equation: the loan payments, discounted back to today at the loan's actuarial rate, must add up to exactly the amount borrowed. Nothing more is assumed. If that equality holds, the payments retire the loan; if it does not, either the lender is short or the borrower has overpaid.

Because the equality is one equation, it can be solved for one unknown at a time — and that is what makes it so useful, because the four things a candidate is ever asked about a loan are the four symbols in it. Know the payment, the rate and the term, and the equation returns the loan amount. Know the loan amount, the rate and the term, and it returns the payment. Know the loan amount and the payment, and it returns the discount factor, from which either the term or the rate can be recovered. The chapter compresses the whole right-hand side into one piece of shorthand, $US_0(r^f/m, mn)$ — the present value of a uniform series of \$1 payments at the actuarial rate for $mn$ periods — so the equality reads simply "loan amount equals payment times factor." Rearranging that product three ways is the entire toolkit.

One point about the rate is worth holding on to. The rate that appears in the equality is the *actuarial* rate $r^f/m$, the rate per payment period, and it is the internal rate of return of the present value model; because the payments are constant, that IRR is unique, so there is no ambiguity about which root you have found. When a question asks for the *effective* rate, you solve the equality for the actuarial rate first and then annualise it by compounding it over a year — the equality equation itself never hands you an annual figure. In practice all four calculations are one spreadsheet entry each: Excel's `PV`, `PMT`, `NPER` and `RATE` functions are the loan equality equation solved for its four unknowns.

## Key points

- A constant payment loan is repaid with equal payments $A$ at equal intervals, $m$ times a year for $n$ years, giving $mn$ payments in total.
- The loan equality equation states that the sum of the loan payments, discounted at the actuarial rate, equals the amount loaned.
- The rate used in the discounting is the actuarial rate $r^f/m$, not the APR, and the first payment is made in period one.
- The actuarial rate in the loan equality equation is the internal rate of return of the present value model, and because the payments are constant it is unique.
- The shorthand $US_0(r^f/m, mn)$ denotes the present value of a uniform series of \$1 payments discounted at the actuarial rate for $mn$ periods.
- With the shorthand in place the whole relationship collapses to loan amount equals payment multiplied by the uniform series factor.
- One equation can be solved for at most one unknown, so each of the four loan questions fixes the other three quantities and asks for the fourth.
- Knowing $A$ and the factor gives the loan amount $L_0$ that $mn$ payments of $A$ will repay; knowing $L_0$ and the factor gives the payment $A$ that repays the loan.
- Knowing $L_0$ and $A$ gives the factor itself, and from the factor you can recover $r^f$, $m$ or $n$ — whichever of the three is unknown.
- The four solved forms correspond to Excel's `PV`, `PMT`, `NPER` and `RATE` functions, each taking the periodic rate `rate/m` and the number of periods `mn`.
- A non-integer answer for the number of payments means a run of full payments plus one final partial payment, not a fractional payment every period.

## Formulas

$$ L_0 = \dfrac {A}{1+ \dfrac{r^f}{m}} + \dfrac {A}{\left(1+ \dfrac{r^f}{m}\right)^2} + \cdots + \dfrac {A}{\left(1+ \dfrac{r^f}{m}\right)^{mn}} $$

The loan equality equation: $L_0$ is the loan amount received in period zero, $A$ the constant payment made in each of periods one through $mn$, $r^f$ the APR, $m$ the number of payments per year, $n$ the number of years, and $r^f/m$ the actuarial rate per period.

$$ US_0\left(\dfrac{r^f}{m}, mn\right) = \dfrac {A}{1+ \dfrac{r^f}{m}} + \dfrac {A}{\left(1+ \dfrac{r^f}{m}\right)^2} + \cdots + \dfrac {A}{\left(1+ \dfrac{r^f}{m}\right)^{mn}} $$

The shorthand for the discounting sum; the text defines $US_0(r^f/m, mn)$ as the present value of a uniform series of **\$1** payments at the actuarial rate for $mn$ periods, and the displayed line simply carries over the numerators $A$ from the equation above, so read the factor on a per-dollar-of-payment basis (that is, with $A$ set to one dollar) — that is the reading on which the three solved forms below depend.

$$ L_0 = AUS_0 \left(\dfrac{r^f}{m}, mn\right) $$

The equality equation in shorthand: loan amount equals the constant payment times the uniform series present value factor. Solve this for $L_0$ when $A$, $r^f$, $m$ and $n$ are known.

$$ A = \dfrac{L_0}{US_0\left(\dfrac{r^f}{m}, mn\right)} $$

The same equality solved for the payment: the constant payment that, discounted at the actuarial rate for $mn$ periods, repays loan amount $L_0$.

$$ US_0\left(\dfrac{r^f}{m}, mn\right) = \dfrac{L_0}{A} $$

The same equality solved for the factor. Since the factor's only arguments are $r^f/m$ and $mn$, this is the form you use when the unknown is the rate $r^f$, the frequency $m$, or the term $n$.

## Worked example

**Finding the loan amount.** A borrower can manage \$150 a month for 48 months and wants to know how large a loan that retires at a 5% APR, which is an actuarial rate of $.05/12 = .42\%$ <!-- unverified --> a month. This is the equality equation solved for $L_0$:

$$ L_0 = AUS_0 \left(\dfrac{r^f}{m}, mn\right) = \$150\,US_0 \left(\dfrac{.05}{12},48\right) $$

Entered as `=PV(rate/m, mn, pmt,,0)` with rate `.05`, `m` 12, `n` 4 and pmt `-150`, the answer is **\$6,513.44**. So 48 payments of \$150 at a 5% APR repay a loan of \$6,513.44.

**Finding the payment.** Now run it the other way: \$5,000 is borrowed for five years at a 12% APR, an actuarial rate of 1% a month, to be repaid in 60 equal monthly instalments. This is the equality equation solved for $A$ — the chapter's line prints the loan amount as `$5,00`, a dropped zero for the \$5,000 loan:

$$ A = \dfrac{L_0}{US_0\left(\dfrac{r^f}{m}, mn\right)} = \dfrac{\$5,00}{US_0(.01,60)} $$

Excel's `PMT` returns **–\$111.22**; the minus sign only records that the payment flows out while the \$5,000 flowed in. Sixty payments of \$111.22 at a 1% monthly actuarial rate repay \$5,000.

**Finding the term.** Finally, fix both the loan and the payment and let the term float. A borrower paying \$150 a month wants to know how many payments retire a loan of \$8,000 at a 6% APR, an actuarial rate of .5% a month. This is the equality equation solved for the factor:

$$ US_0(.005, mn) = \dfrac{L_0}{A} =\dfrac {\$8,000}{\$150.00} $$

Excel's `NPER` returns **62.19**, which is read as 62 regular payments of \$150 plus one final partial payment. Notice the shape of the three calculations: the same single equality, three different symbols left blank.

## Exhibits

| B7 | Function : |  | =PV(B3/B4,B4*B5,B6,,0) |
| --- | --- | --- | --- |
|  | A | B | C |
| 1 | Finding the loan amount in a constant payment loan |  |  |
| 2 |  |  |  |
| 3 | rate | .05 |  |
| 4 | m | 12 |  |
| 5 | n | 4 |  |
| 6 | pmt | -150 |  |
| 7 | PV | $6,513.44 | “=PV(rate/m,mn,pmt,,0) |

*Table 16.4. Finding the Loan Amount in a Constant Payment Loan.* This is the equality equation solved for $L_0$ laid out as a spreadsheet: the inputs are the APR, the payments per year, the years and the payment, and the single formula in B7 converts them into the loan amount. Recognise the two conversions built into the arguments — the APR is divided by $m$ to give the actuarial rate, and $m$ is multiplied by $n$ to give the number of periods — and recognise that the payment is entered as a negative number because it flows the opposite way to the loan.

| B6 | Function : |  | =PV(B3/B4,B4*B5,B7,,0) |
| --- | --- | --- | --- |
|  | A | B | C |
| 1 | Finding the loan amount in a constant payment loan |  |  |
| 2 |  |  |  |
| 3 | rate | 0.12 |  |
| 4 | m | 12 |  |
| 5 | n | 5 |  |
| 6 | pmt | ($111.22) | “=pmt(rate/m,mn,PV,,0) |
| 7 | PV | $5,000.00 |  |

*Table 16.5. Finding the Constant Loan Payment.* The same spreadsheet with the unknown moved: the loan amount is now an input in B7 and the payment is the output in B6. The function actually wanted is the one written in column C, `=PMT(rate/m, mn, PV,,0)` — the header line of the chapter's table still carries the `PV` call copied from the previous exhibit — and the result is shown in brackets, Excel's notation for a negative number, meaning \$111.22 paid out each month.

| B8 | Function : |  | =NPER(B3/B4,B6,B7,,0) |
| --- | --- | --- | --- |
|  | A | B | C |
| 1 | Finding the number of payments required to retire a loan |  |  |
| 2 |  |  |  |
| 3 | rate | 0.06 |  |
| 4 | m | 12 |  |
| 5 | n |  |  |
| 6 | pmt | -150 |  |
| 7 | PV | $8,000.00 |  |
| 8 | nper | 62.18593 | “=NPER(rate/m,pmt,PV,,0) |

*Table 16.6. Finding the Number of Payments required to Retire a Loan.* Here $n$ is the blank cell and the number of periods is the output, so `NPER` takes only the actuarial rate, the payment and the loan amount — $mn$ is no longer an argument because it is the answer. The unrounded 62.18593 is what tells you the loan does not settle on a whole payment: budget for 62 full payments and a 63rd partial one.

## Links

- [[Constant Payment Loan]] — prerequisite-for: the equality equation collapses into a single factor only because the payments are equal and equally spaced.
- [[Uniform Series Present Value Factor]] — see-also: all four solved forms of the equality equation turn on this one factor, read forwards or backwards.
- [[Present Value Models]] — extends: the loan equality equation is a present value model in which the loan amount plays the investment and the payments play the cash flows.
- [[Compounding Frequency]] — prerequisite-for: $m$ fixes both arguments of the factor at once, the actuarial rate $r^f/m$ and the number of payments $mn$.
- [[L1-LOAN-04a]] — see-also: the amortization table shows period by period what this equality asserts only in total.

## Cards

```card
type: basic
id: L1-LOAN-02a-01
Q: State the loan equality equation in words, and name the interest rate at which the discounting is done.
A: The sum of the loan payments, discounted back to period zero, must equal the amount loaned. The discounting is done at the actuarial rate $r^f/m$ — the rate per payment period — which is also the internal rate of return of the present value model and is unique because the payments are constant.
```

```card
type: cloze
id: L1-LOAN-02a-02
Text: In the shorthand form of the loan equality equation, $L_0 = AUS_0(r^f/m, mn)$, the factor $US_0(r^f/m, mn)$ is the present value of a uniform series of {{c1::\$1}} payments discounted at the {{c2::actuarial}} rate for $mn$ periods.
```

```card
type: cloze
id: L1-LOAN-02a-03
Text: Because one equation can be solved for at most {{c1::one}} unknown, finding a loan's term or its interest rate means rearranging the equality into $US_0(r^f/m, mn) = $ {{c2::$L_0/A$}} and recovering the unknown from the factor.
```

```card
type: explain
id: L1-LOAN-02a-04
Q: A candidate is asked for a loan's effective interest rate and solves the loan equality equation for the rate. Explain why that answer is not yet the effective rate, and what remains to be done.
A: The rate that appears inside the equality equation is the actuarial rate, the rate charged on the outstanding balance in each payment period, so solving the equation returns a periodic figure rather than an annual one. The effective rate is the annual rate that accounts for interest charged on interest within the year, so the actuarial rate must then be compounded over a full year to obtain it. Simply multiplying the actuarial rate by the number of periods would give the APR instead, which understates the true annual cost whenever there is more than one period a year.
```

```card
type: calc
id: L1-LOAN-02a-05
Q: A borrower can pay \$150 a month against a loan of \$8,000 at a 6% APR. How many payments are needed, and how should a non-integer answer be read?
A: The actuarial rate is $.06/12 = .5\%$ <!-- unverified --> a month, and the equality equation rearranges to $US_0(.005, mn) = \$8{,}000 / \$150$. Excel's `NPER` returns 62.19 periods, so the loan takes 62 full payments of \$150 plus one final partial payment — a fractional answer means a short last payment, not a fractional payment each month.
```

## Navigation

<!-- generated by `textbook index`; do not edit -->
- ← Previous: [[L1-LOAN-01b|L1-LOAN-01b · Learn how to compute the APR, the actuarial rate, and…]]
- ↑ Section: [[L1-LOAN-02|L1-LOAN-02 · Constant Payment Loans]]
- → Next: [[L1-LOAN-03a|L1-LOAN-03a · Learn how to find the elasticity relationship between…]]

Cards: `tag:L1-LOAN-02a`

Status: `INPUT[inlineSelect(option(draft), option(reviewed)):status]`
