---
type: outcome
id: L1-LOAN-04a
level: 1
pathway: null
unit: '[[L1-LOAN-04]]'
statement: Learn how to create an amortization table for constant payment loans.
year: 2020
sources: [msu]
status: draft
aliases: []
provenance: ['loan-16-4-47cc8616:0001', 'loan-16-4-47cc8616:0003']
compiled: 4e8082e6fdfd61b030b7ad1b56ce0e926f55f56f163d36dbbb6e9a8290951406
---

## In plain words

To amortize a loan is, in the word's original sense, to kill it: the borrower extinguishes the debt by making regular payments until nothing is left. An amortization table is the ledger of that killing. One row per payment, it shows how much of each payment went to interest, how much went to knocking down the principal, and what balance remains. Lenders will produce one on request, but a candidate should be able to build one, because the table is where the mechanics of a constant payment loan become visible.

What makes the table worth reading is that the payment is constant while its two components are not. Early on the balance is large, so interest charges eat most of the payment and only a little is left to reduce the debt. Each payment that does reduce the debt lowers the balance on which next period's interest is charged, so the interest slice shrinks and the principal slice grows — payment after payment, in a steady shift that continues until the final payment is almost all principal. Take a \$25,000 loan at a 5% APR repaid in 48 monthly instalments of \$575.73. Of the 5th payment, \$96.26 is interest and \$479.47 is principal; by the 25th payment the principal portion has grown to \$521.05 and only \$54.68 is interest. The payment never changed; its composition changed a great deal.

Excel supplies the two functions that fill the columns. `PPMT` returns the principal portion of the $t$th payment and `IPMT` returns the interest portion, each taking the same five arguments. Run them down a column of period numbers and the amortization table builds itself. The arithmetic check to carry into the exam is that for any period the two must add back to the constant payment.

## Key points

- To amortize a loan means to extinguish it by making regular payments until the principal is gone.
- In a constant payment loan the payment is fixed but its split between interest and principal changes every period.
- As the principal is paid down, the interest portion of each payment falls and the principal portion rises, because interest is charged on a shrinking outstanding balance.
- An amortization table records, for every payment over the life of the loan, how much went to interest and how much to principal; lending institutions will supply one, and Excel can be used to build one.
- The Excel `PPMT` function returns the principal portion of the $t$th payment and the Excel `IPMT` function returns the interest portion, both taking the per-period rate, the period, the total number of payments, and the present value.
- The per-period rate is entered as the APR divided by the number of payments a year, $r/m$ <!-- unverified -->, and the number of periods as $mn$, so a 5% APR paid monthly for four years enters as $0.05/12$ <!-- unverified --> over $(12)(4) = 48$ <!-- unverified --> periods.
- The final argument of 0 sets payments at the end of each period, and the omitted argument before it (the empty space between the two commas) is the future value, left at zero because the loan is fully repaid.
- For a \$25,000 loan at a 5% APR over 48 monthly payments, the principal portion of the 5th payment is \$479.47 and the interest portion is \$96.26.
- The principal portion of the 25th payment of that same loan has risen to \$521.05, leaving \$54.68 of interest.
- The two portions always sum to the constant payment: \$479.47 plus \$96.26 equals \$575.73.
- Excel reports the interest and principal amounts as negative numbers — printed in parentheses, as in Table 16.9 — because they are cash paid out by the borrower.

## Formulas

$$ PPMT(rate,per,nper,PV,,0) $$

The principal portion of the $t$th loan payment: `rate` is the interest rate per payment period ($r/m$ <!-- unverified -->), `per` is the payment number $t$ whose split is wanted, `nper` is the total number of payments ($mn$), `PV` is the amount borrowed, the skipped argument is the future value (zero, since the loan is fully repaid), and the final 0 places payments at the end of each period.

$$ IPMT(rate,per,nper,PV,,0) $$

The interest portion of the $t$th loan payment: the arguments are exactly the same as for `PPMT`, so the two functions can be laid side by side in adjacent columns of the amortization table and read as one row per payment.

## Worked example

**Splitting one payment, then another.** A \$25,000 loan carries a 5% APR and is repaid in monthly instalments over four years, so $m = 12$ <!-- unverified -->, $n = 4$ <!-- unverified -->, and there are $mn = 48$ <!-- unverified --> payments of \$575.73 each. To find the split of the 5th payment, enter the rate as $0.05/12$ <!-- unverified -->, the period as 5, the number of periods as $(12)(4)$, and the present value as \$25,000:

$$ PPMT(rate,per,nper,PV,,0) $$

returns \$479.47 as the principal portion, and

$$ IPMT(rate,per,nper,PV,,0) $$

returns \$96.26 as the interest portion. Check them: \$479.47 + \$96.26 = \$575.73, the constant payment, exactly as it must be.

Now move down the table to the 25th payment, changing only the `per` argument from 5 to 25. The principal portion is now \$521.05, so the interest portion must be \$575.73 − \$521.05 = \$54.68. Twenty payments later, \$41.58 more of the same payment is going to principal and \$41.58 less to interest — the whole point of the table in one comparison. (The chapter prints this \$54.68 once alongside the 5th-payment discussion; the figure consistent with Table 16.9 and with the payment total is \$96.26 for period 5.)

## Exhibits

| B8 | Function : |  | =IPMT(B3/B4,B6,B4*B5,B7,,0) |
| --- | --- | --- | --- |
|  | A | B | C |
| 1 | Finding the loan interest paid on the t th payment |  |  |
| 2 |  |  |  |
| 3 | rate | 0.05 |  |
| 4 | m | 12 |  |
| 5 | n | 4 |  |
| 6 | period | 5 |  |
| 7 | PV | $25,000 |  |
| 8 | Interest paid | ($96.26) | “=IPMT(rate/m,period,m*n,PV,,0) |

*Table 16.9. Finding the Loan Interest Paid on the t th Payment.* The spreadsheet holds each loan term in its own labelled cell — the APR in B3, payments per year in B4, years in B5, the payment number of interest in B6, and the amount borrowed in B7 — and cell B8 calls `IPMT` on those references rather than on typed numbers. Recognise the two translations a candidate is expected to make: the annual rate becomes a per-period rate as `B3/B4` ($r/m$ <!-- unverified -->) and the term in years becomes a count of payments as `B4*B5` ($mn$). The answer is shown in parentheses because Excel returns the interest as a negative cash flow, and changing B6 alone walks the calculation down the amortization table.

## Links

- [[Amortization Table]] — example-of: this outcome is the constant payment case of the general schedule, where a fixed payment makes the shifting interest-principal split the only thing that moves.
- [[Constant Payment Loan]] — prerequisite-for: the table's defining feature, a payment that never changes while its composition does, only exists because the loan is a uniform series.
- [[Total Interest Paid]] — see-also: summing the interest column of the amortization table gives the same total interest that the payment-times-periods shortcut produces in one step.
- [[L1-LOAN-02a]] — extends: the loan equality equation supplies the constant payment of \$575.73 that `PPMT` and `IPMT` then divide between principal and interest.

## Cards

```card
type: basic
id: L1-LOAN-04a-01
Q: Which two Excel functions build an amortization table for a constant payment loan, and what does each return?
A: `PPMT(rate,per,nper,PV,,0)` returns the principal portion of the $t$th payment and `IPMT(rate,per,nper,PV,,0)` returns the interest portion. Both take the per-period rate $r/m$ <!-- unverified -->, the payment number, the total number of payments $mn$, and the amount borrowed, and for any period the two amounts sum to the constant payment.
```

```card
type: cloze
id: L1-LOAN-04a-02
Text: To amortize a loan is to {{c1::extinguish or kill}} it with regular payments; as the principal is paid down the {{c2::interest}} portion of each payment falls and the {{c3::principal}} portion rises, even though the payment itself never changes.
```

```card
type: cloze
id: L1-LOAN-04a-03
Text: For a \$25,000 loan at a 5% APR repaid in 48 monthly payments of \$575.73, the principal portion of the 5th payment is {{c1::\$479.47}} and the interest portion is {{c2::\$96.26}}, while by the 25th payment the principal portion has risen to {{c3::\$521.05}}.
```

```card
type: explain
id: L1-LOAN-04a-04
Q: Explain why the principal portion of a constant payment loan's payment grows from one period to the next, and how a candidate can check any single row of an amortization table.
A: Interest each period is charged on the outstanding balance, and every payment reduces that balance, so the interest due in the next period is smaller. Because the total payment is fixed, whatever interest no longer absorbs must be applied to principal, which accelerates the paydown and compounds the effect over the life of the loan. Any row can be checked by adding its interest and principal amounts together: they must equal the constant payment, as \$96.26 plus \$479.47 equals \$575.73.
```

```card
type: calc
id: L1-LOAN-04a-05
Q: A \$25,000 loan has a 5% APR and is repaid in monthly instalments over four years. Using Excel, how would you find the interest paid in period 5, and what are the interest and principal portions of that payment?
A: Enter $IPMT(rate,per,nper,PV,,0)$ with the rate as $0.05/12$ <!-- unverified -->, `per` as 5, `nper` as $(12)(4) = 48$ <!-- unverified -->, and `PV` as \$25,000; the result is \$96.26 of interest. The matching `PPMT` call gives \$479.47 of principal, and the two add to the constant payment of \$575.73.
```

## Navigation

<!-- generated by `textbook index`; do not edit -->
- ← Previous: [[L1-LOAN-03a|L1-LOAN-03a · Learn how to find the elasticity relationship between…]]
- ↑ Section: [[L1-LOAN-04|L1-LOAN-04 · Creating an Amortization Table for Constant Payment Loans]]
- → Next: [[L1-LOAN-05a|L1-LOAN-05a · Learn how to find break-even points for refinancing…]]

Cards: `tag:L1-LOAN-04a`

Status: `INPUT[inlineSelect(option(draft), option(reviewed)):status]`
